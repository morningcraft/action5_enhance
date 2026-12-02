"""SD2 native capability archives, separate from the fixed four-package layout."""
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import struct
import tarfile

API = 'a5-capability-sdk/v1'
ABI = 1
PROFILE = 'ac204-b4deabe-5.15.123-ab602'
BASE = 'data/local/a5-2x/capabilities'
SLOTS = {'jpeg-return': ('a5_slot_jpeg_return', 1, 80),
         'preview-frame': ('a5_slot_preview_frame', 2, 8),
         'gui-page': ('a5_slot_gui_register', 4, 100),
         'device-command': ('a5_slot_device_command', 8, 5000),
         'photo-geometry': ('a5_slot_photo_geometry', 16, 1)}
MAX_ARCHIVE = 32 * 1024 * 1024
MAX_LIBRARY = 8 * 1024 * 1024
RESERVED = {'foundation', 'photo-enhance', 'devtools-ui', 'a5CLI', 'c5', 'sdk'}


def canonical(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False) + '\n').encode()


def _pairs(rows):
    out = {}
    for key, value in rows:
        if key in out:
            raise ValueError('duplicate JSON key')
        out[key] = value
    return out


def decode(data):
    return json.loads(data, object_pairs_hook=_pairs,parse_constant=lambda value: (_ for _ in ()).throw(ValueError('non-finite JSON number')))


def identifier(value):
    if (not isinstance(value, str) or len(value) > 48 or value in RESERVED or
            not re.fullmatch(r'[a-z][a-z0-9]*(?:-[a-z0-9]+)*', value)):
        raise ValueError('invalid native capability id')
    return value


def version(value):
    if not isinstance(value, str) or not re.fullmatch(r'(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}', value):
        raise ValueError('invalid capability version')
    return value


def library_name(value):
    if not isinstance(value, str) or not re.fullmatch(r'liba5_cap_[a-z0-9_]{1,64}\.so', value):
        raise ValueError('native library must have a registered basename')
    return value


def validate(doc, fixture=False):
    fields = {'schema', 'channel', 'id', 'kind', 'version', 'protocol', 'profile', 'requires', 'files', 'sdk'}
    if not isinstance(doc, dict) or set(doc) != fields:
        raise ValueError('native manifest fields differ')
    package = identifier(doc['id']); version(doc['version'])
    channel = 'host-fixture' if fixture else 'local-review'
    if (type(doc['schema']) is not int or doc['schema'] != 2 or type(doc['protocol']) is not int or
            doc['protocol'] != 2 or doc['kind'] != 'capability' or doc['profile'] != PROFILE or doc['channel'] != channel):
        raise ValueError('unsupported native manifest schema/profile/channel')
    if doc['requires'] not in ({'foundation':'>=0.5.0,<0.6.0'},{'foundation':'>=0.5.1,<0.6.0'}):
        raise ValueError('native capability requires Foundation >=0.5.0,<0.6.0')
    sdk = doc['sdk']
    if not isinstance(sdk, dict) or set(sdk)-{'gui_model'} != {'api', 'abi', 'profile', 'slots', 'libraries'}:
        raise ValueError('native sdk fields differ')
    if sdk['api'] != API or type(sdk['abi']) is not int or sdk['abi'] != ABI or sdk['profile'] != PROFILE:
        raise ValueError('unsupported native SDK ABI/profile')
    if 'gui_model' in sdk and (sdk['gui_model']!='a5-gui-model/v1' or 'gui-page' not in sdk['slots'] or doc['requires']!={'foundation':'>=0.5.1,<0.6.0'}):
        raise ValueError('GUI model extension requires its declared slot and Foundation >=0.5.1')
    slots = sdk['slots']; libs = sdk['libraries']
    if (not isinstance(slots, list) or not slots or any(not isinstance(s, str) or s not in SLOTS for s in slots)
            or len(set(slots)) != len(slots)):
        raise ValueError('unknown or duplicate native slot')
    if not isinstance(libs, list) or not 1 <= len(libs) <= 4:
        raise ValueError('invalid native library count')
    for name in libs: library_name(name)
    if len(set(libs)) != len(libs) or libs != sorted(libs):
        raise ValueError('native libraries must be unique and sorted')
    if not isinstance(doc['files'], list) or len(doc['files']) != len(libs):
        raise ValueError('native payload may contain declared libraries only')
    expected = [f'{BASE}/{package}/{name}' for name in libs]
    if [r.get('path') for r in doc['files'] if isinstance(r, dict)] != expected:
        raise ValueError('native payload path escapes its package namespace')
    for row in doc['files']:
        if (set(row) != {'path', 'mode', 'sha256'} or type(row['mode']) is not int or row['mode'] != 0o644
                or not isinstance(row['sha256'], str) or not re.fullmatch(r'[a-f0-9]{64}', row['sha256'])):
            raise ValueError('invalid native payload pin')
    return doc


def binary(data, fixture=False):
    if not data or len(data) > MAX_LIBRARY:
        raise ValueError('native library exceeds its size limit')
    if fixture:
        if data[:4] not in (b'\xcf\xfa\xed\xfe', b'\x7fELF'):
            raise ValueError('invalid host fixture library')
        return
    if len(data) < 64 or data[:6] != b'\x7fELF\x02\x01' or struct.unpack_from('<H', data, 16)[0] != 3 or struct.unpack_from('<H', data, 18)[0] != 183:
        raise ValueError('native library must be little-endian ARM64 ELF')
    # Parse the runtime program headers, not a potentially misleading section table.
    phoff=struct.unpack_from('<Q',data,32)[0];entsize,count=struct.unpack_from('<HH',data,54)
    if entsize!=56 or not 0<count<=256 or phoff+count*56>len(data):raise ValueError('invalid native ELF program table')
    headers=[struct.unpack_from('<IIQQQQQQ',data,phoff+i*56) for i in range(count)]
    for h in headers:
        if h[2]+h[5]>len(data) or h[5]>h[6]:raise ValueError('invalid native ELF segment')
        if h[0]==3 or (h[0]==0x6474e551 and h[1]&1):raise ValueError('executable/interpreter ELF is not a native library')
    dynamic=[h for h in headers if h[0]==2]
    if len(dynamic)!=1 or dynamic[0][5]%16:raise ValueError('native ELF lacks a unique dynamic segment')
    d=dynamic[0];tags={};needed=[];terminated=False
    for at in range(d[2],d[2]+d[5],16):
        tag,value=struct.unpack_from('<qQ',data,at)
        if tag==0:terminated=True;break
        if tag in (15,29,0x7ffffffd,0x7fffffff,0x6ffffefb,0x6ffffefc):raise ValueError('native library search/audit redirection is not permitted')
        if tag==1:needed.append(value)
        elif tag in (5,10):
            if tag in tags:raise ValueError('duplicate ELF string table')
            tags[tag]=value
    if not terminated or 5 not in tags or 10 not in tags:raise ValueError('invalid native ELF dynamic strings')
    table=None
    for h in headers:
        if h[0]==1 and h[3]<=tags[5] and tags[5]+tags[10]<=h[3]+h[5]:
            start=h[2]+tags[5]-h[3];table=data[start:start+tags[10]];break
    if table is None:raise ValueError('unmapped native ELF string table')
    allowed={'libc.so.6','libm.so.6','libdl.so.2','libpthread.so.0','libgcc_s.so.1','ld-linux-aarch64.so.1'}
    for offset in needed:
        if offset>=len(table):raise ValueError('invalid ELF dependency offset')
        end=table.find(b'\0',offset,offset+256)
        if end<0 or table[offset:end].decode('ascii') not in allowed:raise ValueError('unapproved native library dependency')


def archive_bytes(data, fixture=False):
    if len(data) > MAX_ARCHIVE: raise ValueError('native archive is oversized')
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as source:
        plain = source.read(MAX_ARCHIVE + 1)
    if len(plain) > MAX_ARCHIVE: raise ValueError('native expanded archive exceeds limit')
    entries = {}; modes = {}
    with tarfile.open(fileobj=io.BytesIO(plain), mode='r:') as archive:
        for row in archive:
            if (not row.isfile() or row.name in entries or len(entries) >= 5 or row.mode != 0o644
                    or row.size > MAX_LIBRARY or row.size <= 0):
                raise ValueError('invalid native archive member')
            entries[row.name] = archive.extractfile(row).read(); modes[row.name] = row.mode
    raw = entries.pop('manifest.json', None)
    if raw is None or len(raw) > 65536: raise ValueError('native manifest missing or oversized')
    doc = validate(decode(raw), fixture)
    if raw != canonical(doc) or set(entries) != {r['path'] for r in doc['files']}:
        raise ValueError('native archive differs from canonical manifest')
    for row in doc['files']:
        payload = entries[row['path']]
        if hashlib.sha256(payload).hexdigest() != row['sha256']: raise ValueError('native payload digest differs')
        binary(payload, fixture)
    return doc, entries


def pack(source, output, fixture=False):
    source = Path(source).resolve(strict=True)
    spec = decode((source / 'capability.json').read_bytes())
    if set(spec)-{'gui_model'} != {'id', 'version', 'kind', 'api', 'abi', 'slots', 'library', 'entry'}:
        raise ValueError('unsupported native source descriptor')
    if spec['kind'] != 'native-capability' or spec['api'] != API or type(spec['abi']) is not int or spec['abi'] != ABI:
        raise ValueError('unsupported native source API')
    package = identifier(spec['id']); version(spec['version']); name = library_name(spec['library'])
    path = source / 'build' / name
    if path.resolve(strict=True) != path or not path.is_file(): raise ValueError('indirect native build output')
    if path.stat().st_size > MAX_LIBRARY: raise ValueError('native library exceeds its size limit')
    payload = path.read_bytes(); binary(payload, fixture)
    member = f'{BASE}/{package}/{name}'
    doc = {'schema': 2, 'channel': 'host-fixture' if fixture else 'local-review', 'id': package,
           'kind': 'capability', 'version': spec['version'], 'protocol': 2, 'profile': PROFILE,
           'requires': {'foundation': '>=0.5.0,<0.6.0'},
           'sdk': {'api': API, 'abi': ABI, 'slots': spec['slots'], 'libraries': [name], 'profile': PROFILE},
           'files': [{'path': member, 'mode': 0o644, 'sha256': hashlib.sha256(payload).hexdigest()}]}
    if 'gui_model' in spec:
        doc['sdk']['gui_model']=spec['gui_model'];doc['requires']={'foundation':'>=0.5.1,<0.6.0'}
    validate(doc, fixture)
    with Path(output).open('xb') as raw, gzip.GzipFile(filename='', mode='wb', fileobj=raw, mtime=0) as zipped:
        with tarfile.open(fileobj=zipped, mode='w', format=tarfile.USTAR_FORMAT) as archive:
            for filename, body in sorted({'manifest.json': canonical(doc), member: payload}.items()):
                item = tarfile.TarInfo(filename); item.size = len(body); item.mode = 0o644
                archive.addfile(item, io.BytesIO(body))
    return doc


REGISTRY = 'data/local/a5-2x/native-capabilities.json'

def registry(data=None, fixture=False):
    """The native ledger never shares membership with the four-package state."""
    doc = decode(data) if data is not None else {'schema':1,'protocol':2,'profile':PROFILE,'packages':{}}
    if (not isinstance(doc,dict) or set(doc)!={'schema','protocol','profile','packages'} or
            type(doc['schema']) is not int or doc['schema']!=1 or doc['protocol']!=2 or
            doc['profile']!=PROFILE or not isinstance(doc['packages'],dict) or len(doc['packages'])>8):
        raise ValueError('invalid native capability ledger')
    for package,row in doc['packages'].items():
        identifier(package)
        if not isinstance(row,dict) or set(row)!={'manifest','archive_sha256','key_sha256'}:
            raise ValueError('invalid native capability record')
        validate(row['manifest'],fixture)
        if row['manifest']['id']!=package:raise ValueError('native ledger identity differs')
        for field in ('archive_sha256','key_sha256'):
            if not isinstance(row[field],str) or not re.fullmatch('[a-f0-9]{64}',row[field]):
                raise ValueError('invalid native ledger digest')
    return doc
