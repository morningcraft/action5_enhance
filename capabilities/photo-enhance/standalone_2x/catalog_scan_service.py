"""Non-blocking, bounded importer scheduling; never runs on a frame/UI thread."""
import json
import os
from pathlib import Path
import subprocess
import time


class CatalogScanner:
    def __init__(self, base, runtime):
        self.base, self.run = Path(base), Path(runtime)
        self.process = None
        self.started = 0
        self.token = 0
        self.completed = -1
        self.boot_pending = True

    def _atomic(self, name, value):
        part = self.run / (name + '.part')
        part.write_text(value)
        part.replace(self.run / name)

    def _finish(self, failed=None):
        try:
            status = json.loads((self.base / 'lut-import-status.json').read_text())
            if (status.get('request_token') != self.token or
                    status.get('started_ns', 0) < self.started_ns or
                    status.get('state') not in ('ready', 'error')):
                raise ValueError('scan did not publish a fresh matching receipt')
            if failed: raise ValueError(failed)
        except (OSError, ValueError) as error:
            # Keep the previous catalog usable and make failure visible. Never
            # turn a stale success receipt into completion of a newer request.
            try:detail=(self.run/'lut-scanner.stderr').read_text(errors='replace')[-2000:]
            except OSError:detail=''
            status = {'schema': 1, 'state': 'error', 'request_token': self.token,
                      'generation': 0, 'visible_count': 0, 'invalid_count': 1,
                      'errors': [str(error)+(': '+detail if detail else '')], 'completed_ns': time.monotonic_ns()}
        self._atomic('lut-scan-result.json', json.dumps(status))
        self._atomic('lut-scan.complete', '%d %d %d %d\n' %
                     (self.token, status['generation'], status['visible_count'], status['invalid_count']))
        self.completed = self.token
        self.process = None

    def tick(self, capture_busy=False):
        if self.process is not None:
            rc = self.process.poll()
            if rc is not None:
                self._finish(None if rc == 0 else 'importer exited: ' + str(rc))
            elif time.monotonic() - self.started > 90:
                self.process.kill()
                self.process.wait(timeout=3)
                self._finish('importer exceeded 90 seconds; previous catalog retained')
            return
        try:
            text = (self.run / 'lut-scan.request').read_text().strip()
            wanted = int(text)
            if wanted < 0 or wanted > 0xffffffffffffffff: raise ValueError('scan token')
        except (OSError, ValueError): wanted = 0
        if capture_busy or (not self.boot_pending and wanted <= self.completed): return
        self.boot_pending = False
        self.token = wanted
        self.started = time.monotonic()
        self.started_ns = time.monotonic_ns()
        env = {key: value for key, value in os.environ.items() if key != 'LD_PRELOAD'}
        # nice is part of the verified camera rootfs. close_fds also prevents
        # importer children from retaining camera buffers or Binder handles.
        try:
            with (self.run/'lut-scanner.stderr').open('w') as errors:
                self.process = subprocess.Popen(['/bin/nice', '-n', '10', '/usr/bin/python3',
                    str(self.base / 'lut_catalog.py'), '--scan', '--request-token', str(self.token)],
                    env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=errors, close_fds=True)
        except OSError as error:
            self._finish(str(error))

    def close(self):
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try: self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill(); self.process.wait(timeout=3)
        self.process = None
