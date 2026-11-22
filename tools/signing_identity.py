#!/usr/bin/env python3
"""Create or inspect a persistent project Ed25519 identity outside source trees.

Private key content never crosses stdout, release manifests or source bundles.
"""
import argparse
from datetime import datetime,timezone
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess

ROOT=Path(__file__).resolve().parents[1]
DEFAULT=Path.home()/'.config/action5-enhance/signing/release-ed25519-v1'


def safe_directory(folder):
    folder=Path(folder).absolute()
    if folder.resolve()!=folder:raise ValueError('signing directory must not use indirect paths')
    for forbidden in (ROOT,ROOT.parent/'action_reverse'):
        if folder.is_relative_to(forbidden):raise ValueError('private signing identity must remain outside source repositories')
    if folder.exists():
        info=folder.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.geteuid() or stat.S_IMODE(info.st_mode)!=0o700:
            raise ValueError('signing identity directory requires owner-only mode 0700')
    return folder


def regular(file,mode):
    if file.resolve()!=file:raise ValueError('indirect signing identity file')
    info=file.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or stat.S_IMODE(info.st_mode)!=mode or info.st_size>8192:
        raise ValueError('signing identity file owner, size or permissions differ')


def strict_json(data):
    def pairs(items):
        output={}
        for key,value in items:
            if key in output:raise ValueError('duplicate identity JSON field')
            output[key]=value
        return output
    return json.loads(data,object_pairs_hook=pairs)


def validate_descriptor(data):
    doc=strict_json(data) if isinstance(data,(str,bytes,bytearray)) else dict(data)
    required={'schema','algorithm','project','purpose','public_key_spki_sha256','key_id'}
    if set(doc)-{'created_at'}!=required or type(doc.get('schema')) is not int:
        raise ValueError('identity descriptor must contain public schema fields only')
    fixed={'schema':1,'algorithm':'Ed25519','project':'action5-enhance','purpose':'release'}
    if any(doc.get(k)!=v for k,v in fixed.items()):raise ValueError('invalid release identity descriptor')
    import re
    fingerprint=doc['public_key_spki_sha256']
    if not isinstance(fingerprint,str) or not re.fullmatch('[a-f0-9]{64}',fingerprint) or doc['key_id']!=fingerprint[:16]:raise ValueError('invalid identity fingerprint')
    if 'created_at' in doc:
        if not isinstance(doc['created_at'],str) or len(doc['created_at'])>40:raise ValueError('invalid identity timestamp')
        datetime.fromisoformat(doc['created_at'])
    return doc


def inspect(folder):
    folder=safe_directory(folder)
    private=folder/'release-private.pem';public=folder/'release-public.pem';identity=folder/'identity.json'
    regular(private,0o600);regular(public,0o644);regular(identity,0o644)
    code="const c=require('crypto'),f=require('fs'),k=c.createPrivateKey(f.readFileSync(process.argv[1])),p=c.createPublicKey(f.readFileSync(process.argv[2])),a=c.createPublicKey(k);if(k.asymmetricKeyType!=='ed25519'||p.asymmetricKeyType!=='ed25519'||!a.export({type:'spki',format:'der'}).equals(p.export({type:'spki',format:'der'})))process.exit(2);process.stdout.write(p.export({type:'spki',format:'der'}));"
    der=subprocess.check_output(['node','-e',code,str(private),str(public)],stderr=subprocess.DEVNULL)
    fingerprint=hashlib.sha256(der).hexdigest();doc=validate_descriptor(identity.read_bytes())
    if any(doc.get(k)!=v for k,v in {'schema':1,'algorithm':'Ed25519','project':'action5-enhance','purpose':'release','public_key_spki_sha256':fingerprint,'key_id':fingerprint[:16]}.items()):
        raise ValueError('signing descriptor does not match the private/public key pair')
    return {'identity':doc,'directory':str(folder),'public_key':str(public),'private_key_storage':'owner-only local file; not exported'}


def create(folder):
    folder=safe_directory(folder)
    if folder.exists():raise ValueError('identity already exists; use inspect, never overwrite a release identity')
    # These parents contain no secret; the final key directory is exclusively 0700.
    folder.parent.mkdir(parents=True,mode=0o700,exist_ok=True);folder.mkdir(mode=0o700)
    private=folder/'release-private.pem';public=folder/'release-public.pem'
    code="const c=require('crypto'),f=require('fs'),k=c.generateKeyPairSync('ed25519');f.writeFileSync(process.argv[1],k.privateKey.export({type:'pkcs8',format:'pem'}),{mode:0o600,flag:'wx'});f.writeFileSync(process.argv[2],k.publicKey.export({type:'spki',format:'pem'}),{mode:0o644,flag:'wx'});process.stdout.write(k.publicKey.export({type:'spki',format:'der'}));"
    der=subprocess.check_output(['node','-e',code,str(private),str(public)],stderr=subprocess.DEVNULL)
    fingerprint=hashlib.sha256(der).hexdigest()
    doc={'schema':1,'algorithm':'Ed25519','project':'action5-enhance','purpose':'release',
         'key_id':fingerprint[:16],'public_key_spki_sha256':fingerprint,
         'created_at':datetime.now(timezone.utc).isoformat(timespec='seconds')}
    target=folder/'identity.json'
    fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o644);os.fchmod(fd,0o644)
    public.chmod(0o644)
    with os.fdopen(fd,'w') as output:json.dump(doc,output,sort_keys=True,indent=2);output.write('\n');output.flush();os.fsync(output.fileno())
    for file in (private,public):
        with file.open('rb') as data:os.fsync(data.fileno())
    descriptor=os.open(folder,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(descriptor)
    finally:os.close(descriptor)
    return inspect(folder)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('action',choices=('create','inspect'));parser.add_argument('--directory',type=Path,default=DEFAULT)
    args=parser.parse_args();result=create(args.directory) if args.action=='create' else inspect(args.directory)
    print(json.dumps(result,ensure_ascii=False,sort_keys=True))

if __name__=='__main__':main()
