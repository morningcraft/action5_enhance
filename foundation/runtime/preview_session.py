"""Signed, expiring preview-only test authority; production adapter policy stays OFF.

No command-line activation entry exists. A trusted test-session controller must
supply signed root/default/policy evidence and a fresh operator/boot binding.
"""
from dataclasses import dataclass
import hashlib
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import threading
import time
from types import MappingProxyType

from capability_crypto import verify,public_key,SPKI
from capability_manifest import PROFILE,REGISTRY,archive_bytes,canonical,decode,registry
from capability_slots import owned,atomic,SlotManager
from capability_broker import SlotBroker

MARKER='sdk-example-preview-marker'
PHASE='B-adapter-acceptance'
CHANNEL='local-target-test-adapter'
MAX_LEASE_SECONDS=300
PIN='data/local/a5-2x/foundation/release-policy-public.pem'
HINT='run/a5-2x/sdk/preview-session.enabled'
SOCKET='run/a5-2x/sdk/preview-session.sock'


def digest(raw):return hashlib.sha256(raw).hexdigest()


def validate_policy(doc):
    expected={'schema','version','profile','channel','phase','publishable','hardware_acceptance','hardware_validated','requires_operator_confirmation','default_state','adapters','package','cohort'}
    if not isinstance(doc,dict) or set(doc)!=expected:raise ValueError('invalid Phase B public policy fields')
    if (type(doc['schema']) is not int or doc['schema']!=1 or doc['profile']!=PROFILE or doc['channel']!=CHANNEL or doc['phase']!=PHASE or
        doc['publishable'] is not False or doc['hardware_validated'] is not False or doc['requires_operator_confirmation'] is not True or
        doc['hardware_acceptance']!='not-performed' or doc['default_state']!='off' or doc['adapters']!=['preview-frame']):
        raise ValueError('Phase B permits only disabled-by-default preview tests')
    if not isinstance(doc['version'],str) or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+-target\.[1-9][0-9]*',doc['version']) or int(doc['version'].rsplit('.',1)[1])<2:raise ValueError('Phase B requires a separate target.2 or newer version')
    package=doc['package']
    if not isinstance(package,dict) or set(package)!={'id','version','archive_sha256'} or package['id']!=MARKER or package['version']!='0.1.0' or not re.fullmatch('[a-f0-9]{64}',package['archive_sha256']):raise ValueError('Phase B package is not the approved preview marker')
    expected={k:'0.5.2' for k in ('foundation','a5CLI','photo-enhance','devtools-ui')}
    if int(doc['version'].rsplit('.',1)[1])>=5:expected['foundation']='0.5.3'
    if doc['cohort']!=expected:raise ValueError('Phase B runtime cohort differs')
    return doc


def verify_authority(release_raw,release_sig,policy_raw,policy_sig,build_raw,build_sig,key,crypto_library=None):
    for raw,sig in ((release_raw,release_sig),(policy_raw,policy_sig),(build_raw,build_sig)):
        if len(raw)>65536:raise ValueError('Phase B evidence exceeds bound')
        verify(raw,sig,key,crypto_library)
    release,policy,build=map(decode,(release_raw,policy_raw,build_raw));validate_policy(policy)
    if (release.get('channel')!='local-target-test' or release.get('publishable') is not False or release.get('signing')!='project-release-ed25519' or
        release.get('activation_policy',{}).get('target_adapters')!='disabled' or release.get('target_test',{}).get('hardware_validated') is not False or
        release.get('profile')!=PROFILE or release.get('workbench')!=policy['version'] or release.get('phase_b_policy')!=policy or build.get('phase_b_policy')!=policy):
        raise ValueError('Phase B root/workbench/default marker authority differs')
    if release.get('public_key_spki_sha256')!=digest(SPKI+public_key(key)) or release.get('native_package',{}).get('sha256')!=policy['package']['archive_sha256']:raise ValueError('Phase B signing identity differs')
    if build.get('profile')!=PROFILE or build.get('target_test_policy',{}).get('version')!=policy['version'] or build.get('target_test_policy',{}).get('publishable') is not False:raise ValueError('Phase B is not bound to a signed target candidate')
    return policy


@dataclass(frozen=True)
class PreviewApproval:
    manifest_raw:bytes

    @property
    def manifest(self):return decode(self.manifest_raw)
    payload:dict
    archive_sha256:str
    policy_sha256:str
    boot:str
    nonce:str
    expires_at:int
    cohort:tuple

    def active(self,boot):return boot==self.boot and time.time()<self.expires_at


def approve(root,release_raw,release_sig,policy_raw,policy_sig,build_raw,build_sig,archive,signature,operator,*,crypto_library=None):
    root=Path(root).resolve(strict=True)
    key=owned(root,root/PIN,4096,0o644)
    active=decode(owned(root,root/'data/local/a5-2x/active-packages.json',256*1024,0o600))
    foundation=active.get('packages',{}).get('foundation',{})
    pin=next((r for r in foundation.get('files',[]) if r.get('path')==PIN),None)
    if not pin or pin.get('sha256')!=digest(key) or pin.get('mode')!=0o644:raise ValueError('Phase B authority key is not Foundation-pinned')
    policy=verify_authority(release_raw,release_sig,policy_raw,policy_sig,build_raw,build_sig,key,crypto_library)
    if {k:v.get('version') for k,v in active.get('packages',{}).items()}!=policy['cohort']:raise ValueError('Phase B requires the signed candidate cohort')
    production=decode(owned(root,root/'data/local/a5-2x/foundation/native-adapters.json',4096,0o644))
    if (type(production) is not dict or set(production)!={'schema','profile','enabled','policy'} or
            type(production['schema']) is not int or production['schema']!=1 or production['profile']!=PROFILE or
            production['enabled'] is not False or production['policy']!='offline-only'):
        raise ValueError('production adapter policy must remain OFF')
    existing=root/REGISTRY
    if os.path.lexists(existing) and registry(owned(root,existing,256*1024,0o600),root!=Path('/'))['packages']:
        raise ValueError('close regular native packages before a preview test')
    fixture=root!=Path('/')
    if fixture:boot=decode(owned(root,root/'.a5-native-fixture.json',4096,0o600))['boot']
    else:
        if os.geteuid()!=0:raise ValueError('Phase B target session requires Root')
        boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    fields={'schema','phase','profile','camera_id','policy_sha256','boot','nonce','issued_at','expires_at','operator_confirmed'}
    now=time.time()
    if (not isinstance(operator,dict) or set(operator)!=fields or type(operator['schema']) is not int or operator['schema']!=1 or operator['phase']!=PHASE or
        operator['profile']!=PROFILE or operator['operator_confirmed'] is not True or operator['policy_sha256']!=digest(policy_raw) or operator['boot']!=boot or
        not isinstance(operator['camera_id'],str) or not re.fullmatch('[A-F0-9]{8}',operator['camera_id']) or not re.fullmatch('[a-f0-9]{32}',operator['nonce']) or
        type(operator['issued_at']) is not int or type(operator['expires_at']) is not int or not 0<=now-operator['issued_at']<=120 or
        not now<operator['expires_at']<=operator['issued_at']+MAX_LEASE_SECONDS):raise ValueError('fresh confirmed preview-only session is required')
    verify(archive,signature,key,crypto_library)
    if digest(archive)!=policy['package']['archive_sha256']:raise ValueError('Phase B archive is not policy-approved')
    manifest,payload=archive_bytes(archive,fixture)
    if manifest['id']!=MARKER or manifest['version']!='0.1.0' or manifest['sdk']['slots']!=['preview-frame']:raise ValueError('Phase B cannot execute other native slots')
    return PreviewApproval(canonical(manifest),MappingProxyType(payload),digest(archive),digest(policy_raw),boot,operator['nonce'],operator['expires_at'],tuple(sorted(policy['cohort'].items())))


class PreviewTestSession:
    def __init__(self,root,approval,*,crypto_library=None):
        self.root=Path(root).resolve(strict=True);self.approval=approval
        if not isinstance(approval,PreviewApproval):raise ValueError('signed preview approval required')
        self.manager=SlotManager(self.root,crypto_library=crypto_library,preview_approval=approval)
        self.broker=None;self.timer=None;self.closed=False;self.hint_inode=None;self.lock_fd=None

    def _journal(self):return self.root/('.transactions' if self.root!=Path('/') else 'data/local/a5-workbench-protocol2/journal')

    def _lock_path(self):return self._journal()/'.lifecycle.lock'

    def adopt_lock(self, fd):
        """Adopt the helper's already-held lifecycle lock after identity checks."""
        if type(fd) is not int or self.lock_fd is not None:raise ValueError('invalid preview lifecycle lock adoption')
        lock=self._lock_path()
        try:
            owned(self.root,lock,4096,0o600)
            expected=lock.lstat();actual=os.fstat(fd)
            if (not stat.S_ISREG(expected.st_mode) or not stat.S_ISREG(actual.st_mode) or
                    expected.st_uid!=os.geteuid() or actual.st_uid!=os.geteuid() or
                    stat.S_IMODE(expected.st_mode)!=0o600 or stat.S_IMODE(actual.st_mode)!=0o600 or
                    expected.st_nlink!=1 or actual.st_nlink!=1 or
                    (expected.st_dev,expected.st_ino)!=(actual.st_dev,actual.st_ino)):
                raise ValueError('preview lifecycle lock identity differs')
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as error:raise ValueError('preview lifecycle lock is unavailable') from error
        self.lock_fd=fd

    def _open_lock(self):
        from capability_slots import directory
        journal=self._journal();directory(self.root,journal);lock=self._lock_path()
        if os.path.lexists(lock):owned(self.root,lock,4096,0o600)
        fd=os.open(lock,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
        try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except Exception:
            os.close(fd);raise RuntimeError('another package maintenance transaction is active')
        self.lock_fd=fd

    def _preflight(self):
        active=decode(owned(self.root,self.root/'data/local/a5-2x/active-packages.json',256*1024,0o600))
        if type(active) is not dict or not isinstance(active.get('packages'),dict):raise ValueError('active package state differs')
        if any(not isinstance(row,dict) for row in active['packages'].values()):raise ValueError('active package state differs')
        versions={name:row.get('version') for name,row in active['packages'].items()}
        if versions!=dict(self.approval.cohort):raise ValueError('signed preview cohort is no longer active')
        production=decode(owned(self.root,self.root/'data/local/a5-2x/foundation/native-adapters.json',4096,0o644))
        if (type(production) is not dict or set(production)!={'schema','profile','enabled','policy'} or
                type(production['schema']) is not int or production['schema']!=1 or production['profile']!=PROFILE or
                production['enabled'] is not False or production['policy']!='offline-only'):
            raise ValueError('production adapter policy must remain OFF')
        native=self.root/REGISTRY
        if os.path.lexists(native) and registry(owned(self.root,native,256*1024,0o600),self.root!=Path('/'))['packages']:
            raise ValueError('close regular native packages before a preview test')
        if os.path.lexists(self._journal()/'pending'):raise ValueError('recover the pending four-package transaction before preview testing')
        if os.path.lexists(self.root/HINT):raise ValueError('another preview hint must be inspected before activation')

    def start(self):
        if not self.approval.active(self.manager.boot):raise ValueError('preview session expired or boot changed')
        try:
            if self.lock_fd is None:
                self._open_lock()
            else:
                # Reassert the adopted open-file-description lock without opening
                # a second descriptor or changing the helper's lock identity.
                try:fcntl.flock(self.lock_fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                except OSError as error:raise RuntimeError('preview lifecycle lock is unavailable') from error
            self._preflight()
            self.manager.start(background=False);status=self.manager.wait_ready()
            if status.get('global_error') or not status.get('packages',{}).get(MARKER,{}).get('loaded'):raise RuntimeError('preview test worker failed to load')
            self.broker=SlotBroker(self.manager,path=self.root/SOCKET,allowed_bits={2})
            self.broker.start()
            raw=f'A5PREVIEW1 {self.approval.boot} {self.approval.expires_at} {self.approval.policy_sha256}\n'.encode()
            atomic(self.root,self.root/HINT,raw);self.hint_inode=(self.root/HINT).stat().st_ino
            self.timer=threading.Timer(max(0,self.approval.expires_at-time.time()),self.close);self.timer.daemon=True;self.timer.start()
            return {'preview_only':True,'expires_at':self.approval.expires_at,'policy_sha256':self.approval.policy_sha256,'status':status}
        except Exception:self.close();raise

    def close(self):
        if self.closed:return
        self.closed=True
        if self.timer:self.timer.cancel()
        hint=self.root/HINT
        if self.hint_inode and hint.exists() and hint.lstat().st_ino==self.hint_inode:hint.unlink()
        if self.broker:self.broker.close()
        self.manager.close()
        if self.lock_fd is not None:os.close(self.lock_fd);self.lock_fd=None
