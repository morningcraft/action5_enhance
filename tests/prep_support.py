"""Offline fixtures shared by ``tests/test_prep_*.py``.

No hardware, no private backup directory, no USB access: a virtual Firehose
state machine and synthetic GPTs stand in for the camera, and generated
material files stand in for the user's four engineering materials.
"""
import hashlib
import json
from pathlib import Path
import struct
import sys
from types import SimpleNamespace
import zlib

REPO = Path(__file__).resolve().parents[1]
PREP = REPO / 'foundation/prep'
if str(PREP) not in sys.path:
    sys.path.insert(0, str(PREP))

import edl  # noqa: E402
import images  # noqa: E402
import prepare  # noqa: E402
import restore  # noqa: E402
import usb_devices  # noqa: E402
import bridge  # noqa: E402  (imports the modules above; never touches hardware)

SECTOR = edl.SECTOR
DEVICE_SERIAL = 'A1B2C3D4'
EDL_CID = '0437'
DEVINFO_FIRST = 239752
ABL_A_FIRST = 66566
ABL_B_FIRST = 190279
USERDATA_FIRST = 15214715
PROFILE = {'id': 'ac204-b4deabe-5.15.123-ab602', 'model': 'qcs8550_ac204',
           'kernel': '5.15.123-ab602', 'usb': {'vendorId': 0x2CA3, 'productId': 0x0025}}
MATERIAL_NAMES = ('devinfo_unlocked.bin', 'abl-factory.img', 'userdata.img',
                  'prog_ufs_firehose_sm8550.elf')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def make_gpt(entries):
    """Build one valid primary GPT read (header + table) for ``entries``."""
    count = 32
    table = bytearray(count * 128)
    for index, (name, first, sectors) in enumerate(entries):
        row = bytearray(128)
        row[0:16] = b'\x01' * 16
        struct.pack_into('<QQ', row, 32, first, first + sectors - 1)
        encoded = name.encode('utf-16le')
        row[56:56 + len(encoded)] = encoded
        table[index * 128:(index + 1) * 128] = row
    header = bytearray(SECTOR)
    header[0:8] = b'EFI PART'
    struct.pack_into('<II', header, 12, 92, 0)
    struct.pack_into('<QIII', header, 72, 2, count, 128, 0)
    struct.pack_into('<I', header, 88, zlib.crc32(bytes(table)))
    size = int.from_bytes(header[12:16], 'little')
    struct.pack_into('<I', header, 16,
                     zlib.crc32(bytes(header[0:16]) + bytes(4) + bytes(header[20:size])))
    return bytes(SECTOR) + bytes(header) + bytes(table)


def make_target(serial=DEVICE_SERIAL, cid=EDL_CID, location=''):
    return usb_devices.Target(product='QUSB_BULK_CID:%s_SN:%s' % (cid, serial),
                              serial=serial, location=location)


def make_inventory(mode, ordinary=None, edl=None):
    return {'mode': mode, 'ordinary': list(ordinary or []), 'edl': list(edl or [])}


class FakeUsbDevice:
    def __init__(self, vendor, product, name):
        self.idVendor = vendor
        self.idProduct = product
        self.iProduct = 1
        self.product_name = name


class FakeCdc:
    def __init__(self, product, connected=True):
        self.device = SimpleNamespace(product=product)
        self.connected = connected
        self.closed = 0

    def connect(self):
        return self.connected

    def close(self, reset=False):
        self.closed += 1


class FakeProtocol:
    def __init__(self, serial=int(DEVICE_SERIAL, 16), upload='firehose'):
        self.serial = serial
        self.upload = upload
        self.calls = 0
        self.version = 3

    def connect(self):
        self.calls += 1
        return {'mode': 'sahara', 'data': SimpleNamespace(version=self.version)}

    def cmd_info(self, version=None):
        return True

    def upload_loader(self, version=None):
        return self.upload


class VirtualDevice:
    """Minimal virtual Firehose device implementing the calls the tools make."""

    def __init__(self, userdata_sectors=8, devinfo=None, abl_a=None, abl_b=None,
                 userdata=None, fail_on=None):
        self.userdata_sectors = userdata_sectors
        self.userdata_extent = (0, USERDATA_FIRST, userdata_sectors)
        self.partitions = {
            (4, DEVINFO_FIRST): bytes(SECTOR) if devinfo is None else devinfo,
            (4, ABL_A_FIRST): b'A' * (SECTOR * 256) if abl_a is None else abl_a,
            (4, ABL_B_FIRST): b'B' * (SECTOR * 256) if abl_b is None else abl_b,
        }
        self.userdata = (b'U' * (SECTOR * userdata_sectors)
                         if userdata is None else userdata)
        self.gpts = {lun: make_gpt([]) for lun in range(6)}
        self.gpts[4] = make_gpt([('devinfo', DEVINFO_FIRST, 1),
                                 ('abl_a', ABL_A_FIRST, 256),
                                 ('abl_b', ABL_B_FIRST, 256)])
        self.gpts[0] = make_gpt([('userdata', USERDATA_FIRST, userdata_sectors)])
        self.writes = []
        self.reads = []
        self.resets = 0
        self.fail_on = fail_on
        self.reset_allowed = True

    def cmd_read(self, lun, first, count, filename, display=False):
        self.reads.append((lun, first, count))
        if first == 0 and count in (3, 5) and lun in self.gpts:
            data = self.gpts[lun].ljust(count * SECTOR, b'\x00')
        elif lun == 0 and first == USERDATA_FIRST:
            data = self.userdata
        else:
            data = self.partitions.get((lun, first))
        if data is None:
            raise RuntimeError('unexpected virtual read %r' % ((lun, first, count),))
        data = data[:count * SECTOR].ljust(count * SECTOR, b'\x00')
        Path(filename).write_bytes(data)
        return True

    def cmd_program(self, lun, first, count, filename):
        path = Path(filename)
        data = path.read_bytes()
        label = path.name
        self.writes.append((label, lun, first, sha(data)))
        if self.fail_on and self.fail_on in label:
            raise RuntimeError('injected program failure: ' + label)
        data = data[:count * SECTOR].ljust(count * SECTOR, b'\x00')
        if lun == 0 and first == USERDATA_FIRST:
            self.userdata = data
        else:
            self.partitions[(lun, first)] = data

    def reset(self):
        self.resets += 1
        self.reset_allowed = True
        return True


def session_for(device, target, cdc=None):
    """Wrap a virtual device as the single-session handle ``run_unlock`` expects."""
    handle = edl.SessionHandle(cdc or FakeCdc(target.product), device)
    handle.receipt = {'sahara': {'serial': target.serial, 'version': 3},
                      'configure': {'MaxPayloadSizeToTargetInBytes': str(edl.DEFAULT_PAYLOAD),
                                    'MemoryName': 'UFS'}}
    handle.uploaded = True
    return handle


def materials_fixture(root, userdata_sectors=8, loader=b'L' * 4096):
    """Write four generated materials plus a matching manifest and verify them."""
    contents = {
        'devinfo_unlocked.bin': b'U' * SECTOR,
        'abl-factory.img': b'F' * (SECTOR * 256),
        'userdata.img': b'D' * (SECTOR * userdata_sectors),
        'prog_ufs_firehose_sm8550.elf': loader,
    }
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    for name, data in contents.items():
        (root / name).write_bytes(data)
    manifest = {'schema': 1, 'model': 'qcs8550_ac204', 'baseline': 'offline-test',
                'materials': {
                    'devinfo_unlocked.bin': {
                        'sha256': sha(contents['devinfo_unlocked.bin']),
                        'bytes': SECTOR, 'partition': 'devinfo', 'sectors': 1},
                    'abl-factory.img': {
                        'sha256': sha(contents['abl-factory.img']),
                        'bytes': SECTOR * 256, 'partition': 'abl', 'sectors': 256},
                    'userdata.img': {
                        'sha256': sha(contents['userdata.img']),
                        'bytes': SECTOR * userdata_sectors, 'partition': 'userdata',
                        'sectors': userdata_sectors},
                    'prog_ufs_firehose_sm8550.elf': {
                        'sha256': sha(loader), 'bytes': len(loader), 'partition': None},
                }}
    return SimpleNamespace(directory=root, manifest=manifest, contents=contents,
                           materials=images.verify(root, manifest=manifest, include_userdata=True))


def copy_manifest(manifest, target):
    """Write a manifest dict to ``target`` as JSON and return the path."""
    target = Path(target)
    target.write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    return target


def build_prep_session(root, userdata_sectors=4, abl_a=None, abl_b=None, devinfo=None,
                       userdata=None, factory_sha=None, with_userdata=True,
                       with_geometry=True, twice=True, mode='engineering-preparation'):
    """Create a synthetic preparation session directory for restore tests."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    files = {
        'devinfo.bin': bytes(SECTOR) if devinfo is None else devinfo,
        'abl_a.bin': b'A' * (SECTOR * 256) if abl_a is None else abl_a,
        'abl_b.bin': b'B' * (SECTOR * 256) if abl_b is None else abl_b,
    }
    userdata = b'U' * (SECTOR * userdata_sectors) if userdata is None else userdata
    if with_userdata:
        files['userdata.bin'] = userdata
    firsts = {'devinfo.bin': DEVINFO_FIRST, 'abl_a.bin': ABL_A_FIRST,
              'abl_b.bin': ABL_B_FIRST, 'userdata.bin': USERDATA_FIRST}
    backup = {}
    for name, data in files.items():
        lun = 0 if name == 'userdata.bin' else 4
        backup[name] = {'bytes': len(data), 'sha256': sha(data), 'twice': twice,
                        'lun': lun, 'first': firsts[name],
                        'sectors': len(data) // SECTOR}
    receipt = {'schema': 2, 'mode': mode, 'serial': DEVICE_SERIAL, 'backup': backup}
    if factory_sha:
        receipt['materials'] = {'abl-factory.img': {
            'sha256': factory_sha, 'bytes': SECTOR * 256, 'partition': 'abl', 'sectors': 256}}
    if with_geometry:
        receipt['geometry'] = {
            'extents': {'devinfo': [4, DEVINFO_FIRST, 1],
                        'abl_a': [4, ABL_A_FIRST, 256],
                        'abl_b': [4, ABL_B_FIRST, 256]},
            'userdata': [0, USERDATA_FIRST, userdata_sectors]}
    for name, data in files.items():
        (root / name).write_bytes(data)
    (root / 'receipt.json').write_text(json.dumps(receipt, indent=2, sort_keys=True) + '\n')
    return SimpleNamespace(root=root, receipt=receipt, files=files,
                           factory_sha=factory_sha)


def write_state(root):
    """Create the state directory layout used by the bridge."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    return prepare.state_path(root)


def read_json_line(line):
    payload = json.loads(line)
    assert isinstance(payload, dict), payload
    return payload
