import sys
from pathlib import Path
import tempfile
import tarfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
for folder in ('workbench','foundation/host','tools'):sys.path.insert(0,str(ROOT/folder))
from storage_gate import MIN_FREE_BYTES, MIN_FREE_INODES, estimate_transaction, evaluate_storage
from device_host import DeviceHost


class StorageGateTests(unittest.TestCase):
    def test_exact_empty_stage_boundary(self):
        self.assertFalse(evaluate_storage({'data_free_bytes':15*1024*1024,'data_free_inodes':MIN_FREE_INODES},0,False)['ok'])
        self.assertTrue(evaluate_storage({'data_free_bytes':MIN_FREE_BYTES,'data_free_inodes':MIN_FREE_INODES},0,False)['ok'])

    def test_inode_pending_and_unavailable_are_fail_closed(self):
        storage={'data_free_bytes':MIN_FREE_BYTES+1,'data_free_inodes':MIN_FREE_INODES}
        self.assertEqual(evaluate_storage(storage,0,True)['reason'],'pending')
        self.assertEqual(evaluate_storage({**storage,'data_free_inodes':MIN_FREE_INODES-1},0,False)['reason'],'insufficient-inodes')
        self.assertEqual(evaluate_storage({},0,False)['reason'],'unavailable')

    def test_recovery_is_explicit_but_still_capacity_checked(self):
        storage={'data_free_bytes':MIN_FREE_BYTES,'data_free_inodes':MIN_FREE_INODES}
        self.assertTrue(evaluate_storage(storage,0,True,recovery=True)['ok'])
        self.assertFalse(evaluate_storage({**storage,'data_free_bytes':MIN_FREE_BYTES-1},0,True,recovery=True)['ok'])

    def test_recovery_uses_existing_journal_and_only_temporary_restore_space(self):
        with tempfile.TemporaryDirectory() as work:
            file=Path(work)/'support.py';file.write_bytes(b'x'*100)
            normal=estimate_transaction({'support.py':file},installed_bytes=30*1024*1024)
            recovery=estimate_transaction({'support.py':file},installed_bytes=30*1024*1024,recovery=True,recovery_temp_bytes=512*1024)
            self.assertEqual(recovery['durable_journal_bytes'],0)
            self.assertLess(recovery['estimated_staging_bytes'],normal['estimated_staging_bytes'])
            self.assertEqual(recovery['temporary_write_bytes'],512*1024)

    def test_estimate_inspects_members_without_extracting(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work); source=root/'x';source.write_bytes(b'x'*12);archive=root/'package.tar.gz'
            with tarfile.open(archive,'w:gz') as output: output.add(source,arcname='data/local/a5-2x/x')
            plan=estimate_transaction({'support.py':source,'request.json':__import__('file_transaction').File(b'{}')},[archive])
            self.assertEqual(plan['staged_support_bytes'],12)
            self.assertEqual(plan['unpacked_archive_bytes'],12)
            self.assertGreater(plan['estimated_staging_bytes'],plan['staged_support_bytes'])
            self.assertGreater(plan['estimated_staging_files'],2)


class DeviceHostStorageTests(unittest.TestCase):
    def test_state_parses_readonly_statvfs_fields(self):
        host=DeviceHost('A1B2C3D4')
        payload='{"installed":{},"engineeringEnabled":false,"pending":false,"data_total_bytes":100,"data_free_bytes":99,"data_free_inodes":98,"kernel":"5.15.123-ab602","architecture":"aarch64"}'
        with patch.object(host,'transport',return_value='7'),patch('device_host.shell',return_value=payload):
            state=host.state()
        self.assertEqual((state['data_total_bytes'],state['data_free_bytes'],state['data_free_inodes']),(100,99,98))

    def test_low_space_precedes_transport_and_remote_stage_creation(self):
        host=DeviceHost('A1B2C3D4')
        state={'installed':{},'pending':False,'data_total_bytes':MIN_FREE_BYTES,'data_free_bytes':0,'data_free_inodes':0}
        with patch.object(host,'state',return_value=state),patch.object(host,'transport') as transport,patch('device_host.shell') as remote:
            with self.assertRaisesRegex(RuntimeError,'free=0'):
                host.operation('recover',{})
        transport.assert_not_called();remote.assert_not_called()



class StageInventoryTests(unittest.TestCase):
    def test_package_archives_are_really_in_the_staged_file_inventory(self):
        with tempfile.TemporaryDirectory() as work:
            archive=Path(work)/'candidate.tar.gz';archive.write_bytes(b'archive')
            host=DeviceHost('A1B2C3D4')
            with patch.object(host,'_source',side_effect=lambda file,name:file):
                staged=host.staged_files('install',{},[archive])
            self.assertEqual(staged['package-0.tar.gz'],archive)
