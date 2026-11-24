"""Interactive, test-only Phase B controller. No unattended activation path."""
import argparse
import base64
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import select
import signal
import stat
import subprocess
import sys
import tempfile
import time
from types import MappingProxyType
import zipfile

ROOT = Path(__file__).resolve().parents[1]
for folder in ('tools', 'workbench', 'foundation/host', 'foundation/runtime'):
    sys.path.insert(0, str(ROOT / folder))
from candidate_policy import validate_phase_b_policy, validate_release_policy, CONTROLLER_TARGET_VERSIONS
from device_host import DeviceHost
from adb_transport import adb, shell, ENV
from storage_gate import evaluate_storage, DURABLE_WRITE_MARGIN_BYTES
from phase_b_target import PROBE_SOURCE

VERSION = '1.1.0-target.6'
CONFIRMATION = 'TEST-PHASE-B-0.5.3-OFF'
BACKUP_CONFIRMATION = 'BACKUP-AND-ROLLBACK-READY'
MARKER = 'sdk-example-preview-marker-0.1.0.tar.gz'
LIMIT = 65536
MIB = 1024 * 1024
# 0.5.2: two 16MiB executor maps plus four clients with two maps each.
RUN_RUNTIME_BYTES = 10 * 16 * MIB
# Separate from the lease: 2*(accept 1 + 4 handlers*6), loader18,
# executor2, writer4, bounded probe and scheduling margin => <=90s.
CLEANUP_GRACE_SECONDS = 90
MAX_PROBE_RTT_SECONDS = 5
MAX_TIME_SAMPLE_AGE_SECONDS = 2
CLOCK_PROGRESS_TOLERANCE_SECONDS = 2


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def decode(raw):
    def pairs(rows):
        result = {}
        for key, value in rows:
            if key in result:
                raise ValueError('duplicate JSON field')
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=pairs)


def encode(doc):
    return (json.dumps(doc, sort_keys=True, separators=(',', ':')) + '\n').encode()


def local_file(path, maximum):
    path = Path(path).absolute()
    if path.resolve(strict=True) != path:
        raise ValueError('indirect candidate or trust path')
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > maximum:
        raise ValueError('candidate file type/size differs')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        actual = os.fstat(fd)
        if info.st_nlink != 1 or (actual.st_dev, actual.st_ino) != (info.st_dev, info.st_ino):
            raise ValueError('candidate file changed during read')
        with os.fdopen(fd, 'rb', closefd=False) as source:
            raw = source.read(maximum + 1)
    finally:
        os.close(fd)
    if len(raw) > maximum:
        raise ValueError('candidate input grew beyond its limit')
    return raw


def verify_many(key, pairs):
    # Node is a required Workbench runtime; only a public key is ever read.
    code = '''const c=require('crypto');let s='';process.stdin.on('data',v=>s+=v);process.stdin.on('end',()=>{try{const d=JSON.parse(s),k=c.createPublicKey(d.key);if(k.asymmetricKeyType!=='ed25519')throw Error();for(const p of d.pairs)if(!c.verify(null,Buffer.from(p[0],'base64'),k,Buffer.from(p[1],'base64')))throw Error();process.stdout.write(c.createHash('sha256').update(k.export({type:'spki',format:'der'})).digest('hex'));}catch{process.exit(2);}});'''
    payload = {'key': key.decode('ascii'), 'pairs': [[base64.b64encode(a).decode(), base64.b64encode(b).decode()] for a, b in pairs]}
    result = subprocess.run(['node', '-e', code], input=encode(payload), capture_output=True, timeout=15)
    if result.returncode:
        raise ValueError('independent signature verification failed')
    return result.stdout.decode('ascii')


@dataclass(frozen=True)
class Candidate:
    version: str
    policy: dict
    policy_sha256: str
    files: object
    runtime_bytes: int = RUN_RUNTIME_BYTES


def verify_candidate(candidate, trusted_key):
    """Validate signed bytes in memory, never execute code from a candidate."""
    base = Path(candidate).absolute()
    if base.resolve(strict=True) != base or not base.is_dir():
        raise ValueError('candidate directory must be direct')
    trust = Path(trusted_key).absolute()
    if trust.resolve(strict=True).is_relative_to(base):
        raise ValueError('trusted key must be independent of the candidate')
    if 'private' in trust.name.lower():
        raise ValueError('a public trust key is required; private signing files are forbidden')
    key = local_file(trust, 4096)
    if not re.fullmatch(br'-----BEGIN PUBLIC KEY-----\s+[A-Za-z0-9+/=\r\n]+-----END PUBLIC KEY-----\s*', key):
        raise ValueError('trust input must be an Ed25519 PUBLIC KEY PEM')
    root_raw = local_file(base / 'release.json', LIMIT)
    root_sig = local_file(base / 'release.json.sig', 64)
    key_sha = verify_many(key, [(root_raw, root_sig)])
    release = decode(root_raw)
    target = validate_release_policy(release)
    version=target['version']
    if version not in CONTROLLER_TARGET_VERSIONS or release.get('workbench') != version or release.get('signing') != 'project-release-ed25519':
        raise ValueError('controller requires a supported exact target.5/target.6 signed candidate')
    if release.get('public_key_spki_sha256') != key_sha:
        raise ValueError('independent signing identity differs')
    policy = validate_phase_b_policy(release.get('phase_b_policy'))
    if policy['version'] != version or policy['cohort'] != target['cohort']:
        raise ValueError('Phase B version/cohort differs')
    declared = release.get('artifacts')
    if not isinstance(declared, dict) or not declared or len(declared) > 64:
        raise ValueError('invalid release inventory')
    artifacts = {}
    for name, row in declared.items():
        if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', name):
            raise ValueError('invalid artifact path')
        raw = local_file(base / name, 64 * MIB)
        if row != {'bytes': len(raw), 'sha256': digest(raw)}:
            raise ValueError('candidate artifact checksum differs')
        artifacts[name] = raw
    pem = artifacts.get('release-public.pem')
    if pem is None or verify_many(pem, []) != key_sha:
        raise ValueError('candidate key is not the independently trusted identity')
    archive_name = f'Action5-Workbench-{version}-macOS.zip'
    if archive_name not in artifacts:
        raise ValueError('signed Workbench archive is missing')
    import io
    with zipfile.ZipFile(io.BytesIO(artifacts[archive_name])) as archive:
        rows = archive.infolist()
        names = [row.filename for row in rows]
        if len(rows) > 2048 or len(names) != len(set(names)) or sum(row.file_size for row in rows) > 64 * MIB:
            raise ValueError('Workbench ZIP limits differ')
        for row in rows:
            name = Path(row.filename)
            if name.is_absolute() or '..' in name.parts or '\\' in row.filename or stat.S_ISLNK(row.external_attr >> 16):
                raise ValueError('indirect Workbench archive member')
        def member(name, maximum):
            row = archive.getinfo('Action5-Workbench/' + name)
            if row.file_size > maximum:
                raise ValueError('Workbench evidence exceeds its limit')
            return archive.read(row)
        files = {'target.py': member('workbench/phase_b_target.py', LIMIT),
                 'phase-b-preview.json': member('workbench/phase-b-preview.json', LIMIT),
                 'phase-b-preview.json.sig': member('workbench/phase-b-preview.json.sig', 64),
                 'build.json': member('dist/workbench-acceptance/build.json', LIMIT),
                 'build.json.sig': member('dist/workbench-acceptance/build.json.sig', 64)}
    if files['target.py'] != local_file(Path(__file__).with_name('phase_b_target.py'), LIMIT):
        raise ValueError('signed target helper differs from this controller version')
    verify_many(key, [(files['phase-b-preview.json'], files['phase-b-preview.json.sig']),
                      (files['build.json'], files['build.json.sig']),
                      (artifacts[MARKER], artifacts[MARKER + '.sig'])])
    build = decode(files['build.json'])
    if (decode(files['phase-b-preview.json']) != policy or build.get('phase_b_policy') != policy or
        build.get('target_test_policy') != target or build.get('profile') != target['profile'] or build.get('protocol') != 2):
        raise ValueError('root/Workbench/default signed policies differ')
    from capability_manifest import archive_bytes
    manifest, payload = archive_bytes(artifacts[MARKER], False)
    if (manifest['id'] != 'sdk-example-preview-marker' or manifest['version'] != '0.1.0' or
        manifest['sdk']['slots'] != ['preview-frame'] or digest(artifacts[MARKER]) != policy['package']['archive_sha256'] or
        release.get('native_package', {}).get('sha256') != policy['package']['archive_sha256']):
        raise ValueError('signed marker does not match the sole approved preview slot')
    files.update({'release.json': root_raw, 'release.json.sig': root_sig,
                  MARKER: artifacts[MARKER], MARKER + '.sig': artifacts[MARKER + '.sig']})
    return Candidate(version, policy, digest(files['phase-b-preview.json']), MappingProxyType(files), RUN_RUNTIME_BYTES + sum(map(len,payload.values())))


@dataclass(frozen=True)
class DeviceTimeSample:
    info: dict
    before: float
    after: float

    def issue_time(self, now_monotonic):
        age=now_monotonic-self.after
        if not math.isfinite(age) or not 0<=age<=MAX_TIME_SAMPLE_AGE_SECONDS:
            raise ValueError('device time sample is stale; new confirmation required')
        # Anchor at receipt time conservatively: never advance by the uncertain
        # return transit interval, which could create a future issued_at.
        return int(self.info['device_unix_time']+age)

    def lease_deadline(self, expires_at):
        return self.after+max(0,expires_at-self.info['device_unix_time'])


def sample_device(link, monotonic=time.monotonic):
    before=monotonic();info=link.probe();after=monotonic()
    for value in (before,after):
        if type(value) not in (int,float) or not math.isfinite(value) or value<0:
            raise ValueError('host monotonic sample unavailable')
    if not 0<=after-before<=MAX_PROBE_RTT_SECONDS:
        raise ValueError('device probe time sample is too slow or reversed')
    if not isinstance(info,dict):raise ValueError('device probe must be an object')
    for name in ('device_unix_time','device_monotonic'):
        value=info.get(name)
        if type(value) not in (int,float) or not math.isfinite(value) or value<0:
            raise ValueError('device clock sample unavailable: '+name)
    return DeviceTimeSample(info,before,after)


def check_time_progress(previous,current):
    if previous.info['boot']!=current.info['boot']:
        raise ValueError('device boot changed during clock sampling')
    device_elapsed=current.info['device_monotonic']-previous.info['device_monotonic']
    wall_elapsed=current.info['device_unix_time']-previous.info['device_unix_time']
    tolerance=CLOCK_PROGRESS_TOLERANCE_SECONDS
    lower=current.before-previous.after-tolerance
    upper=current.after-previous.before+tolerance
    if (device_elapsed<0 or not lower<=device_elapsed<=upper or
        abs(wall_elapsed-device_elapsed)>tolerance):
        raise ValueError('device clock changed or stopped; confirmation refused')


def check_device(info, camera):
    expected = {name: '0.5.2' for name in ('foundation', 'a5CLI', 'photo-enhance', 'devtools-ui')}
    expected['foundation']='0.5.3'
    if (info.get('camera_id') != camera or info.get('profile') != 'ac204-b4deabe-5.15.123-ab602' or
        info.get('architecture') != 'aarch64' or info.get('installed') != expected or info.get('ready') is not True or
        not isinstance(info.get('boot'), str) or not re.fullmatch(r'[A-Za-z0-9-]{1,64}', info['boot'])):
        raise ValueError('camera/boot/profile/healthy candidate cohort differs')
    if (info.get('pending') is not False or info.get('native_registered') != 0 or
        info.get('native_service_present') is not False or info.get('preview_present') is not False or
        not re.fullmatch('[a-f0-9]{64}', info.get('production_policy_sha256') or '')):
        raise ValueError('production policy, pending or native/preview residual blocks Phase B')


def capacity(info, stage_bytes, stage_files, runtime_bytes=RUN_RUNTIME_BYTES):
    for prefix, extra, count in (('data', DURABLE_WRITE_MARGIN_BYTES, 64),
                                  ('run', stage_bytes + runtime_bytes + DURABLE_WRITE_MARGIN_BYTES, stage_files + 64)):
        result = evaluate_storage({'data_free_bytes': info.get(prefix + '_free_bytes'),
                                   'data_free_inodes': info.get(prefix + '_free_inodes')}, extra, False, count)
        if not result['ok']:
            raise ValueError(f'{prefix} capacity refused: free={result["free_bytes"]}, required={result["required_bytes"]}, reason={result["reason"]}; no automatic cleanup')


def prepare(candidate, info, duration, nonce, issued):
    if type(duration) is not int or not 10 <= duration <= 300 or not re.fullmatch('[a-f0-9]{32}', nonce):
        raise ValueError('invalid session duration/nonce')
    operator = {'schema': 1, 'phase': 'B-adapter-acceptance', 'profile': candidate.policy['profile'],
                'camera_id': info['camera_id'], 'policy_sha256': candidate.policy_sha256, 'boot': info['boot'],
                'nonce': nonce, 'issued_at': issued, 'expires_at': issued + duration, 'operator_confirmed': True}
    files = dict(candidate.files)
    files['operator.json'] = encode(operator)
    files['request.json'] = encode({'schema': 1, 'duration': duration, 'operator': operator,
                                  'files': {name: {'sha256': digest(raw), 'bytes': len(raw)} for name, raw in files.items()}})
    return operator, files


class ADBLink:
    def __init__(self, camera):
        self.device = DeviceHost(camera)
        self.bound = None

    def probe(self):
        transport = self.device.transport()
        if self.bound is not None and transport != self.bound:
            raise RuntimeError('ADB transport changed; no retry or second activation')
        self.bound = transport
        code = PROBE_SOURCE + '\nprint(json.dumps(inspect_device("/"),sort_keys=True))\n'
        return decode(shell(transport, '/usr/bin/python3', '-I', '-B', '-c', code, timeout=25))

    def stage(self, nonce, files):
        # Generated nonce and fixed filenames only; never a caller-provided shell.
        destination = '/run/a5-2x/phase-b-controller-' + nonce
        code = '''import os,stat,sys
from pathlib import Path
p=Path('/run/a5-2x');n=sys.argv[1]
if len(n)!=32 or any(c not in '0123456789abcdef' for c in n) or os.geteuid()!=0:raise ValueError('invalid staging identity')
for d in (p,*p.parents):
 s=d.lstat()
 if d.resolve()!=d or not stat.S_ISDIR(s.st_mode) or s.st_uid!=0 or s.st_mode&0o022:raise ValueError('unsafe staging parent')
os.mkdir(str(p/('phase-b-controller-'+n)),0o700)
'''
        shell(self.bound, '/usr/bin/python3', '-I', '-B', '-c', code, nonce)
        with tempfile.TemporaryDirectory(prefix='a5-preview-stage-') as work:
            for name, raw in files.items():
                path = Path(work) / name
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, 'wb') as out:
                    out.write(raw)
                adb(self.bound, 'push', str(path), destination + '/' + name, timeout=25)
                shell(self.bound, '/bin/chmod', '0600', destination + '/' + name)
        return destination

    def complete(self, stage, files):
        if (not re.fullmatch('/run/a5-2x/phase-b-controller-[a-f0-9]{32}', stage) or
            set(files) != {'operator.json', 'request.json'} or any(len(raw)>LIMIT for raw in files.values())):
            raise ValueError('invalid final confirmation files')
        # One small fixed write after the large transfer; the lease starts here.
        code = """import os,sys,base64,stat,json
from pathlib import Path
p=Path(sys.argv[1]);d=json.loads(base64.b64decode(sys.argv[2]));s=p.lstat()
if p.resolve()!=p or p.parent!=Path('/run/a5-2x') or s.st_uid!=0 or stat.S_IMODE(s.st_mode)!=0o700 or set(d)!={'operator.json','request.json'}:raise ValueError('unsafe final confirmation stage')
for n,b in d.items():
 raw=base64.b64decode(b,validate=True)
 if len(raw)>65536:raise ValueError('confirmation exceeds limit')
 fd=os.open(p/n,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
 with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
"""
        body=base64.b64encode(encode({name:base64.b64encode(raw).decode() for name,raw in files.items()})).decode()
        shell(self.bound,'/usr/bin/python3','-I','-B','-c',code,stage,body)

    def stage_absent(self, stage):
        if not re.fullmatch('/run/a5-2x/phase-b-controller-[a-f0-9]{32}', stage):
            raise ValueError('invalid stage receipt path')
        return shell(self.bound,'/usr/bin/python3','-I','-B','-c',
                     'import os,sys;print("absent" if not os.path.lexists(sys.argv[1]) else "retained")',stage)=='absent'

    def start(self, stage):
        if not re.fullmatch('/run/a5-2x/phase-b-controller-[a-f0-9]{32}', stage):
            raise ValueError('invalid fixed helper path')
        return subprocess.Popen(['adb', '-t', self.bound, 'shell', '/usr/bin/python3', '-I', '-B', stage + '/target.py'],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=ENV)


def monitor(process, operator, policy, *, deadline_monotonic, show=print, monotonic=time.monotonic, commands=None):
    """Bounded JSON-line protocol; EOF/unknown output never becomes success."""
    if type(deadline_monotonic) not in (int,float) or not math.isfinite(deadline_monotonic):
        raise ValueError('bounded host monotonic deadline required')
    deadline = deadline_monotonic + CLEANUP_GRACE_SECONDS
    start_deadline = min(monotonic() + 10, deadline_monotonic)
    started = False
    buffered = bytearray()
    errors = bytearray()
    events = []
    stopped = False
    stderr_open = True
    accepted_end = False
    controls = commands if commands is not None else (sys.stdin if sys.stdin.isatty() else None)
    try:
        while monotonic() <= deadline:
            if not started and monotonic() > start_deadline:
                raise TimeoutError('helper did not acknowledge START in time')
            watches = [process.stdout] + ([process.stderr] if stderr_open else [])
            if controls is not None:
                watches.append(controls)
            ready, _, _ = select.select(watches, [], [], min(1, max(.01, deadline - monotonic())))
            for stream in ready:
                if stream is controls:
                    line = controls.readline(65)
                    if line not in ('status\n', 'stop\n'):
                        raise ValueError('host input closed or command is not status/stop')
                    process.stdin.write(line.encode()); process.stdin.flush()
                    if line == 'stop\n':
                        stopped = True
                        process.stdin.close()
                        controls = None
                    continue
                chunk = os.read(stream.fileno(), 4096)
                if stream is process.stderr:
                    if not chunk:
                        stderr_open = False
                    errors.extend(chunk)
                    if len(errors) > LIMIT:
                        raise ValueError('helper error output exceeds bound')
                    continue
                if not chunk:
                    raise RuntimeError('helper disconnected before END; state unknown')
                buffered.extend(chunk)
                if len(buffered) > LIMIT:
                    raise ValueError('helper event exceeds bound')
                while b'\n' in buffered:
                    raw, _, rest = buffered.partition(b'\n'); buffered[:] = rest
                    event = decode(raw)
                    if not isinstance(event, dict):
                        raise ValueError('helper event must be an object')
                    kind = event.get('event')
                    if (kind=='END' and event.get('status')=='failed' and
                        set(event)=={'event','session','reason','status','clean'} and
                        event.get('session') in (None,operator['nonce']) and
                        isinstance(event.get('reason'),str) and len(event['reason'])<=128 and type(event.get('clean')) is bool):
                        raise RuntimeError('target helper failed: '+re.sub(r'[\x00-\x1f]',' ',event['reason']))
                    if event.get('session') != operator['nonce']:
                        raise ValueError('helper session differs')
                    if kind == 'START':
                        expected = {'event': 'START', 'session': operator['nonce'], 'expires_at': operator['expires_at'],
                                    'policy_sha256': operator['policy_sha256'], 'boot': operator['boot'],
                                    'marker_sha256': policy['package']['archive_sha256'], 'status': 'running'}
                        if started or event != expected:
                            raise ValueError('helper START authority differs')
                        started = True
                    elif kind == 'STATUS':
                        if not started or event != {'event': 'STATUS', 'session': operator['nonce'], 'expires_at': operator['expires_at'], 'status': 'running'}:
                            raise ValueError('invalid helper STATUS')
                    elif kind == 'END':
                        if (set(event) != {'event', 'session', 'reason', 'status', 'clean'} or not isinstance(event['reason'], str) or
                            len(event['reason']) > 128 or event['status'] != 'closed' or event['clean'] is not True or not started):
                            raise RuntimeError('helper failed or cleanup unconfirmed')
                        if event['reason'] not in ('stop', 'expired', 'eof'):
                            raise RuntimeError('helper ended for an unexpected reason')
                        if event['reason'] == 'eof' and not stopped:
                            raise RuntimeError('unexpected host disconnect')
                        accepted_end = True
                        events.append(event)
                        return events
                    else:
                        raise ValueError('unknown helper event')
                    events.append(event)
                    if len(events) > 512:
                        raise ValueError('too many helper events')
                    if kind == 'START':
                        show('preview-only会话已启动；可输入 status 或 stop。最多300秒，未验证实际屏幕角标。')
            if process.poll() is not None:
                raise RuntimeError('helper exited without an accepted END')
        raise TimeoutError('helper session exceeded its deadline')
    finally:
        if process.stdin and not process.stdin.closed:
            try:
                process.stdin.write(b'stop\n'); process.stdin.flush(); process.stdin.close()
            except (BrokenPipeError, OSError):
                try: process.stdin.close()
                except OSError: pass
        stop_deadline=min(deadline,monotonic()+CLEANUP_GRACE_SECONDS)
        try:
            process.wait(timeout=max(0,stop_deadline-monotonic()))
        except subprocess.TimeoutExpired:
            process.terminate()
            try: process.wait(timeout=min(3,max(0,stop_deadline-monotonic())))
            except subprocess.TimeoutExpired:
                process.kill(); process.wait(timeout=3)
        process.stdout.close(); process.stderr.close()
        if accepted_end and process.returncode != 0:
            raise RuntimeError('helper exit status differs from END')


def run_controller(candidate, trusted_key, *, prompt=input, show=print, link_factory=ADBLink, clock=time.time, monotonic=time.monotonic, nonce_factory=lambda: secrets.token_hex(16), monitor_fn=monitor):
    verified = verify_candidate(candidate, trusted_key)
    show('TARGET TEST / NOT FOR PUBLICATION\n仅实验机preview-frame测试，生产adapters保持OFF；不做EDL或regular native安装。')
    camera = prompt('只读预检：输入实验机八位大写标识：')
    if not re.fullmatch('[A-F0-9]{8}', camera):
        raise ValueError('invalid experimental camera identifier')
    link = link_factory(camera)
    before_sample=sample_device(link,monotonic);before=before_sample.info;check_device(before,camera)
    # A conservative provisional plan before asking for any write permission.
    capacity(before, sum(map(len, verified.files.values())) + 2 * LIMIT, len(verified.files) + 2, verified.runtime_bytes)
    show(f'已只读核对Foundation0.5.3/三包0.5.2、boot和默认OFF；/data余量{before["data_free_bytes"]}，/run余量{before["run_free_bytes"]}字节。')
    if prompt('输入 ' + CONFIRMATION + ' 确认仅preview、10–300秒：') != CONFIRMATION:
        raise ValueError('operator confirmation rejected')
    confirmed_at = monotonic()
    if prompt('再次输入同一实验机八位标识：') != camera:
        raise ValueError('operator camera confirmation differs')
    if prompt('确认备份和回滚锚点，输入 ' + BACKUP_CONFIRMATION + '：') != BACKUP_CONFIRMATION:
        raise ValueError('backup/rollback confirmation rejected')
    raw_duration = prompt('会话秒数10–300（回车20）：')
    if raw_duration and not re.fullmatch('[0-9]{2,3}', raw_duration):
        raise ValueError('invalid duration input')
    duration = int(raw_duration or '20')
    if not 0 <= monotonic() - confirmed_at <= 120:
        raise ValueError('operator confirmation expired')
    session_nonce = nonce_factory()
    after_sample=sample_device(link,monotonic);after=after_sample.info;check_device(after,camera)
    check_time_progress(before_sample,after_sample)
    operator,files=prepare(verified,after,duration,session_nonce,after_sample.issue_time(monotonic()))
    for name in ('boot', 'production_policy_sha256', 'native_ledger_sha256'):
        if before[name] != after[name]:
            raise ValueError('preflight changed; new confirmation required')
    capacity(after, sum(map(len, files.values())), len(files), verified.runtime_bytes)
    receipt = {'schema': 1, 'version': verified.version, 'camera_id': camera, 'boot': operator['boot'],
               'policy_sha256': verified.policy_sha256, 'duration': duration, 'status': 'failed', 'reason': 'not-started', 'clean': False}
    try:
        receipt['stage'] = '/run/a5-2x/phase-b-controller-' + operator['nonce']
        stage = link.stage(session_nonce, {name:raw for name,raw in files.items() if name not in ('operator.json','request.json')})
        live_sample=sample_device(link,monotonic);live=live_sample.info;check_device(live,camera)
        check_time_progress(after_sample,live_sample)
        if any(live[name] != before[name] for name in ('boot', 'production_policy_sha256', 'native_ledger_sha256')):
            raise ValueError('target changed after staging; activation refused')
        if not 0 <= monotonic() - confirmed_at <= 120:
            raise ValueError('operator confirmation expired during staging')
        operator,files=prepare(verified,live,duration,session_nonce,live_sample.issue_time(monotonic()))
        receipt["clock_offset_seconds"]=live["device_unix_time"]-clock()
        receipt["device_issued_at"]=operator["issued_at"]
        receipt["device_expires_at"]=operator["expires_at"]
        link.complete(stage, {name:files[name] for name in ('operator.json','request.json')})
        receipt['events'] = monitor_fn(link.start(stage), operator, verified.policy, show=show, deadline_monotonic=live_sample.lease_deadline(operator['expires_at']), monotonic=monotonic)
        receipt.update(status='closed', reason='completed')
    except (Exception, KeyboardInterrupt) as error:
        # Bounded reason only; no full environment or input/authentication data.
        receipt['reason'] = type(error).__name__ + ': ' + re.sub(r'[\x00-\x1f]', ' ', str(error))[:240]
    finally:
        try:
            final = link.probe(); check_device(final, camera)
            if any(final[name] != before[name] for name in ('boot', 'production_policy_sha256', 'native_ledger_sha256')):
                raise ValueError('post-session policy/ledger/boot differs')
            if receipt.get('stage') and not link.stage_absent(receipt['stage']):
                raise ValueError('controller staging retained; cleanup unconfirmed')
            receipt['clean'] = True
        except Exception:
            receipt.update(status='failed', reason='postcheck-unconfirmed', clean=False)
    return receipt


def interactive_prompt(text):
    print(text, end='', flush=True)
    if not select.select([sys.stdin], [], [], 60)[0]:
        raise TimeoutError('operator input timed out')
    line = sys.stdin.readline(256)
    if not line.endswith('\n'):
        raise EOFError('operator input closed')
    return line[:-1]


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--candidate', required=True, type=Path)
    parser.add_argument('--trusted-key', required=True, type=Path)
    args = parser.parse_args()
    if not sys.stdin.isatty():
        raise ValueError('a current interactive operator terminal is required')
    def interrupted(signum, frame):
        raise InterruptedError('controller interrupted')
    signal.signal(signal.SIGTERM, interrupted)
    receipt = run_controller(args.candidate, args.trusted_key, prompt=interactive_prompt)
    output = Path.home() / '.local/state/action5/phase-b-receipts'
    output.mkdir(parents=True, exist_ok=True, mode=0o700)
    if output.is_symlink() or output.stat().st_uid != os.geteuid() or output.stat().st_mode & 0o077:
        raise ValueError('receipt directory must be private')
    path = output / (str(time.time_ns()) + '.json')
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'wb') as out:
        out.write(encode(receipt))
    print('收据：' + str(path) + '\n' + json.dumps({k: receipt[k] for k in ('status', 'reason', 'clean')}, ensure_ascii=False))
    return 0 if receipt['status'] == 'closed' and receipt['clean'] else 2


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (ValueError, OSError, RuntimeError, EOFError, TimeoutError, KeyboardInterrupt) as error:
        print('PHASE B STOPPED: ' + str(error), file=sys.stderr)
        raise SystemExit(2)
