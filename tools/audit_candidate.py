"""Recursively inventory candidate contents and exclude private and unowned resources."""
from pathlib import PurePosixPath,Path
import gzip
import hashlib
import io
import json
import tarfile
import zipfile

from elf_inventory import inventory

DENIED_EXTENSIONS={'.cube','.a5lt','.img','.dng','.mp4','.mov','.jpg','.jpeg','.pkl','.sqlite','.db','.apk'}
DENIED_DIRS={'.git','node_modules','__pycache__','builtin-masters','backup_9008','re','backups'}
TEXT_FORBIDDEN=(b'/'+b'Users/',b'0799'+b'FF23',b'A535'+b'E1B8',b'-----BEGIN '+b'PRIVATE KEY-----',
                b'-----BEGIN '+b'RSA PRIVATE KEY-----',b'-----BEGIN '+b'EC PRIVATE KEY-----')
MAX_EXPANDED=96*1024*1024


def scan(filename, expected_elf):
    contents=Path(filename).read_bytes()
    rows=[]
    seen=0
    def walk(name,data,depth=0):
        nonlocal seen
        if depth>5:raise ValueError('candidate nested too deeply')
        seen+=len(data)
        if seen>MAX_EXPANDED:raise ValueError('expanded candidate exceeds the limit')
        leaf=name.rsplit('!',1)[-1]
        path=PurePosixPath(leaf)
        if path.is_absolute() or '..' in path.parts or path.suffix.lower() in DENIED_EXTENSIONS or DENIED_DIRS&set(path.parts):
            raise ValueError('excluded resource: '+name)
        if any(fragment in data for fragment in TEXT_FORBIDDEN):
            raise ValueError('private content found in '+name)
        sha=hashlib.sha256(data).hexdigest()
        record={'path':name,'bytes':len(data),'sha256':sha}
        if data.startswith(b'\x7fELF'):
            if sha not in expected_elf:raise ValueError('unregistered ELF payload: '+name)
            elf=inventory(data)
            if elf['machine']!=183:raise ValueError('unexpected target architecture: '+name)
            record['elf']=elf
        elif data.startswith(b'PK\x03\x04'):
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                names=set()
                for item in archive.infolist():
                    if item.filename in names:raise ValueError('duplicate ZIP member')
                    names.add(item.filename)
                    if item.is_dir():continue
                    if item.file_size>MAX_EXPANDED or ((item.external_attr>>16)&0o170000)==0o120000:
                        raise ValueError('indirect or oversized ZIP file')
                    walk(name+'!'+item.filename,archive.read(item),depth+1)
        elif data.startswith(b'\x1f\x8b'):
            with gzip.GzipFile(fileobj=io.BytesIO(data)) as source:
                expanded=source.read(MAX_EXPANDED+1)
            if len(expanded)>MAX_EXPANDED:raise ValueError('archive decompression limit')
            with tarfile.open(fileobj=io.BytesIO(expanded),mode='r:') as archive:
                names=set()
                for item in archive:
                    if item.name in names or not item.isfile():raise ValueError('indirect or duplicate tar file')
                    names.add(item.name)
                    if item.size>MAX_EXPANDED:raise ValueError('oversized tar member')
                    walk(name+'!'+item.name,archive.extractfile(item).read(),depth+1)
        rows.append(record)
    walk(Path(filename).name,contents)
    return rows


def known_elf(packages):
    output={}
    for archive in Path(packages).glob('*.tar.gz'):
        with tarfile.open(archive) as tar:
            for file in tar:
                data=tar.extractfile(file).read()
                if data.startswith(b'\x7fELF'):
                    sha=hashlib.sha256(data).hexdigest()
                    output[sha]={'package':archive.name,'member':file.name,**inventory(data)}
    record=Path(packages)/'build.json'
    if not record.is_file():record=Path(packages)/'build-baseline.json'
    metadata=json.loads(record.read_bytes())
    sdk=any(name.startswith('a5-foundation-0.5.') for name in metadata.get('artifacts',{}))
    expected=10 if sdk else 8
    if len(output)!=expected:
        raise ValueError(f'expected {expected} built ARM64 binaries in the four-package baseline')
    return output
