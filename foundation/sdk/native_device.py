"""SD3 offline native installer: independent ledger, verified CAS and lifecycle.

Real camera transport/acceptance stays gated for SD4. Fixture execution requires
an explicitly supplied host policy; target ARM64 Foundation bytes stay intact.
"""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import threading
import uuid

from a5_sdk import foundation_health
from file_transaction import File, Transaction, current, durable_write, pin, sync_dir
from lifecycle import FixtureDevice, read_state, owners
from capability_crypto import public_key, SPKI, verify
from capability_manifest import (BASE, PROFILE, REGISTRY, MAX_ARCHIVE, archive_bytes,
                                 canonical, decode, identifier, registry)
from capability_service import CONTROL, request, require_runtime
from capability_slots import directory, owned

STORE='data/local/a5-2x/native-journal'
TRUST='data/local/a5-2x/foundation/native-trust'
FOUR='data/local/a5-2x/active-packages.json'
KEY=re.compile(r'data/local/a5-2x/foundation/native-trust/[a-f0-9]{64}\.pem')
PAYLOAD=re.compile(r'data/local/a5-2x/capabilities/([a-z][a-z0-9]*(?:-[a-z0-9]+)*)/(package\.tar\.gz|package\.sig|liba5_cap_[a-z0-9_]{1,64}\.so)')


def digest(data):return hashlib.sha256(data).hexdigest()


def pem_key(data):
    import base64
    value=base64.b64encode(SPKI+public_key(data))
    return b'-----BEGIN PUBLIC KEY-----\n'+b'\n'.join(value[i:i+64] for i in range(0,len(value),64))+b'\n-----END PUBLIC KEY-----\n'


def scoped(name):
    if name==REGISTRY or KEY.fullmatch(name):return True
    match=PAYLOAD.fullmatch(name)
    if match:identifier(match[1]);return True
    return False


class NativeController:
    def __init__(self,root,crypto=None,owner=None):
        self.root=root;self.crypto=crypto;self.owner=owner or int(os.environ.get('A5_NATIVE_OWNER_PID',os.getppid()))

    def status(self):
        if not os.path.lexists(self.root/CONTROL):return {'running':False,'packages':{}}
        return request(self.root,'status')

    def ensure(self):
        try:self.status();alive=os.path.lexists(self.root/CONTROL)
        except (ConnectionError,FileNotFoundError):alive=False
        if alive:return
        script=self.root/'data/local/a5-2x/foundation/capability_service.py'
        installed=read_state(self.root)['foundation']
        for row in installed['files']:
            if row['path'].startswith('data/local/a5-2x/foundation/'):
                if pin(current(self.root/row['path']))!={'mode':row['mode'],'sha256':row['sha256']}:
                    raise RuntimeError('Foundation runtime differs before service startup')
        args=[sys.executable,'-I','-B',str(script),'--root',str(self.root),'--trust-dir',str(self.root/TRUST),'--owner',str(self.owner)]
        if self.crypto:args+=['--crypto-library',self.crypto]
        child=subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True,
                               env={'PATH':'/usr/bin:/bin','LANG':'C'})
        threading.Thread(target=child.wait,daemon=True).start()
        deadline=time.monotonic()+3
        while time.monotonic()<deadline:
            if child.poll() is not None:raise RuntimeError('native service failed to start')
            try:
                if (self.root/CONTROL).exists():request(self.root,'status');return
            except (ConnectionError,FileNotFoundError):pass
            time.sleep(.02)
        child.terminate();child.wait(timeout=3);raise TimeoutError('native service startup timed out')

    def pause(self):
        if os.path.lexists(self.root/CONTROL):
            try:return request(self.root,'quiesce')
            except (ConnectionRefusedError,FileNotFoundError):
                self.ensure();return request(self.root,'quiesce')
        return {'quiesced':True}

    def activate(self):
        self.ensure();active=request(self.root,'status')
        raw=owned(self.root,self.root/REGISTRY,256*1024,0o600) if os.path.lexists(self.root/REGISTRY) else b''
        if active.get('running') and active.get('ledger_sha256')==digest(raw):return active
        return request(self.root,'activate')

    def shutdown(self):
        if not os.path.lexists(self.root/CONTROL):return
        request(self.root,'shutdown')
        deadline=time.monotonic()+3
        while os.path.lexists(self.root/CONTROL) and time.monotonic()<deadline:time.sleep(.02)
        if os.path.lexists(self.root/CONTROL):raise RuntimeError('native service did not release its control endpoint')


class NativeDevice:
    def __init__(self,root,*,host_fixture=False,host_policy=None,crypto_library=None,owner=None):
        self.root=Path(root).resolve(strict=True)
        self.four=FixtureDevice(self.root)  # Explicitly never accepts / or a camera.
        self.host_fixture=host_fixture;self.host_policy=Path(host_policy) if host_policy else None
        self.crypto=crypto_library;self.controller=NativeController(self.root,crypto_library,owner)
        self.store=self.root/STORE;self.pending=self.store/'pending'

    def ledger(self):
        raw=owned(self.root,self.root/REGISTRY,256*1024,0o600) if os.path.lexists(self.root/REGISTRY) else None
        return registry(raw,self.host_fixture),raw

    def baseline(self,recovery=False):
        active=read_state(self.root);version=tuple(map(int,active.get('foundation',{}).get('version','0.0.0').split('.')))
        if not (0,5,0)<=version<(0,6,0):raise RuntimeError('native SDK requires Foundation >=0.5.0,<0.6.0')
        if os.path.lexists(self.four.pending):raise RuntimeError('four-package transaction pending')
        if not recovery and os.path.lexists(self.pending):raise RuntimeError('recover the pending native transaction first')
        if any((self.root/'.sdk-journal').glob('*/pending')):raise RuntimeError('SDK tool transaction pending')
        marker=json.loads(owned(self.root,self.root/'.a5-fixture.json',65536,0o600))
        if marker.get('maintenance','idle')!='idle':raise RuntimeError('native lifecycle requires an idle maintenance boundary')
        health=foundation_health(self.root)
        if not health['ready']:raise RuntimeError('Foundation is not ready')
        # Inspect only. Native transactions never re-run boot.py or reload camera services.
        for name,expected in owners(active).items():
            if pin(current(self.root/name))!=expected:raise RuntimeError('installed four-package file differs')
        return {'active_sha256':digest(owned(self.root,self.root/FOUR,256*1024,0o600)),
                'health':health}

    def prepare_host(self):
        if not self.host_fixture:raise RuntimeError('offline native execution requires explicit --host-fixture')
        marker=self.root/'.a5-native-fixture.json'
        if marker.exists():
            owned(self.root,marker,4096,0o600)
            return
        if self.host_policy is None:raise RuntimeError('offline execution requires an explicit host policy library')
        data=self.host_policy.read_bytes()
        if not 0<len(data)<2*1024*1024:raise ValueError('invalid host policy library')
        directory(self.root,self.root/'run/a5-2x/sdk')
        target='run/a5-2x/sdk/fixture-policy.so'
        if os.path.lexists(self.root/target):raise ValueError('unowned fixture policy path')
        durable_write(self.root/target,File(data))
        durable_write(marker,File(canonical({'schema':1,'profile':PROFILE,'boot':'fixture-'+uuid.uuid4().hex,
                     'host_policy':{'path':target,'sha256':digest(data)}}),0o600))

    def signed(self,archive,signature,key):
        archive=Path(archive);signature=Path(signature)
        if archive.stat().st_size>16*1024*1024:raise ValueError('native transaction archive exceeds 16 MiB')
        raw=archive.read_bytes();sig=signature.read_bytes();pem=pem_key(Path(key).read_bytes())
        verify(raw,sig,pem,self.crypto)
        doc,payload=archive_bytes(raw,self.host_fixture)
        entry={'manifest':doc,'archive_sha256':digest(raw),'key_sha256':digest(pem)}
        files={name:File(body) for name,body in payload.items()}
        files.update({f"{BASE}/{doc['id']}/package.tar.gz":File(raw,0o600),
                      f"{BASE}/{doc['id']}/package.sig":File(sig,0o600),f'{TRUST}/{digest(pem)}.pem':File(pem)})
        return entry,files

    def installed_files(self,package,entry):
        doc=entry['manifest'];paths=[r['path'] for r in doc['files']]+[f'{BASE}/{package}/package.tar.gz',f'{BASE}/{package}/package.sig',f"{TRUST}/{entry['key_sha256']}.pem"]
        files={name:current(self.root/name) for name in paths}
        if any(v is None for v in files.values()):raise RuntimeError('native installed files are incomplete')
        raw=files[f'{BASE}/{package}/package.tar.gz'];sig=files[f'{BASE}/{package}/package.sig'];key=files[f"{TRUST}/{entry['key_sha256']}.pem"]
        if raw.mode!=0o600 or sig.mode!=0o600 or key.mode!=0o644 or digest(raw.data)!=entry['archive_sha256'] or digest(key.data)!=entry['key_sha256']:
            raise ValueError('native installed registration differs')
        verify(raw.data,sig.data,key.data,self.crypto);signed,_=archive_bytes(raw.data,self.host_fixture)
        if signed!=doc:raise ValueError('native signed manifest differs from ledger')
        for row in doc['files']:
            if pin(files[row['path']])!={'mode':row['mode'],'sha256':row['sha256']}:raise ValueError('native installed library differs')
        for name in paths:owned(self.root,self.root/name,16*1024*1024,files[name].mode)
        return files

    def transaction(self,names=None,folder=None):
        directory(self.root,self.store)
        folder=folder or self.pending
        if names is None:
            saved=current(folder/'state.json')
            if saved is None:raise RuntimeError('native journal preparation incomplete')
            doc=decode(saved.data);names=[r['name'] for r in doc['files']]
        if any(not scoped(n) for n in names):raise ValueError('native journal exceeds ownership scope')
        return Transaction(self.root,folder,set(names))

    def history_target(self,package,ledger):
        if not self.store.exists():raise ValueError('no native rollback history')
        for folder in sorted(self.store.glob('committed-*'),key=lambda p:p.stat().st_mtime_ns,reverse=True):
            if not re.fullmatch('committed-[a-f0-9]{32}',folder.name):continue
            tx=self.transaction(folder=folder);saved=tx.load()
            marker=next(((i,r) for i,r in enumerate(saved['files']) if r['name']==REGISTRY),None)
            if marker is None:continue
            i,row=marker;sides={}
            for side in ('before','after'):
                value=current(folder/f'{i}.{side}')
                if pin(value)!=row[side]:raise ValueError('native history ledger snapshot differs')
                sides[side]=registry(value.data if value else None,self.host_fixture)['packages']
            if sides['before'].get(package)==sides['after'].get(package):continue
            if ledger['packages'].get(package)!=sides['after'].get(package):raise RuntimeError('native current package differs from rollback history')
            target=sides['before'].get(package);writes={}
            for i,row in enumerate(saved['files']):
                if row['name'].startswith(f'{BASE}/{package}/') or KEY.fullmatch(row['name']):
                    value=current(folder/f'{i}.before')
                    if pin(value)!=row['before']:raise ValueError('native rollback payload snapshot differs')
                    writes[row['name']]=value
            if target:
                needed={r['path'] for r in target['manifest']['files']}|{f'{BASE}/{package}/package.tar.gz',f'{BASE}/{package}/package.sig',f"{TRUST}/{target['key_sha256']}.pem"}
                if not needed<=writes.keys() or any(writes[n] is None for n in needed):raise ValueError('native rollback snapshot is incomplete')
            return target,writes,folder.name
        raise ValueError('no completed native change to roll back')

    def plan(self,action,package,archive=None,signature=None,key=None):
        identifier(package);baseline=self.baseline();ledger,raw=self.ledger();before=ledger['packages'].get(package)
        previous=self.installed_files(package,before) if before else {};after=dict(ledger['packages']);writes={};history=None
        if action=='install':
            target,payload=self.signed(archive,signature,key)
            if target['manifest']['id']!=package:raise ValueError('native package identity differs')
            minimum=(0,5,1) if target['manifest']['requires']['foundation']=='>=0.5.1,<0.6.0' else (0,5,0)
            actual=tuple(map(int,baseline['health']['packages']['foundation'].split('.')))
            if actual<minimum:raise RuntimeError('native extension requires Foundation >=0.5.1')
            if before and before['manifest']['version']==target['manifest']['version'] and before!=target:raise ValueError('change native version before replacing contents')
            writes={name:None for name in previous if name.startswith(f'{BASE}/{package}/')};writes.update(payload)
            after[package]=target
            # Save the previous anchor in every update history so rollback is self-contained.
            for name,value in previous.items():
                if name.startswith(TRUST+'/'):writes.setdefault(name,value)
        elif action=='uninstall':
            if before is None:raise ValueError('native capability is not installed')
            target=None;after.pop(package);writes={name:None for name in previous if name.startswith(f'{BASE}/{package}/')}
            writes.update({name:value for name,value in previous.items() if name.startswith(TRUST+'/')})
        elif action=='rollback':
            target,writes,history=self.history_target(package,ledger)
            if target is None:after.pop(package,None)
            else:after[package]=target
        else:raise ValueError('unknown native operation')
        new={'schema':1,'protocol':2,'profile':PROFILE,'packages':after};registry(canonical(new),self.host_fixture)
        writes[REGISTRY]=File(canonical(new),0o600)
        if before and action=='rollback':
            # Keep a prior trusted key available for a subsequent reverse rollback.
            for name,value in previous.items():
                if name.startswith(TRUST+'/'):writes.setdefault(name,value)
        for name,value in tuple(writes.items()):
            if name.startswith(TRUST+'/') and value is None and any(r['key_sha256']==Path(name).stem for r in after.values()):
                writes[name]=current(self.root/name)  # Another package still depends on this anchor.
        expected={name:pin(current(self.root/name)) for name in writes}
        for name in writes:
            if name!=REGISTRY and not name.startswith(TRUST+'/') and name not in previous and expected[name] is not None:
                raise ValueError('native install would overwrite an unregistered file')
        for name,value in previous.items():
            if name in expected and expected[name]!=pin(value):raise RuntimeError('native current files changed during plan')
        for name,value in writes.items():
            if name.startswith(TRUST+'/') and value is not None and current(self.root/name) is not None and current(self.root/name)!=value:
                raise ValueError('native trust anchor collision')
        chosen=target or before
        doc=chosen['manifest'];trust=[name.rsplit('/',1)[1][:-4] for name in writes if name.startswith(TRUST+'/') and expected[name] is None and writes[name] is not None]
        detail={'domain':'native','action':action,'packages':[package],
                'before':{k:v['manifest']['version'] for k,v in ledger['packages'].items()},
                'after':{k:v['manifest']['version'] for k,v in after.items()},
                'requiresFoundation':'>=0.5.0,<0.6.0','registerTrust':sorted(trust),'removeTrust':sorted(Path(n).stem for n,v in writes.items() if n.startswith(TRUST+'/') and v is None),'writes':sorted(writes),
                'entries':[{'id':package,'version':doc['version'],'slots':doc['sdk']['slots'],'abi':doc['sdk']['abi'],'profile':PROFILE,
                            'libraries':[{'path':r['path'],'sha256':r['sha256']} for r in doc['files']],'paths':sorted(writes)}],
                'baseline':baseline,'ledger_sha256':digest(raw or b''),'pins':expected,'history':history,
                'archive_sha256':target['archive_sha256'] if target else None}
        detail['token']=digest(canonical(detail));return detail,writes

    def retain(self,state):
        dest=self.store/(state['phase']+'-'+uuid.uuid4().hex);self.pending.rename(dest);sync_dir(self.store)
        return str(dest.relative_to(self.root))

    def change(self,action,package,archive=None,signature=None,key=None,*,token=None,after_write=None):
        with self.four.lock():
            plan,writes=self.plan(action,package,archive,signature,key)
            if token is not None and token!=plan['token']:raise RuntimeError('native plan changed; review it again')
            previous_runtime=self.safe_status()
            self.prepare_host();tx=self.transaction(writes)
            tx.prepare(writes,plan['pins'])
            try:
                self.controller.pause();tx.apply(after_write)
                running=self.controller.activate()
                require_runtime(running,self.ledger()[0]['packages'],previous_runtime,package if package in plan['after'] else None)
                if self.baseline(recovery=True)!=plan['baseline']:raise RuntimeError('four-package baseline changed during native operation')
                state=tx.commit(True)
            except Exception:
                phase=tx.load()['phase']
                if phase!='prepared':self.controller.pause()
                state=tx.rollback()
                self.retain(state)
                if phase!='prepared':self.controller.activate()
                raise
            return {'phase':state['phase'],'id':package,'installed':package in plan['after'],
                    'packages':plan['after'],'runtime':running,'receipt':self.retain(state)}

    def recover(self):
        with self.four.lock():
            self.baseline(recovery=True)
            if not os.path.lexists(self.pending):return {'phase':'no-pending'}
            if not (self.pending/'state.json').exists():
                state={'phase':'discarded-preparation'};running=self.safe_status()
            else:
                tx=self.transaction();state=tx.load();phase=state['phase']
                if phase=='prepared':
                    state=tx.rollback();running=self.safe_status()  # No installed bytes were touched.
                else:
                    self.controller.pause()
                    if phase!='committed':state=tx.rollback()
                    running=self.controller.activate()
            return {'phase':state['phase'],'runtime':running,'receipt':self.retain(state)}

    def safe_status(self):
        try:return self.controller.status()
        except (OSError,RuntimeError,ValueError) as error:return {'running':None,'error':str(error),'needs_runtime_recovery':True}

    def remove_trust(self,fingerprint):
        if not re.fullmatch('[a-f0-9]{64}',fingerprint):raise ValueError('invalid native key fingerprint')
        with self.four.lock():
            self.baseline();ledger,_=self.ledger()
            if any(r['key_sha256']==fingerprint for r in ledger['packages'].values()):raise ValueError('native trust anchor is still used by an installed package')
            name=f'{TRUST}/{fingerprint}.pem';value=current(self.root/name)
            if value is None:raise ValueError('native trust anchor is not registered')
            owned(self.root,self.root/name,4096,0o644)
            previous_runtime=self.safe_status()
            tx=self.transaction([name]);tx.prepare({name:None},{name:pin(value)})
            try:
                self.controller.pause();tx.apply();running=self.controller.activate()
                require_runtime(running,ledger['packages'],previous_runtime);state=tx.commit(True)
            except Exception:
                phase=tx.load()['phase']
                if phase!='prepared':self.controller.pause()
                rolled=tx.rollback();self.retain(rolled)
                if phase!='prepared':self.controller.activate()
                raise
            return {'phase':'committed','removed_key':fingerprint,'receipt':self.retain(state)}

    def status(self):
        ledger,_=self.ledger();trust=[]
        folder=self.root/TRUST
        if folder.exists():
            for item in sorted(folder.glob('*.pem')):
                if not re.fullmatch('[a-f0-9]{64}\\.pem',item.name):raise ValueError('invalid native trust anchor filename')
                body=owned(self.root,item,4096,0o644)
                if digest(body)!=item.stem:raise ValueError('native trust anchor fingerprint differs')
                trust.append({'sha256':item.stem,'used_by':[k for k,v in ledger['packages'].items() if v['key_sha256']==item.stem]})
        return {'installed':{k:v['manifest']['version'] for k,v in ledger['packages'].items()},
                'pending':os.path.lexists(self.pending),'runtime':self.controller.status(),'trust':trust}

    def log(self,package):
        identifier(package);path=self.root/'data/local/a5-2x/logs/sdk'/f'{package}.log'
        return {'id':package,'text':owned(self.root,path,16384,0o600).decode('utf-8','replace') if path.exists() else ''}
