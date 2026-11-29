#!/usr/bin/env python3
"""Assemble an unsigned 0.4 public-preview Workbench from a signed local candidate.

The four packages and the Workbench candidate come from a signed local candidate.
This wrapper only replaces the Workbench UI/server/launchers with the public preview
source; it does not create or claim a formal release signature.
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLIC_FILES = (
    'workbench/local-server.mjs',
    'workbench/web/index.html',
    'workbench/web/app.js',
    'workbench/web/style.css',
    'workbench/Start-Camera.command',
    'workbench/Start-Offline.command',
    'workbench/Start-Menu.command',
    'workbench/README.md',
    'workbench/SUPPORT_MATRIX.md',
    'workbench/release-public.pem',
    'workbench/review-public.pem',
)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, data, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    path.chmod(mode)


def extract_zip(zip_path, destination):
    with zipfile.ZipFile(zip_path) as archive:
        for info in archive.infolist():
            name = info.filename
            if name.startswith('__MACOSX/') or name.endswith('/.DS_Store'):
                continue
            pure = Path(name)
            if pure.is_absolute() or '..' in pure.parts or (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise SystemExit('unsafe candidate archive entry: ' + name)
            target = destination / pure
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(info))
            mode = (info.external_attr >> 16) & 0o777
            target.chmod(mode or 0o644)


def find_one(directory, pattern):
    matches = sorted(directory.glob(pattern))
    if len(matches) != 1:
        raise SystemExit(f'expected one {pattern}, found {len(matches)}')
    return matches[0]


def smoke(root):
    work = Path(tempfile.mkdtemp(prefix='a5-public-preview-smoke-'))
    try:
        subprocess.run(['python3', '-B', 'tools/lifecycle.py', '--fixture', str(work/'camera'), 'init'],
                       cwd=root, check=True, stdout=subprocess.DEVNULL)
        node = shutil.which('node')
        if not node:
            raise SystemExit('node is required for the public preview smoke')
        process = subprocess.Popen(
            [node, 'workbench/local-server.mjs', '--fixture', str(work/'camera'),
             '--imports', str(work/'imports'), '--bundles', 'dist/workbench-acceptance',
             '--trust-key', 'workbench/review-public.pem', '--release-key', 'workbench/release-public.pem',
             '--public', '--label', '0.4 技术预览 · smoke'],
            cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            url = process.stdout.readline().strip()
            if not url.startswith('http://127.0.0.1:'):
                raise SystemExit('Workbench smoke did not return a loopback URL')
            page = subprocess.check_output(['curl', '-fsS', url], text=True)
            if '0.4 技术预览 · smoke' not in page:
                raise SystemExit('Workbench smoke page is missing the public preview label')
            if 'TARGET TEST / NOT FOR PUBLICATION' in page:
                raise SystemExit('public preview contains a target-test marker')
            state = subprocess.check_output(['curl', '-fsS', '-H', 'x-a5-session: ' +
                                             page.split('name="a5-session" content="', 1)[1].split('"', 1)[0],
                                             url + 'api/state'], text=True)
            parsed = json.loads(state)
            if parsed.get('mode') != 'fixture':
                raise SystemExit('public preview smoke is not in fixture mode')
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--date', default='2026-11-29')
    parser.add_argument('--smoke', action='store_true')
    args = parser.parse_args()
    candidate = args.candidate.resolve()
    if not candidate.is_dir():
        raise SystemExit('candidate directory does not exist')
    workbench_zip = candidate / 'Action5-Workbench-1.0.0-rc.6-macOS.zip'
    if not workbench_zip.is_file():
        workbench_zip = find_one(candidate, 'Action5-Workbench-*-macOS.zip')
    optional_zip = candidate / 'Optional-capabilities-1.0.0-rc.6.zip'
    if not optional_zip.is_file():
        optional_zip = find_one(candidate, 'Optional-capabilities-*.zip')
    output = args.output.resolve()
    if output.exists():
        raise SystemExit('output directory already exists: ' + str(output))
    with tempfile.TemporaryDirectory(prefix='a5-public-preview-build-') as temporary:
        stage = Path(temporary) / 'Action5-Workbench'
        extract_zip(workbench_zip, stage)
        nested_workbench = stage / 'Action5-Workbench'
        if nested_workbench.is_dir():
            stage = nested_workbench
        for name in PUBLIC_FILES:
            source = ROOT / name
            if not source.is_file():
                raise SystemExit('missing public source file: ' + name)
            target = stage / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            if name.endswith('.command'):
                target.chmod(0o755)
        optional = stage / 'dist/workbench-acceptance/optional'
        extract_zip(optional_zip, optional)
        # Flatten the optional archive root so the Workbench can find package files.
        nested = optional / 'Optional-capabilities'
        if nested.is_dir():
            for child in nested.iterdir():
                shutil.move(str(child), str(optional / child.name))
            nested.rmdir()
        readme = f'''# Action 5 工作台 · 0.4 技术预览（{args.date}）

本目录由本地已签名候选重新组装，仅替换公开预览的 Workbench UI/server/启动器。
四包与 Workbench 候选的签名/摘要保留在 `dist/workbench-acceptance` 中；本外层 ZIP 本身未做正式发布签名。

- 启动：双击 `workbench/Start-Menu.command`
- 离线：`Start-Offline.command`；连接相机：`Start-Camera.command`
- 支持范围：`workbench/SUPPORT_MATRIX.md`
- 诊断：页面“导出诊断”，仅本地下载
- 真实 9008/EDL 写入仍需单独验收；本预览不提供“一键解锁”承诺
'''
        write(stage / 'PUBLIC_PREVIEW.md', readme.encode())
        write(stage / 'PUBLIC_PREVIEW.json', (json.dumps({
            'date': args.date, 'kind': 'public-preview', 'signed': False,
            'packages_signed_by_candidate': True,
            'candidate_workbench_sha256': sha(workbench_zip),
            'candidate_optional_sha256': sha(optional_zip),
            'public_files_sha256': {name: sha(ROOT/name) for name in PUBLIC_FILES},
        }, indent=2, sort_keys=True) + '\n').encode())
        if args.smoke:
            smoke(stage)
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(stage, output)
    archive = output.with_suffix('.zip')
    if archive.exists():
        raise SystemExit('output archive already exists: ' + str(archive))
    with zipfile.ZipFile(archive, 'x', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for path in sorted(output.rglob('*')):
            if path.is_file():
                info = zipfile.ZipInfo(path.relative_to(output.parent).as_posix(), (2026, 11, 29, 0, 0, 0))
                info.create_system = 3
                info.external_attr = ((0o100755 if os.access(path, os.X_OK) else 0o100644) << 16)
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, path.read_bytes())
    print(json.dumps({'output': str(output), 'archive': str(archive), 'archive_sha256': sha(archive)}, indent=2))


if __name__ == '__main__':
    main()
