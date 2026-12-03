"""CLI output isolation for the prep bridge (no host tools or devices)."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]


class BridgeOutputTests(unittest.TestCase):
    def test_dispatch_chatter_including_fd_one_has_only_one_stdout_receipt(self):
        script = '''
import os
import sys
sys.path.insert(0, {prep!r})
import bridge
def noisy(_args):
    print("dependency print")
    os.write(1, b"dependency fd1\\n")
    return {{"ok": True, "action": "fixture"}}
bridge._dispatch = noisy
raise SystemExit(bridge.main(["reset"]))
'''.format(prep=str(ROOT / 'foundation' / 'prep'))
        result = subprocess.run([sys.executable, '-B', '-c', script], capture_output=True,
                                text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = [line for line in result.stdout.splitlines() if line]
        self.assertEqual(len(lines), 1)
        self.assertEqual(json.loads(lines[0]), {'action': 'fixture', 'ok': True})
        self.assertIn('dependency print', result.stderr)
        self.assertIn('dependency fd1', result.stderr)


if __name__ == '__main__':
    unittest.main()
