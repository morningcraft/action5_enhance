"""One-session Qualcomm Sahara/Firehose support for Action 5 Pro preparation.

Everything that touches the wire lives here: exactly one Sahara upload, one
Firehose negotiation, GPT validation, a twice-read backup, an empty-write
self-test, ordered writes with a per-partition readback, and a final normal
reset.  The session is deliberately single-shot; every check runs before the
first real write, and both ABL slots are backed up before programming. Any attempted ABL
write is restored on failure, including partial writes and failed readback.

Safety semantics kept from the original hardware-tested implementation:

* one fresh Sahara HELLO, serial pinned to the selected device;
* a second HELLO is required before the loader upload;
* ``configure`` must confirm UFS before anything is trusted;
* every backup partition is read twice and compared;
* the program path is proven by rewriting existing bytes (empty write) before
  any real image is sent;
* every write is read back and compared with the expected digest;
* on failure the session stops and restores every attempted ABL slot; an
  incomplete rollback keeps the device in the loader for explicit recovery.

``edlclient`` is an optional host dependency.  Importing this module does not
import it; :func:`prepare_upstream` raises :class:`EdlDependencyError` with an
install hint when it is missing.
"""
import hashlib
import json
import logging
from pathlib import Path
import re
import struct
import sys
import time
import xml.etree.ElementTree as ET
import zlib

from abl_derive import AblDeriveError, derive_abl

VID, PID = 0x05C6, 0x9008
SECTOR = 4096
BOOT_PARTITIONS = {'devinfo': 1, 'abl_a': 256, 'abl_b': 256}
# Primary GPT reads: UFS LUN 4 keeps its primary header plus a longer table run.
GPT_LUNS = {0: 3, 1: 3, 2: 3, 3: 3, 4: 5, 5: 3}
MAX_PAYLOAD = 16 * 1024 * 1024
DEFAULT_PAYLOAD = 1024 * 1024
DERIVED_ABL_NAME = 'abl-derived.img'
ABL_STOCK_SHA256 = 'c7e1b5c33a4ef860e5f8085cba5340694c93f1a56b79b25a667a5a1a296cb469'
SHA256 = re.compile(r'^[0-9a-f]{64}$')
EDLCLIENT_HINT = ('edlclient is not installed: pip install edlclient, '
                  'or point A5_EDL_PYTHON at an interpreter that already has it')


class EdlError(RuntimeError):
    """A protocol, geometry or verification rule was violated."""


class EdlDependencyError(EdlError):
    """An optional host dependency (edlclient) is missing."""


def digest(data):
    return hashlib.sha256(data).hexdigest()


def digest_file(path):
    checksum = hashlib.sha256()
    with Path(path).open('rb') as source:
        for block in iter(lambda: source.read(128 * 1024), b''):
            checksum.update(block)
    return checksum.hexdigest()


def gpt_partitions(data):
    """Validate the primary GPT in one LUN read and return its live extents."""
    if len(data) < 2 * SECTOR:
        raise EdlError('GPT read is shorter than two sectors')
    header = data[SECTOR:2 * SECTOR]
    if header[:8] != b'EFI PART':
        raise EdlError('missing GPT header')
    size, crc = struct.unpack_from('<II', header, 12)
    if not 92 <= size <= SECTOR:
        raise EdlError('GPT header size')
    if zlib.crc32(header[:16] + bytes(4) + header[20:size]) != crc:
        raise EdlError('GPT header CRC')
    offset, count, width, table_crc = struct.unpack_from('<QIII', header, 72)
    if width < 128 or width % 8 or not 0 < count <= 1024:
        raise EdlError('GPT entry dimensions')
    start = offset * SECTOR
    table = data[start:start + count * width]
    if len(table) != count * width or zlib.crc32(table) != table_crc:
        raise EdlError('GPT table CRC')
    partitions = {}
    for index in range(count):
        row = table[index * width:(index + 1) * width]
        if not any(row[:16]):
            continue
        name = row[56:128].decode('utf-16le').split('\x00', 1)[0]
        first, last = struct.unpack_from('<QQ', row, 32)
        if first > last or name in partitions:
            raise EdlError('GPT partition layout')
        partitions[name] = (first, last - first + 1)
    return partitions


def boot_geometry(gpts, expected=None):
    """Return validated (lun, first, sectors) extents for the boot partitions."""
    expected = dict(expected or BOOT_PARTITIONS)
    extents = {}
    for lun, raw in gpts.items():
        for name, (first, count) in gpt_partitions(raw).items():
            if name not in expected:
                continue
            if name in extents:
                raise EdlError('ambiguous partition in GPT: ' + name)
            extents[name] = (lun, first, count)
    if set(extents) != set(expected):
        raise EdlError('missing boot partition in GPT: '
                       + ', '.join(sorted(set(expected) - set(extents))))
    for name, sectors in expected.items():
        if extents[name][0] != 4 or extents[name][2] != sectors:
            raise EdlError('unexpected boot partition geometry: ' + name)
    return extents


def prepare_upstream(loader):
    """Construct the edlclient USB/sahara pair for the single pinned loader."""
    try:
        from edlclient.Library.Connection.usblib import usb_class
        from edlclient.Library.sahara import sahara
    except ImportError as error:
        raise EdlDependencyError(EDLCLIENT_HINT) from error
    cdc = usb_class(portconfig=[[VID, PID, 0]], loglevel=logging.INFO)
    cdc.timeout = 1500
    protocol = sahara(cdc, loglevel=logging.INFO)
    protocol.programmer = str(loader)
    return cdc, protocol


def verify_sahara(cdc, protocol, target):
    """Open the selected device and prove its Sahara identity, then upload the loader."""
    if not cdc.connect():
        raise EdlError('could not open the verified 9008 target')
    if cdc.device.product != target.product:
        raise EdlError('USB descriptor changed before Sahara: %r' % (cdc.device.product,))
    hello = protocol.connect()
    if hello.get('mode') != 'sahara' or 'data' not in hello:
        raise EdlError('fresh Sahara HELLO required')
    version = hello['data'].version
    if not protocol.cmd_info(version=version) or protocol.serial is None:
        raise EdlError('Sahara identity unavailable')
    if int(protocol.serial) & 0xffffffff != int(target.serial, 16):
        raise EdlError('Sahara serial mismatch: expected %s' % target.serial)
    hello = protocol.connect()
    if hello.get('mode') != 'sahara':
        raise EdlError('expected a second Sahara HELLO')
    if protocol.upload_loader(version=version) != 'firehose':
        raise EdlError('loader upload did not transition to Firehose')
    return {'serial': target.serial, 'version': version}


def _timeout_error():
    try:
        from usb.core import USBTimeoutError
        return USBTimeoutError
    except ImportError:
        return TimeoutError


class Firehose:
    """Parse Firehose XML and raw UFS data as separate USB transfers."""

    def __init__(self, cdc):
        self.cdc = cdc
        self.pending = b''
        self.logs = []
        self.reset_allowed = True
        self.max_payload = DEFAULT_PAYLOAD

    def receive(self, size=16384, timeout=1200):
        return bytes(self.cdc.EP_IN.read(size, timeout=timeout))

    def send(self, item, **attrs):
        data = ET.Element('data')
        ET.SubElement(data, item, {name: str(value) for name, value in attrs.items()})
        payload = b'<?xml version="1.0" ?>' + ET.tostring(data, encoding='ascii')
        if self.cdc.EP_OUT.write(payload, timeout=2000) != len(payload):
            raise EdlError('short Firehose command write')

    def response(self):
        for _ in range(24):
            self.pending = self.pending.lstrip(b'\x00 \r\n\t')
            if b'</data>' not in self.pending:
                self.pending += self.receive()
                continue
            boundary = self.pending.index(b'</data>') + len(b'</data>')
            message, self.pending = self.pending[:boundary], self.pending[boundary:]
            if not message.startswith(b'<?xml') and not message.startswith(b'<data'):
                raise EdlError('non-XML bytes during Firehose acknowledgement')
            document = ET.fromstring(message)
            for element in document.findall('log'):
                self.logs.append(element.get('value', '')[:240])
            result = document.find('response')
            if result is not None:
                if result.get('value') != 'ACK':
                    raise EdlError('Firehose NAK: ' + ' | '.join(self.logs[-3:]))
                return result.attrib
        raise EdlError('missing Firehose ACK')

    def drain_startup(self):
        timeout_error = _timeout_error()
        count = 0
        for _ in range(30):
            try:
                packet = self.receive(size=1024 * 1024, timeout=600)
            except timeout_error:
                return count
            if not packet:
                return count
            count += packet.count(b'<?xml')
            for fragment in re.findall(rb'<data>.*?</data>', packet, flags=re.S):
                try:
                    for element in ET.fromstring(fragment).findall('log'):
                        self.logs.append(element.get('value', '')[:240])
                except ET.ParseError:
                    continue
        raise EdlError('Firehose startup chatter did not drain')

    def configure(self):
        self.send('configure', MemoryName='UFS', Verbose=0, AlwaysValidate=0,
                  MaxDigestTableSizeInBytes=2048,
                  MaxPayloadSizeToTargetInBytes=DEFAULT_PAYLOAD,
                  ZLPAwareHost=1, SkipStorageInit=0, SkipWrite=0)
        result = self.response()
        if result.get('MemoryName', '').lower() != 'ufs':
            raise EdlError('loader did not confirm UFS: %r' % (result,))
        return result

    def cmd_read(self, lun, first, count, filename, display=False):
        self.reset_allowed = False
        self.send('read', SECTOR_SIZE_IN_BYTES=SECTOR, num_partition_sectors=count,
                  physical_partition_number=lun, start_sector=first)
        if self.response().get('rawmode') != 'true':
            raise EdlError('missing raw-mode ACK')
        if self.pending.strip(b'\x00 \r\n\t'):
            raise EdlError('unexpected data after raw-mode ACK')
        self.pending = b''
        left = count * SECTOR
        empty_packets = 0
        with open(filename, 'xb') as output:
            while left:
                chunk = self.receive(min(262144, left), timeout=2500)
                if not chunk:
                    # This loader terminates aligned batches with a USB ZLP.
                    empty_packets += 1
                    if empty_packets > 8:
                        raise EdlError('raw UFS transfer made no progress')
                    continue
                empty_packets = 0
                if len(chunk) > left or (len(chunk) % 512 and chunk.startswith(b'<?xml')):
                    raise EdlError('invalid raw UFS transfer')
                output.write(chunk)
                left -= len(chunk)
        if self.response().get('rawmode') not in (None, 'false'):
            raise EdlError('invalid final read ACK')
        self.reset_allowed = True
        return True

    def write_raw(self, data):
        if self.cdc.EP_OUT.write(data, timeout=8000) != len(data):
            raise EdlError('short UFS data write')
        # The loader expects a zero-length packet to close each raw batch.
        self.cdc.EP_OUT.write(b'', timeout=8000)

    def cmd_program(self, lun, first, count, filename):
        data = Path(filename).read_bytes()
        if len(data) > count * SECTOR:
            raise EdlError('image larger than partition: ' + Path(filename).name)
        if len(data) < count * SECTOR:
            data = data.ljust(count * SECTOR, b'\x00')
        self.reset_allowed = False
        self.send('program', SECTOR_SIZE_IN_BYTES=SECTOR,
                  num_partition_sectors=count, physical_partition_number=lun,
                  start_sector=first)
        if self.response().get('value') != 'ACK':
            raise EdlError('program not acknowledged: ' + Path(filename).name)
        offset = 0
        while offset < len(data):
            chunk = data[offset:offset + self.max_payload]
            offset += len(chunk)
            self.write_raw(chunk)
        if self.response().get('value') != 'ACK':
            raise EdlError('program completion not acknowledged: ' + Path(filename).name)
        self.reset_allowed = True
        return True

    def reset(self):
        self.send('power', value='reset')
        return self.response().get('value') == 'ACK'


class SessionHandle:
    """One uploaded Firehose session plus the transport it owns."""

    def __init__(self, cdc, firehose=None, receipt=None):
        self.cdc = cdc
        self.firehose = firehose
        self.receipt = receipt or {}
        self.uploaded = False

    def close(self):
        try:
            self.cdc.close(reset=False)
        except Exception:  # noqa: BLE001 - a closed transport must not mask the real error
            pass


def connect_firehose(cdc, firehose_factory=None, retries=4, delay=1.5):
    """Drain startup chatter and negotiate UFS, retrying the first configure."""
    factory = firehose_factory or Firehose
    firehose = factory(cdc)
    firehose.drain_startup()
    config, last_error = None, None
    for _ in range(retries):
        try:
            config = firehose.configure()
            break
        except Exception as error:  # noqa: BLE001 - the loader can still be initialising
            last_error = error
            if delay:
                time.sleep(delay)
    if config is None:
        raise EdlError('Firehose configure failed: ' + str(last_error))
    try:
        payload = int(config.get('MaxPayloadSizeToTargetInBytes', DEFAULT_PAYLOAD))
    except (TypeError, ValueError) as error:
        raise EdlError('loader returned a non-numeric Firehose payload limit') from error
    if not 0 < payload <= MAX_PAYLOAD:
        raise EdlError('unexpected Firehose payload limit: %r' % (payload,))
    firehose.max_payload = payload
    return firehose, config


def start_session(loader, target, firehose_factory=None, delay=1.5):
    """Open exactly one Sahara/Firehose session for the selected target."""
    cdc, protocol = prepare_upstream(loader)
    handle = SessionHandle(cdc)
    try:
        handle.receipt['sahara'] = verify_sahara(cdc, protocol, target)
        handle.firehose, config = connect_firehose(cdc, firehose_factory, delay=delay)
        handle.receipt['configure'] = config
        handle.uploaded = True
        return handle
    except Exception:
        handle.close()
        raise


def read_exact(firehose, lun, first, count, path):
    """Read one extent and require the exact byte length."""
    path = Path(path)
    if path.exists():
        path.unlink()
    firehose.cmd_read(lun, first, count, str(path), display=False)
    data = path.read_bytes()
    if len(data) != count * SECTOR:
        raise EdlError('incomplete read: ' + path.name)
    return data


def read_gpts(firehose, session):
    """Read the six primary GPTs in one session."""
    session = Path(session)
    gpts = {}
    for lun, count in sorted(GPT_LUNS.items()):
        gpts[lun] = read_exact(firehose, lun, 0, count, session / ('gpt_main%d.bin' % lun))
    return gpts


def backup_twice(firehose, lun, first, count, path, entry):
    """Read a partition twice, compare, and record the verified backup."""
    path = Path(path)
    first_read = read_exact(firehose, lun, first, count, path)
    again = read_exact(firehose, lun, first, count, path.with_suffix('.twice'))
    path.with_suffix('.twice').unlink()
    if again != first_read:
        raise EdlError('readback mismatch while backing up ' + path.name)
    entry.setdefault('backup', {})[path.name] = {
        'bytes': len(first_read), 'sha256': digest(first_read), 'twice': True,
        'lun': lun, 'first': first, 'sectors': count,
    }
    return first_read


def write_verified(firehose, lun, first, count, source, expected_sha256, entry,
                   label, session_dir, section='writes'):
    """Verify the source, program it, read it back and compare the digest."""
    source = Path(source)
    if not SHA256.match(expected_sha256 or ''):
        raise EdlError('expected SHA-256 is malformed for ' + label)
    if not source.is_file():
        raise EdlError('write source missing: ' + label)
    if digest_file(source) != expected_sha256:
        raise EdlError('write source digest changed before programming: ' + label)
    started = time.time()
    firehose.cmd_program(lun, first, count, str(source))
    written = read_exact(firehose, lun, first, count, Path(session_dir) / (label + '.after.bin'))
    if digest(written) != expected_sha256:
        raise EdlError('written bytes differ from source: ' + label)
    record = {'bytes': count * SECTOR, 'sha256': expected_sha256, 'verified': True,
              'seconds': round(time.time() - started, 1),
              'lun': lun, 'first': first, 'sectors': count}
    entry.setdefault('writes', {})[label] = record
    if section != 'writes':
        entry.setdefault(section, {})[label] = dict(record)
    return written


def self_test(firehose, extents, origin, entry, session, userdata=None, before_abl=None,
              test_devinfo=True):
    """Prove the program path by rewriting existing bytes before any real change.

    Three shapes cover LUN 4 single-sector, LUN 4 multi-chunk and LUN 0 writes.
    Nothing changes on the device because every byte written is the byte that is
    already there, and each write is read back and compared.
    """
    backup = entry['backup']
    if test_devinfo:
        write_verified(firehose, extents['devinfo'][0], extents['devinfo'][1],
                       extents['devinfo'][2], Path(session) / 'devinfo.bin',
                       backup['devinfo.bin']['sha256'], entry, 'self_test_devinfo',
                       session, section='self_test')
    if before_abl:
        before_abl('abl_b', 'self-test')
    write_verified(firehose, extents['abl_b'][0], extents['abl_b'][1],
                   extents['abl_b'][2], Path(session) / 'abl_b.bin',
                   backup['abl_b.bin']['sha256'], entry, 'self_test_abl_b',
                   session, section='self_test')
    if userdata is not None:
        sector = Path(session) / 'userdata-sector0.bin'
        sector.write_bytes(origin['userdata'][:SECTOR])
        write_verified(firehose, 0, userdata[0], 1, sector,
                       digest(origin['userdata'][:SECTOR]), entry,
                       'self_test_userdata', session, section='self_test')


def plan_abl(current_a, current_b, factory):
    """Return differing slots in deterministic order, independent of active slot."""
    slots = [name for name, current in (('abl_a', current_a), ('abl_b', current_b))
             if current != factory]
    return slots


def _material_for_write(materials, partition, label):
    """Re-verify a selected image before the harmless self-test or any write."""
    try:
        item = materials.for_partition(partition)
    except Exception as error:  # callers must not invent missing device-specific bytes
        if partition == 'devinfo':
            raise EdlError('devinfo generation contract is pending; provide a pinned '
                           'devinfo_unlocked.bin override') from error
        raise EdlError('required material is unavailable: ' + label) from error
    source = Path(item['path'])
    if not source.is_file() or source.stat().st_size != item['bytes'] or digest_file(source) != item['sha256']:
        raise EdlError('material source changed before session: ' + label)
    return item


def _loader_for_start(materials):
    """Close the final verify-to-Sahara window for the Firehose loader."""
    try:
        _, item = materials._loader_entry()
    except Exception as error:
        raise EdlError('required Firehose loader is unavailable') from error
    source = Path(item['path'])
    if not source.is_file() or source.stat().st_size != item['bytes'] or digest_file(source) != item['sha256']:
        raise EdlError('Firehose loader changed before session')
    return source


def _stock_abl_from_sessions(output, serial):
    """Find a verified stock ABL in this Workbench's earlier prep sessions.

    Recovery path for a camera whose two slots already contain an engineering
    image (e.g. after an earlier PoC/Android write).  Only a session recorded
    for this exact serial and a file matching the pinned stock SHA-256 is used;
    the backup remains on this machine and is not a user-supplied material.
    """
    sessions = Path(output).parent
    if not sessions.is_dir():
        return None
    for session in sorted((p for p in sessions.iterdir() if p.is_dir()), reverse=True):
        receipt_path = session / 'receipt.json'
        if not receipt_path.is_file():
            continue
        try:
            receipt = json.loads(receipt_path.read_text())
        except (OSError, ValueError):
            continue
        if not str(receipt.get('mode') or '').startswith('engineering-preparation'):
            continue
        target = receipt.get('target') if isinstance(receipt.get('target'), dict) else {}
        if (receipt.get('serial') or target.get('serial')) not in (None, serial):
            continue
        for slot in ('abl_a', 'abl_b'):
            candidate = session / (slot + '.bin')
            if candidate.is_file() and digest_file(candidate) == ABL_STOCK_SHA256:
                return slot, candidate.read_bytes(), session.name
    return None


def _derive_abl_from_stock(origin, output, entry, serial):
    """Derive the candidate ABL from a stock image belonging to this device.

    Runs after both ABL backups are verified and before any program command,
    including the harmless self-test.  Tries the current ``abl_a``/``abl_b``
    slots, then this Workbench's earlier serial-bound stock backup.  The derived
    image is written into the session directory and recorded by digest; the EDL
    write path below consumes that file exactly like an engineering image.
    """
    derived = None
    slot = None
    source_kind = 'device-slot'
    source_session = None
    errors = []
    for candidate_slot in ('abl_a', 'abl_b'):
        try:
            derived = derive_abl(origin[candidate_slot])
            slot = candidate_slot
            break
        except AblDeriveError as error:
            errors.append(str(error))
    if derived is None:
        backup = _stock_abl_from_sessions(output, serial)
        if backup is None:
            raise EdlError(errors[-1] if errors else
                           'ABL 不是本路线支持的 stock 基线（abl_a/abl_b 均不匹配）')
        slot, stock, source_session = backup
        source_kind = 'session-backup'
        try:
            derived = derive_abl(stock)
        except AblDeriveError as error:
            raise EdlError(str(error)) from error
    image = derived.pop('image')
    path = Path(output) / DERIVED_ABL_NAME
    path.write_bytes(image)
    if digest_file(path) != derived['derived_sha256']:
        raise EdlError('derived ABL changed after it was written')
    derived.setdefault('source_slot', slot)
    derived.setdefault('source_kind', source_kind)
    if source_session:
        derived.setdefault('source_session', source_session)
    entry['abl_derived'] = derived
    return {'name': DERIVED_ABL_NAME, 'path': path,
            'sha256': derived['derived_sha256'], 'bytes': len(image),
            'sectors': 256}


def _minimal_unlock_devinfo(origin, output, entry):
    """Build the D1 payload from this device's backed-up devinfo only."""
    if len(origin) != SECTOR:
        raise EdlError('minimal-unlock devinfo must be exactly 4096 bytes')
    if origin[:13] != b'ANDROID-BOOT!':
        raise EdlError('minimal-unlock devinfo magic mismatch')
    flags = (origin[0x10], origin[0x18])
    before = digest(origin)
    entry['devinfo_before_sha256'] = before
    entry['devinfo_flags_before'] = {'0x10': flags[0], '0x18': flags[1]}
    if flags == (1, 1):
        entry.update({'devinfo_generated': False, 'devinfo_status': 'already-unlocked',
                      'devinfo_after_sha256': before,
                      'devinfo_sha256': before,
                      'devinfo_flags_after': {'0x10': 1, '0x18': 1}})
        entry['devinfo'] = {'mode': 'minimal-unlock', 'status': 'already-unlocked',
                            'before_sha256': before, 'after_sha256': before}
        return None
    if flags != (0, 0):
        raise EdlError('minimal-unlock devinfo flags must both be 0 or both be 1')
    generated = bytearray(origin)
    generated[0x10] = generated[0x18] = 1
    changed = [index for index, (old, new) in enumerate(zip(origin, generated)) if old != new]
    if changed != [0x10, 0x18]:
        raise EdlError('minimal-unlock devinfo would modify bytes beyond unlock flags')
    path = Path(output) / 'devinfo-minimal-unlocked.bin'
    path.write_bytes(generated)
    after = digest(generated)
    entry.update({'devinfo_generated': True, 'devinfo_status': 'generated',
                  'devinfo_after_sha256': after, 'devinfo_sha256': after,
                  'devinfo_flags_after': {'0x10': 1, '0x18': 1}})
    entry['devinfo'] = {'mode': 'minimal-unlock', 'status': 'generated',
                        'before_sha256': before, 'after_sha256': after}
    return {'path': path, 'sha256': after, 'bytes': len(generated), 'sectors': 1}


def _write_receipt(session, entry):
    target = Path(session) / 'receipt.json'
    target.write_text(json.dumps(entry, ensure_ascii=False, indent=2, sort_keys=True) + '\n')


def run_unlock(materials, output, target, profile=None, reset=True, start=None, log=None,
               include_userdata=False, extensions_installed=None, data_guard=None):
    """Run the single preparation session for one verified 9008 target.

    ``materials`` is :class:`foundation.prep.images.Materials`; ``start`` is
    injectable so the whole session can be rehearsed against a virtual Firehose
    without hardware.
    """
    started = time.time()
    output = Path(output)
    if output.exists():
        raise EdlError('session directory already exists: ' + str(output))
    output.mkdir(mode=0o700, parents=True)
    entry = {
        'schema': 2,
        'mode': 'engineering-preparation',
        'target': target.as_dict() if hasattr(target, 'as_dict') else dict(target),
        'serial': target.serial,
        'profile': (profile or {}).get('id'),
        'materials': materials.receipt() if hasattr(materials, 'receipt') else {},
        'backup': {}, 'writes': {}, 'self_test': {}, 'readback': {}, 'stages': [],
        'userdata_skipped': not include_userdata,
        'userdata': ({'written': False, 'reason': 'default-safe'} if not include_userdata
                     else {'written': False, 'reason': 'requested'}),
        'boot_verification': {'status': 'pending'},
        'extensions_installed': extensions_installed,
        'data_guard': data_guard,
        'devinfo_generation': ('target-backup-minimal-unlock'
                               if getattr(materials, 'devinfo_mode', None) == 'minimal-unlock'
                               else 'pending-contract'),
        'route': getattr(materials, 'route', 'legacy-engineering'),
        'abl_hashes': {}, 'abl_attempts': [],
        'abl_policy': 'restore-all-attempted-slots', 'active_slot': 'unknown',
    }

    def stage(name, detail=None):
        row = {'stage': name, 'at': round(time.time() - started, 2)}
        if detail is not None:
            row['detail'] = detail
        entry['stages'].append(row)
        _write_receipt(output, entry)
        if log:
            log('[%7.2fs] %s%s' % (row['at'], name, (': %s' % (detail,)) if detail else ''))

    def before_abl(slot, phase):
        entry['abl_attempts'].append({'slot': slot, 'phase': phase})
        stage('abl-program-attempt', {'slot': slot, 'phase': phase})

    handle = None
    failure = None
    extents = {}
    origin = {}
    try:
        # Re-check every selected payload before any program command, including
        # the empty-write self-test. This closes the verify-to-write window.
        minimal_unlock = getattr(materials, 'devinfo_mode', None) == 'minimal-unlock'
        if minimal_unlock and include_userdata:
            raise EdlError('self-built route never permits userdata')
        devinfo = None if minimal_unlock else _material_for_write(materials, 'devinfo', 'devinfo')
        # The self-built route derives the candidate from this device's own
        # twice-read stock ABL after the backup, so it has no ABL material.
        abl = None if minimal_unlock else _material_for_write(materials, 'abl', 'abl')
        user = (_material_for_write(materials, 'userdata', 'userdata')
                if include_userdata else None)
        loader = _loader_for_start(materials)
        handle = (start or start_session)(loader, target)
        entry['sahara'] = handle.receipt.get('sahara', {})
        entry['configure'] = handle.receipt.get('configure', {})
        firehose = handle.firehose
        stage('sahara-verified', target.serial)
        # 1. GPTs and geometry, before a single byte is changed.
        gpts = read_gpts(firehose, output)
        extents = boot_geometry(gpts)
        userdata = None
        entry['geometry'] = {'extents': {name: list(value) for name, value in extents.items()}}
        if include_userdata:
            partitions = gpt_partitions(gpts[0])
            userdata = partitions.get('userdata')
            if userdata is None:
                raise EdlError('userdata partition is missing from the LUN 0 GPT')
            expected_sectors = int(materials.sectors_for('userdata'))
            if userdata[1] != expected_sectors:
                raise EdlError('unexpected userdata geometry: %d sectors' % (userdata[1],))
            entry['geometry']['userdata'] = [0, userdata[0], userdata[1]]
        stage('geometry-validated', entry['geometry']['extents'])
        # 2. Backups, each read twice and compared.
        for name in ('devinfo', 'abl_a', 'abl_b'):
            lun, first, count = extents[name]
            origin[name] = backup_twice(firehose, lun, first, count,
                                        output / (name + '.bin'), entry)
        if include_userdata:
            origin['userdata'] = backup_twice(firehose, 0, userdata[0], userdata[1],
                                              output / 'userdata.bin', entry)
        entry['abl_hashes'] = {name: digest(origin[name]) for name in ('abl_a', 'abl_b')}
        stage('backup-verified', {name: digest(data) for name, data in origin.items()})
        if minimal_unlock:
            # Derive the candidate ABL from the verified stock slot before any
            # program command, including the otherwise harmless self-test.
            abl = _derive_abl_from_stock(origin, output, entry, target.serial)
            stage('abl-derived', {'source_sha256': entry['abl_derived']['source_sha256'],
                                  'payload_sha256': entry['abl_derived']['payload_sha256'],
                                  'derived_sha256': entry['abl_derived']['derived_sha256'],
                                  'patches': len(entry['abl_derived']['patches']),
                                  'compression': entry['abl_derived']['compression']['mode']})
            # Validate and construct D1 before *any* program command, including
            # the otherwise harmless devinfo self-test.
            devinfo = _minimal_unlock_devinfo(origin['devinfo'], output, entry)
            stage('devinfo-minimal-validated', entry['devinfo_status'])
        else:
            # The legacy self-test is still a program command. Mark it before
            # issuing it so a partial transport failure also restores devinfo.
            entry['devinfo_program_attempted'] = True
            stage('devinfo-self-test-attempt')
        # 3. Empty-write self-test proves the program path.
        self_test(firehose, extents, origin, entry, output, userdata, before_abl=before_abl,
                  test_devinfo=not minimal_unlock)
        stage('program-self-test-verified', sorted(entry['self_test']))
        # 4. Unlocked devinfo.
        if devinfo is not None:
            entry['devinfo_program_attempted'] = True
            stage('devinfo-program-attempt')
            write_verified(firehose, 4, extents['devinfo'][1], extents['devinfo'][2],
                           devinfo['path'], devinfo['sha256'], entry, 'devinfo', output)
            stage('devinfo-unlocked')
        else:
            stage('devinfo-already-unlocked')
        # 5. Only differing ABL slots. Both originals are already backed up;
        # recovery covers every attempted slot without assuming an active slot.
        if abl is None:
            raise EdlError('engineering ABL is unavailable before write')
        if digest_file(abl['path']) != abl['sha256']:
            raise EdlError('ABL source digest changed before programming')
        entry['abl_sha256'] = abl['sha256']
        factory = Path(abl['path']).read_bytes()
        for slot in plan_abl(origin['abl_a'], origin['abl_b'], factory):
            before_abl(slot, 'engineering-image')
            write_verified(firehose, 4, extents[slot][1], extents[slot][2],
                           abl['path'], abl['sha256'], entry, slot, output)
            stage('abl-written', slot)
        if not any(name in entry['writes'] for name in ('abl_a', 'abl_b')):
            stage('abl-unchanged')
        # 6. Engineering userdata is an explicit, opt-in destructive operation.
        if include_userdata:
            write_verified(firehose, 0, userdata[0], userdata[1],
                           user['path'], user['sha256'], entry, 'userdata', output)
            entry['userdata'] = {'written': True, 'sha256': user['sha256']}
            stage('userdata-written')
        else:
            stage('userdata-skipped', 'default-safe')
    except Exception as error:  # noqa: BLE001 - recorded, rolled back and re-raised
        failure = error
        entry['error'] = '%s: %s' % (type(error).__name__, error)
        stage('failed', entry['error'])
        # An attempted program may have changed bytes even if write_verified
        # never returned. Restore each slot once, in reverse last-touch order.
        attempts = dict.fromkeys(row['slot'] for row in reversed(entry['abl_attempts']))
        if handle is not None and handle.firehose is not None:
            for slot in attempts:
                try:
                    lun, first, sectors = extents[slot]
                    write_verified(handle.firehose, lun, first, sectors,
                                   output / (slot + '.bin'),
                                   entry['backup'][slot + '.bin']['sha256'],
                                   entry, slot + '_rollback', output)
                    stage('abl-rollback-ok', slot)
                except Exception as rollback_error:
                    entry.setdefault('rollback_errors', {})[slot] = str(rollback_error)
                    stage('abl-rollback-failed', {'slot': slot, 'error': str(rollback_error)})
            if entry.get('rollback_errors'):
                entry['rollback_error'] = 'ABL rollback incomplete; loader retained for recovery'
            if entry.get('devinfo_program_attempted'):
                try:
                    lun, first, sectors = extents['devinfo']
                    write_verified(handle.firehose, lun, first, sectors,
                                   output / 'devinfo.bin',
                                   entry['backup']['devinfo.bin']['sha256'], entry,
                                   'devinfo_rollback', output)
                    stage('devinfo-rollback-ok')
                except Exception as rollback_error:
                    entry.setdefault('rollback_errors', {})['devinfo'] = str(rollback_error)
                    stage('devinfo-rollback-failed', {'error': str(rollback_error)})
            if entry.get('rollback_errors'):
                entry['rollback_error'] = 'rollback incomplete; loader retained for recovery'
        raise
    finally:
        try:
            wrote_something = bool(entry['writes'])
            should_reset = bool(reset and not entry.get('rollback_errors')
                                and (failure is None or wrote_something))
            entry['reset_skipped'] = not should_reset
            if (handle is not None and handle.uploaded and handle.firehose is not None
                    and getattr(handle.firehose, 'reset_allowed', True) and should_reset):
                entry['reset_ack'] = handle.firehose.reset()
                stage('reset-requested', entry['reset_ack'])
        finally:
            entry['ok'] = failure is None
            entry['finished'] = round(time.time() - started, 1)
            _write_receipt(output, entry)
            if handle is not None:
                handle.close()
    return entry


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--images', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--serial', required=True, help='expected 9008 Sahara serial (8 hex digits)')
    parser.add_argument('--profile', type=Path)
    parser.add_argument('--no-reset', action='store_true', help='leave the loader running (debug only)')
    args = parser.parse_args()
    import images
    import usb_devices
    try:
        profile = usb_devices.load_profile(args.profile)
        materials = images.verify(args.images, profile=profile)
        record = usb_devices.require_edl(args.serial,
                                         usb_devices.discover_with_location(
                                             ids=usb_devices.ordinary_ids(profile)))
        target = usb_devices.target_from_record(record)
        result = run_unlock(materials, args.output, target, profile=profile,
                            reset=not args.no_reset, log=lambda text: print(text, flush=True))
        print(json.dumps({key: value for key, value in result.items()
                          if key not in ('backup', 'materials')}, ensure_ascii=False, indent=2))
        return 0
    except Exception as error:  # noqa: BLE001 - a CLI must not print a traceback
        print(json.dumps({'error': '%s: %s' % (type(error).__name__, error)},
                         ensure_ascii=False))
        return 1


if __name__ == '__main__':
    sys.exit(main())
