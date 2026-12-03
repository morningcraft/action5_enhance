"""ABL recovery must work independently of which slot is active."""
import json
from pathlib import Path
import tempfile
import unittest

import prep_support as support
from prep_support import ABL_A_FIRST, ABL_B_FIRST, PROFILE, SECTOR, edl


class InterruptedProgram(support.VirtualDevice):
    def __init__(self, fail_slot, active_slot, fail_rollback=None, fail_readback=False):
        super().__init__()
        self.active_slot = active_slot
        self.fail_slot = fail_slot
        self.fail_rollback = fail_rollback
        self.fail_readback = fail_readback
        self.fault_injected = False
        self.bad_read = False

    def cmd_program(self, lun, first, count, filename):
        name = Path(filename).name
        slot = {ABL_A_FIRST: 'a', ABL_B_FIRST: 'b'}.get(first)
        if name == 'abl-factory.img' and slot == self.fail_slot and not self.fault_injected:
            self.fault_injected = True
            self.partitions[(lun, first)] = b'broken' + bytes(SECTOR * count - 6)
            if self.fail_readback:
                self.bad_read = True
                return
            raise RuntimeError('injected partial write')
        if name == 'abl_' + str(self.fail_rollback) + '.bin' and self.fault_injected:
            raise RuntimeError('injected rollback failure')
        return super().cmd_program(lun, first, count, filename)

    def cmd_read(self, lun, first, count, filename, display=False):
        result = super().cmd_read(lun, first, count, filename, display)
        if self.bad_read and first in (ABL_A_FIRST, ABL_B_FIRST):
            self.bad_read = False
            Path(filename).write_bytes(b'X' * (SECTOR * count))
        return result


class SlotRecoveryTests(unittest.TestCase):
    def run_failure(self, device):
        with tempfile.TemporaryDirectory(prefix='a5-slot-recovery-') as name:
            folder = Path(name)
            fixture = support.materials_fixture(folder / 'materials')
            output = folder / 'session'
            original = dict(device.partitions)
            with self.assertRaises((RuntimeError, edl.EdlError)):
                edl.run_unlock(fixture.materials, output, support.make_target(), profile=PROFILE,
                               start=lambda _loader, target: support.session_for(device, target))
            receipt = json.loads((output / 'receipt.json').read_text())
            return receipt, original

    def test_partial_write_in_either_slot_restores_both_possible_active_slots(self):
        for active in ('a', 'b'):
            for failed in ('a', 'b'):
                with self.subTest(active=active, failed=failed):
                    device = InterruptedProgram(failed, active)
                    receipt, original = self.run_failure(device)
                    for first in (ABL_A_FIRST, ABL_B_FIRST):
                        self.assertEqual(device.partitions[(4, first)], original[(4, first)])
                    self.assertFalse(receipt['ok'])
                    self.assertEqual(receipt['active_slot'], 'unknown')
                    self.assertTrue(receipt['writes']['abl_' + failed + '_rollback']['verified'])
                    self.assertFalse(receipt.get('rollback_errors'))

    def test_readback_failure_is_rolled_back_even_without_successful_write_record(self):
        device = InterruptedProgram('b', 'a', fail_readback=True)
        receipt, original = self.run_failure(device)
        self.assertNotIn('abl_b', receipt['writes'])
        self.assertIn('abl_b_rollback', receipt['writes'])
        for first in (ABL_A_FIRST, ABL_B_FIRST):
            self.assertEqual(device.partitions[(4, first)], original[(4, first)])

    def test_rollback_failure_still_restores_other_slot_and_keeps_loader(self):
        device = InterruptedProgram('b', 'a', fail_rollback='b')
        receipt, original = self.run_failure(device)
        self.assertIn('abl_b', receipt['rollback_errors'])
        self.assertTrue(receipt['writes']['abl_a_rollback']['verified'])
        self.assertEqual(device.partitions[(4, ABL_A_FIRST)], original[(4, ABL_A_FIRST)])
        self.assertEqual(device.resets, 0)
        self.assertTrue(receipt['reset_skipped'])


if __name__ == '__main__':
    unittest.main()
