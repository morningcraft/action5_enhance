"""Host ADB transports long Python source via a real child process stdin pipe."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import prep_support
from prep_support import bridge
import boot


class StdinTransportTests(unittest.TestCase):
    def test_full_payload_bytes_use_stdin_and_fixed_short_argv(self):
        for source in (boot.SNAPSHOT_SCRIPT, boot.REPAIR_SCRIPT):
            with self.subTest(bytes=len(source.encode())), mock.patch.object(
                    bridge.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '{}', '')) as run:
                bridge.adb_shell({'transport': '7'}, boot.PYTHON_STDIN, input_text=source)
                arguments = run.call_args.args[0]
                self.assertEqual(arguments, ['adb', '-t', '7', 'shell', '-T', '-x',
                                             '/usr/bin/python3', '-B', '-'])
                self.assertLess(len(' '.join(arguments)), 128)
                self.assertEqual(run.call_args.kwargs['input'], source)
                self.assertNotIn('-c', arguments)

    def test_real_subprocess_preserves_large_unicode_payload(self):
        with tempfile.TemporaryDirectory(prefix='a5-adb-pipe-') as name:
            executable = Path(name) / 'adb'
            executable.write_text('#!' + sys.executable + '\n'
                'import hashlib,json,sys\n'
                'raw=sys.stdin.buffer.read()\n'
                'print(json.dumps({"args":sys.argv[1:],"bytes":len(raw),'
                '"sha256":hashlib.sha256(raw).hexdigest()}))\n')
            executable.chmod(0o700)
            # Exercise both exact target scripts and a payload larger than the
            # current repair script without opening a device or executing it.
            for source in (boot.SNAPSHOT_SCRIPT, boot.REPAIR_SCRIPT,
                           boot.REPAIR_SCRIPT + '\n# 管道回归\n' * 4096):
                with mock.patch.dict(os.environ, {'PATH': name}):
                    reply = json.loads(bridge.adb_shell({'transport': '7'}, boot.PYTHON_STDIN,
                                                       input_text=source))
                raw = source.encode()
                self.assertEqual(reply['sha256'], hashlib.sha256(raw).hexdigest())
                self.assertEqual(reply['bytes'], len(raw))
                self.assertEqual(reply['args'][-6:], ['shell', '-T', '-x', '/usr/bin/python3', '-B', '-'])

    def test_other_stdin_commands_are_rejected_before_process_start(self):
        with mock.patch.object(bridge.subprocess, 'run') as run:
            with self.assertRaises(bridge.BridgeError):
                bridge.adb_shell({'transport': '7'}, 'arbitrary command', input_text='source')
        run.assert_not_called()

    def test_inspection_and_repair_use_stdin_callbacks(self):
        calls = []
        def shell(_target, command, **kwargs):
            calls.append((command, kwargs))
            if command == 'id':
                return 'uid=0(root)'
            return json.dumps({'uid':0,'boot_id':'fixture',
                               'services':{name:{} for name in boot.SERVICES}})
        boot.inspect({'transport':'7'}, shell)
        self.assertEqual(calls[1][0], boot.PYTHON_STDIN)
        self.assertEqual(calls[1][1]['input_text'], boot.SNAPSHOT_SCRIPT)


if __name__ == '__main__':
    unittest.main()
