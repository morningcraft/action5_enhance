"""Offline tests for foundation/prep/edl.py.

The wire adapter, GPT validation, backup/write helpers and Sahara identity rules
are exercised against in-memory fakes; the virtual Firehose device itself is
rehearsed in ``test_prep_session``.
"""
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

import prep_support as support
from prep_support import SECTOR, edl, make_gpt, sha


def corrupt_header_crc(data):
    data = bytearray(data)
    data[SECTOR + 20] ^= 0x01
    return bytes(data)


def corrupt_table_crc(data):
    data = bytearray(data)
    data[2 * SECTOR] ^= 0x01
    return bytes(data)


class GptTests(unittest.TestCase):
    def setUp(self):
        self.gpt = make_gpt([('devinfo', 100, 1), ('abl_a', 200, 256)])

    def test_valid_gpt_returns_live_partitions(self):
        self.assertEqual(edl.gpt_partitions(self.gpt),
                         {'devinfo': (100, 1), 'abl_a': (200, 256)})

    def test_empty_entries_are_skipped(self):
        partitions = edl.gpt_partitions(make_gpt([('devinfo', 100, 1)]))
        self.assertEqual(list(partitions), ['devinfo'])

    def test_header_and_table_crc_are_checked(self):
        with self.assertRaisesRegex(edl.EdlError, 'CRC'):
            edl.gpt_partitions(corrupt_header_crc(self.gpt))
        with self.assertRaisesRegex(edl.EdlError, 'CRC'):
            edl.gpt_partitions(corrupt_table_crc(self.gpt))

    def test_missing_and_short_reads_are_rejected(self):
        with self.assertRaisesRegex(edl.EdlError, 'missing GPT header'):
            edl.gpt_partitions(bytes(SECTOR * 2))
        with self.assertRaisesRegex(edl.EdlError, 'shorter'):
            edl.gpt_partitions(bytes(SECTOR))

    def test_duplicate_partition_name_is_rejected(self):
        with self.assertRaisesRegex(edl.EdlError, 'partition layout'):
            edl.gpt_partitions(make_gpt([('devinfo', 1, 1), ('devinfo', 2, 1)]))


class GeometryTests(unittest.TestCase):
    def setUp(self):
        self.gpts = {lun: make_gpt([]) for lun in range(6)}
        self.gpts[4] = make_gpt([('devinfo', 239752, 1), ('abl_a', 66566, 256),
                                 ('abl_b', 190279, 256)])
        self.gpts[0] = make_gpt([('userdata', 15214715, 8)])

    def test_valid_geometry_returns_lun_first_sectors(self):
        extents = edl.boot_geometry(self.gpts)
        self.assertEqual(extents['devinfo'], (4, 239752, 1))
        self.assertEqual(extents['abl_a'], (4, 66566, 256))
        self.assertEqual(extents['abl_b'], (4, 190279, 256))

    def test_wrong_lun_or_size_is_rejected(self):
        self.gpts[4] = make_gpt([('devinfo', 239752, 1), ('abl_a', 66566, 128),
                                 ('abl_b', 190279, 256)])
        with self.assertRaisesRegex(edl.EdlError, 'geometry'):
            edl.boot_geometry(self.gpts)
        gpts = {lun: make_gpt([]) for lun in range(6)}
        gpts[0] = make_gpt([('devinfo', 1, 1), ('abl_a', 2, 256), ('abl_b', 3, 256)])
        with self.assertRaisesRegex(edl.EdlError, 'geometry'):
            edl.boot_geometry(gpts)

    def test_missing_boot_partition_is_rejected(self):
        self.gpts[4] = make_gpt([('devinfo', 239752, 1), ('abl_a', 66566, 256)])
        with self.assertRaisesRegex(edl.EdlError, 'missing boot partition'):
            edl.boot_geometry(self.gpts)

    def test_ambiguous_partition_is_rejected(self):
        self.gpts[0] = make_gpt([('devinfo', 1, 1)])
        with self.assertRaisesRegex(edl.EdlError, 'ambiguous'):
            edl.boot_geometry(self.gpts)


class Wire:
    def __init__(self):
        self.sent = []

    def write(self, data, timeout):
        self.sent.append(data)
        return len(data)


def text_reads(data):
    return SimpleNamespace(read=lambda size, timeout: data)


def make_firehose(replies, max_payload=4096):
    wire = Wire()
    firehose = edl.Firehose(SimpleNamespace(EP_OUT=wire,
                                           EP_IN=SimpleNamespace(read=lambda size, timeout: b'')))
    firehose.max_payload = max_payload
    firehose.send = lambda *args, **kwargs: None
    queue = iter(replies)
    firehose.response = lambda: next(queue)
    return firehose, wire


class ReadWireTests(unittest.TestCase):
    def test_binary_read_is_separated_from_xml(self):
        payload = b'\x00\x01' * (SECTOR // 2)
        packets = iter([
            b'<?xml version="1.0"?><data><log value="read start" /></data>\x00',
            b'<?xml version="1.0"?><data><response value="ACK" rawmode="true" /></data>\x00',
            payload,
            b'<?xml version="1.0"?><data><response value="ACK" rawmode="false" /></data>\x00',
        ])
        sent = []
        firehose = edl.Firehose(SimpleNamespace(
            EP_IN=SimpleNamespace(read=lambda size, timeout: next(packets)),
            EP_OUT=SimpleNamespace(write=lambda data, timeout: (sent.append(data), len(data))[1]),
        ))
        with tempfile.TemporaryDirectory() as work:
            target = Path(work) / 'raw.bin'
            self.assertTrue(firehose.cmd_read(4, 1, 1, target))
            self.assertEqual(target.read_bytes(), payload)
            self.assertEqual(firehose.logs, ['read start'])
            self.assertIn(b'<read', sent[0])
            self.assertTrue(firehose.reset_allowed)

    def test_large_raw_read_skips_zlp_and_keeps_binary_xml_prefix(self):
        first = bytes(SECTOR)
        second = b'<?xml'.ljust(SECTOR, b'x')
        packets = iter([first, b'', second])
        firehose = edl.Firehose(SimpleNamespace())
        firehose.send = lambda *args, **kwargs: None
        replies = iter([{'rawmode': 'true'}, {'rawmode': 'false'}])
        firehose.response = lambda: next(replies)
        firehose.receive = lambda *args, **kwargs: next(packets)
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / 'data'
            self.assertTrue(firehose.cmd_read(0, 1, 2, path))
            self.assertEqual(path.read_bytes(), first + second)
            self.assertTrue(firehose.reset_allowed)

    def test_raw_read_stall_disallows_reset_before_final_ack(self):
        firehose = edl.Firehose(SimpleNamespace())
        firehose.send = lambda *args, **kwargs: None
        firehose.response = lambda: {'rawmode': 'true'}
        firehose.receive = lambda *args, **kwargs: b''
        with tempfile.TemporaryDirectory() as work:
            with self.assertRaisesRegex(edl.EdlError, 'made no progress'):
                firehose.cmd_read(0, 1, 1, Path(work) / 'data')
        self.assertFalse(firehose.reset_allowed)

    def test_configuration_rejects_non_ufs_ack(self):
        firehose = edl.Firehose(SimpleNamespace())
        firehose.send = lambda *args, **kwargs: None
        firehose.response = lambda: {'value': 'ACK', 'MemoryName': 'none'}
        with self.assertRaisesRegex(edl.EdlError, 'did not confirm UFS'):
            firehose.configure()

    def test_configuration_confirming_ufs_is_accepted(self):
        firehose = edl.Firehose(SimpleNamespace())
        firehose.send = lambda *args, **kwargs: None
        firehose.response = lambda: {'value': 'ACK', 'MemoryName': 'UFS',
                                     'MaxPayloadSizeToTargetInBytes': '1048576'}
        self.assertEqual(firehose.configure()['MemoryName'], 'UFS')

    def test_startup_drain_stops_on_timeout(self):
        firehose = edl.Firehose(SimpleNamespace())
        calls = {'count': 0}

        def receive(**kwargs):
            calls['count'] += 1
            if calls['count'] == 1:
                return (b'<?xml version="1.0"?><data><log value="hello" /></data>'
                        b'<data><response value="ACK" /></data>')
            raise TimeoutError()

        with mock.patch.object(edl, '_timeout_error', lambda: TimeoutError):
            firehose.receive = receive
            self.assertEqual(firehose.drain_startup(), 1)
        self.assertEqual(firehose.logs, ['hello'])


class ProgramTests(unittest.TestCase):
    def test_streams_chunks_with_zlp_and_accepts_ack(self):
        with tempfile.TemporaryDirectory() as folder:
            image = Path(folder) / 'abl-factory.img'
            payload = bytes(range(256)) * 16
            image.write_bytes(payload + payload)
            firehose, wire = make_firehose([{'value': 'ACK'}, {'value': 'ACK'}])
            self.assertTrue(firehose.cmd_program(4, 66566, 2, image))
            self.assertEqual([chunk for chunk in wire.sent if chunk], [payload, payload])
            self.assertEqual([chunk for chunk in wire.sent if not chunk], [b'', b''])
            self.assertTrue(firehose.reset_allowed)

    def test_short_image_is_padded_to_partition_sectors(self):
        with tempfile.TemporaryDirectory() as folder:
            image = Path(folder) / 'devinfo.bin'
            image.write_bytes(b'X' * 16)
            firehose, wire = make_firehose([{'value': 'ACK'}, {'value': 'ACK'}])
            self.assertTrue(firehose.cmd_program(4, 239752, 1, image))
            streamed = b''.join(chunk for chunk in wire.sent if chunk)
            self.assertEqual(len(streamed), SECTOR)
            self.assertTrue(streamed.startswith(b'X' * 16))

    def test_rejects_image_larger_than_partition(self):
        with tempfile.TemporaryDirectory() as folder:
            image = Path(folder) / 'too-big'
            image.write_bytes(b'X' * (SECTOR * 2))
            firehose, _ = make_firehose([{'value': 'ACK'}])
            with self.assertRaisesRegex(edl.EdlError, 'larger'):
                firehose.cmd_program(4, 1, 1, image)
            self.assertTrue(firehose.reset_allowed)

    def test_refused_program_keeps_reset_disallowed(self):
        with tempfile.TemporaryDirectory() as folder:
            image = Path(folder) / 'devinfo.bin'
            image.write_bytes(b'X' * 16)
            firehose, _ = make_firehose([{'value': 'NAK'}])
            with self.assertRaisesRegex(edl.EdlError, 'not acknowledged'):
                firehose.cmd_program(4, 239752, 1, image)
            self.assertFalse(firehose.reset_allowed)

    def test_missing_completion_ack_keeps_reset_disallowed(self):
        with tempfile.TemporaryDirectory() as folder:
            image = Path(folder) / 'devinfo.bin'
            image.write_bytes(b'X' * 16)
            firehose, _ = make_firehose([{'value': 'ACK'}, {'value': 'NAK'}])
            with self.assertRaisesRegex(edl.EdlError, 'completion'):
                firehose.cmd_program(4, 239752, 1, image)
            self.assertFalse(firehose.reset_allowed)


class FakeReader:
    def __init__(self, data, flip_on_call=None):
        self.data = data
        self.calls = 0
        self.flip_on_call = flip_on_call

    def cmd_read(self, lun, first, count, filename, display=False):
        self.calls += 1
        data = self.data
        if self.flip_on_call and self.calls >= self.flip_on_call:
            data = bytes(len(data))
        Path(filename).write_bytes(data)
        return True


class HelperTests(unittest.TestCase):
    def test_backup_records_two_reads_and_rejects_mismatch(self):
        data = b'\x01' * (SECTOR * 2)
        with tempfile.TemporaryDirectory() as folder:
            receipt = {}
            edl.backup_twice(FakeReader(data), 4, 1, 2, Path(folder) / 'devinfo.bin', receipt)
            self.assertEqual(receipt['backup']['devinfo.bin']['twice'], True)
            self.assertEqual(receipt['backup']['devinfo.bin']['sha256'], sha(data))
            with self.assertRaisesRegex(edl.EdlError, 'readback mismatch'):
                edl.backup_twice(FakeReader(data, flip_on_call=2), 4, 1, 2,
                                 Path(folder) / 'second.bin', {'backup': {}})
            self.assertFalse((Path(folder) / 'second.twice').exists())

    def test_read_exact_requires_the_full_extent(self):
        class Short:
            def cmd_read(self, lun, first, count, filename, display=False):
                Path(filename).write_bytes(bytes(SECTOR // 2))

        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(edl.EdlError, 'incomplete read'):
                edl.read_exact(Short(), 4, 1, 1, Path(folder) / 'short.bin')

    def test_write_verified_programs_and_records_readback(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'devinfo_unlocked.bin'
            source.write_bytes(b'\x02' * SECTOR)

            class Programmer:
                def cmd_program(self, lun, first, count, filename):
                    self.programmed = Path(filename).read_bytes()

                def cmd_read(self, lun, first, count, filename, display=False):
                    Path(filename).write_bytes(self.programmed)

            receipt = {}
            edl.write_verified(Programmer(), 4, 7, 1, source, sha(source.read_bytes()),
                               receipt, 'devinfo', Path(folder))
            self.assertTrue(receipt['writes']['devinfo']['verified'])
            self.assertEqual(receipt['writes']['devinfo']['bytes'], SECTOR)
            self.assertNotIn('self_test', receipt)

    def test_write_verified_rejects_a_changed_source(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'devinfo_unlocked.bin'
            source.write_bytes(b'\x02' * SECTOR)
            with self.assertRaisesRegex(edl.EdlError, 'digest changed'):
                edl.write_verified(object(), 4, 7, 1, source, sha(b'other'),
                                   {}, 'devinfo', Path(folder))
            with self.assertRaisesRegex(edl.EdlError, 'malformed'):
                edl.write_verified(object(), 4, 7, 1, source, 'nope',
                                   {}, 'devinfo', Path(folder))

    def test_write_verified_stops_when_readback_differs(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'devinfo_unlocked.bin'
            source.write_bytes(b'\x02' * SECTOR)

            class Programmer:
                def cmd_program(self, lun, first, count, filename):
                    pass

                def cmd_read(self, lun, first, count, filename, display=False):
                    Path(filename).write_bytes(bytes(SECTOR))

            with self.assertRaisesRegex(edl.EdlError, 'differ from source'):
                edl.write_verified(Programmer(), 4, 7, 1, source,
                                   sha(source.read_bytes()), {}, 'devinfo', Path(folder))

    def test_only_different_abl_slots_are_written_with_active_slot_last(self):
        factory, stock = b'F' * 16, b'S' * 16
        self.assertEqual(edl.plan_abl(factory, factory, factory), [])
        self.assertEqual(edl.plan_abl(factory, stock, factory), ['abl_b'])
        self.assertEqual(edl.plan_abl(stock, factory, factory), ['abl_a'])
        self.assertEqual(edl.plan_abl(stock, stock, factory), ['abl_a', 'abl_b'])


class SaharaTests(unittest.TestCase):
    def setUp(self):
        self.target = support.make_target()

    def test_verified_sahara_requires_two_hellos_and_uploads_the_loader(self):
        cdc = support.FakeCdc(self.target.product)
        protocol = support.FakeProtocol(serial=int(self.target.serial, 16))
        receipt = edl.verify_sahara(cdc, protocol, self.target)
        self.assertEqual(receipt, {'serial': self.target.serial, 'version': 3})
        self.assertEqual(protocol.calls, 2)

    def test_unopenable_or_changed_device_is_rejected(self):
        with self.assertRaisesRegex(edl.EdlError, 'could not open'):
            edl.verify_sahara(support.FakeCdc(self.target.product, connected=False),
                              support.FakeProtocol(), self.target)
        with self.assertRaisesRegex(edl.EdlError, 'descriptor changed'):
            edl.verify_sahara(support.FakeCdc('QUSB_BULK_CID:0437_SN:DEADBEEF'),
                              support.FakeProtocol(), self.target)

    def test_sahara_hello_identity_rules(self):
        class NotSahara(support.FakeProtocol):
            def connect(self):
                return {'mode': 'firehose'}

        with self.assertRaisesRegex(edl.EdlError, 'fresh Sahara HELLO'):
            edl.verify_sahara(support.FakeCdc(self.target.product), NotSahara(), self.target)
        with self.assertRaisesRegex(edl.EdlError, 'serial mismatch'):
            edl.verify_sahara(support.FakeCdc(self.target.product),
                              support.FakeProtocol(serial=0xDEADBEEF), self.target)

        class NoInfo(support.FakeProtocol):
            def cmd_info(self, version=None):
                return False

        with self.assertRaisesRegex(edl.EdlError, 'identity unavailable'):
            edl.verify_sahara(support.FakeCdc(self.target.product), NoInfo(), self.target)

        class SecondHelloWrong(support.FakeProtocol):
            def connect(self):
                self.calls += 1
                if self.calls == 1:
                    return {'mode': 'sahara', 'data': SimpleNamespace(version=3)}
                return {'mode': 'firehose'}

        with self.assertRaisesRegex(edl.EdlError, 'second Sahara HELLO'):
            edl.verify_sahara(support.FakeCdc(self.target.product),
                              SecondHelloWrong(serial=int(self.target.serial, 16)), self.target)

        with self.assertRaisesRegex(edl.EdlError, 'did not transition'):
            edl.verify_sahara(support.FakeCdc(self.target.product),
                              support.FakeProtocol(serial=int(self.target.serial, 16),
                                                   upload='sahara'), self.target)


class DependencyTests(unittest.TestCase):
    def test_missing_edlclient_is_a_clear_dependency_error(self):
        with mock.patch.dict(sys.modules, {'edlclient': None}):
            with self.assertRaisesRegex(edl.EdlDependencyError, 'pip install edlclient'):
                edl.prepare_upstream(Path('/tmp/loader.elf'))

    def test_prepare_upstream_returns_a_pinned_pair(self):
        fake_cdc = SimpleNamespace(timeout=None)
        fake_protocol = SimpleNamespace(programmer=None)
        with mock.patch.dict(sys.modules, {
                'edlclient.Library.Connection.usblib':
                    SimpleNamespace(usb_class=lambda **kwargs: fake_cdc),
                'edlclient.Library.sahara':
                    SimpleNamespace(sahara=lambda cdc, **kwargs: fake_protocol)}):
            cdc, protocol = edl.prepare_upstream(Path('/tmp/loader.elf'))
        self.assertIs(cdc, fake_cdc)
        self.assertEqual(protocol.programmer, '/tmp/loader.elf')
        self.assertEqual(cdc.timeout, 1500)


class ConnectFirehoseTests(unittest.TestCase):
    def test_configure_payload_limit_is_applied(self):
        class Fake:
            def __init__(self, cdc):
                self.cdc = cdc
                self.max_payload = 0

            def drain_startup(self):
                return 0

            def configure(self):
                return {'MemoryName': 'UFS', 'MaxPayloadSizeToTargetInBytes': '1048576'}

        firehose, config = edl.connect_firehose(object(), firehose_factory=Fake, delay=0)
        self.assertEqual(firehose.max_payload, 1048576)
        self.assertEqual(config['MemoryName'], 'UFS')

    def test_configure_retries_and_never_reports_false_success(self):
        class Flaky:
            attempts = 0

            def __init__(self, cdc):
                self.max_payload = 0

            def drain_startup(self):
                return 0

            def configure(self):
                Flaky.attempts += 1
                if Flaky.attempts < 2:
                    raise edl.EdlError('not ready')
                return {'MemoryName': 'UFS', 'MaxPayloadSizeToTargetInBytes': '1048576'}

        firehose, _ = edl.connect_firehose(object(), firehose_factory=Flaky, delay=0)
        self.assertEqual(firehose.max_payload, 1048576)

        class Broken(Flaky):
            def configure(self):
                raise edl.EdlError('still not ready')

        with self.assertRaisesRegex(edl.EdlError, 'configure failed'):
            edl.connect_firehose(object(), firehose_factory=Broken, delay=0)

    def test_unexpected_payload_limit_is_rejected(self):
        class Huge:
            def __init__(self, cdc):
                pass

            def drain_startup(self):
                return 0

            def configure(self):
                return {'MemoryName': 'UFS',
                        'MaxPayloadSizeToTargetInBytes': str(edl.MAX_PAYLOAD + 1)}

        with self.assertRaisesRegex(edl.EdlError, 'payload limit'):
            edl.connect_firehose(object(), firehose_factory=Huge, delay=0)


if __name__ == '__main__':
    unittest.main()
