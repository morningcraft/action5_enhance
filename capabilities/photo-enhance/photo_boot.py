"""Prepare photo runtime after Foundation has verified every declared file."""
import json
import os
from pathlib import Path
import subprocess
import time


def prepare(base, run, root):
    initial = {'zoom': '1\n', 'eligible': '0\n', 'photo-lut.active': '0 60\n',
               'photo-lut.supported': '0\n', 'photo-lut.format': '0\n',
               'photo-crop.supported': '0\n'}
    for name, value in initial.items():
        (run / name).write_text(value)
    setting = base / 'photo-lut.setting'
    if not setting.exists():
        setting.write_text('0 60\n')
    if root == Path('/'):
        media = Path('/mnt/media_rw/emulated')
        if os.path.ismount(media):
            imports = media / 'A5Enhance/LUT'
            imports.mkdir(parents=True, exist_ok=True)
        started = time.monotonic()
        raw, jpeg = run / 'warmup.nv12', run / 'warmup.jpg'
        try:
            raw.write_bytes(bytes([16]) * (3648 * 2736) + bytes([128]) * (3648 * 2736 // 2))
            result = subprocess.run(['/usr/bin/python3', '-B', str(base / 'encode_frame.py'),
                                     str(raw), str(jpeg), '--roi-input'],
                                    env={'PATH': '/usr/bin:/bin', 'HOME': '/tmp',
                                         'LD_LIBRARY_PATH': '/usr/lib:/lib',
                                         'GST_REGISTRY': str(run / 'encoder.registry.bin')},
                                    stdin=subprocess.DEVNULL, capture_output=True, timeout=8)
            if result.returncode:
                raise RuntimeError('photo encoder warmup failed: '+result.stderr.decode(errors='replace')[-200:])
            (run / 'boot-state.json').write_text(json.dumps({'enabled': True, 'encoder_warmup_rc': 0,
                'encoder_warmup_ms': round((time.monotonic() - started) * 1000, 1)}))
        finally:
            for path in (raw, jpeg, Path(str(jpeg)+'.thumb.jpg'), Path(str(jpeg)+'.screen.jpg')):
                path.unlink(missing_ok=True)
    for name in ('metadata-enabled', 'preview-enabled', 'enabled'):
        (run / name).touch(mode=0o600)
