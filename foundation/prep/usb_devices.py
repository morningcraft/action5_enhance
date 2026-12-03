"""Host-side camera discovery for ordinary USB and Qualcomm 9008/EDL modes.

Preparation needs to know two things before it touches a device: exactly one
supported Action 5 Pro is attached, and which USB mode it is in.  Enumeration
uses libusb through PyUSB (one code path for macOS and Windows); on macOS the
IORegistry enriches each record with the USB topology location that a 9008
session pins itself to.  Nothing in this module opens, resets or writes a
device.

The module is named ``usb_devices`` instead of ``usb`` on purpose: the prep
directory is put on ``sys.path`` by the bridge, and a module called ``usb``
would shadow the real PyUSB package that this file imports lazily.

PyUSB is an optional host dependency: importing this module never imports
``usb``, and discovery raises :class:`UsbDependencyError` with an install hint
instead of a bare ImportError.
"""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from dataclasses import dataclass

REPO = Path(__file__).resolve().parents[2]
PROFILE_PATH = REPO / 'foundation/runtime/profile.json'

# Qualcomm Sahara/EDL enumerates on the standard Qualcomm vendor/product pair.
EDL_IDS = (0x05C6, 0x9008)
# Action 5 Pro normal USB mode; the firmware profile overrides this.
DEFAULT_ORDINARY_IDS = (0x2CA3, 0x0025)

EDL_PRODUCT = re.compile(r'^QUSB_BULK_CID:([0-9A-F]{4})_SN:([0-9A-F]{8})$', re.I)
ORDINARY_PRODUCT = re.compile(r'^OsmoAction5pro(?:_SN:([0-9A-F]{8}))?$', re.I)
IOREG_EDL = re.compile(r'QUSB_BULK_CID:([0-9A-F]{4})_SN:([0-9A-F]{8})@([0-9A-F]{8})', re.I)
IOREG_ORDINARY = re.compile(r'OsmoAction5pro_SN:([0-9A-F]{8})@([0-9A-F]{8})', re.I)
PYUSB_HINT = ('PyUSB is not available for this interpreter: pip install pyusb, '
              'or point A5_EDL_PYTHON at an interpreter that already has it')


class UsbError(RuntimeError):
    """A device inventory or identity rule was violated."""


class UsbDependencyError(UsbError):
    """An optional host dependency (PyUSB) is missing."""


@dataclass(frozen=True)
class Target:
    """One exact 9008 device that a single session is allowed to touch."""
    product: str
    serial: str
    location: str = ''

    def as_dict(self):
        return {'product': self.product, 'serial': self.serial, 'location': self.location}


def load_profile(path=None):
    """Read the firmware profile that pins the model and normal USB IDs."""
    override = str(path) if path else os.environ.get('A5_PREP_PROFILE')
    target = Path(override) if override else PROFILE_PATH
    try:
        data = json.loads(target.read_bytes())
    except FileNotFoundError as error:
        raise UsbError('firmware profile not found: ' + str(target)) from error
    except (OSError, ValueError) as error:
        raise UsbError('firmware profile is not readable JSON: ' + str(target)) from error
    if not isinstance(data, dict) or not data.get('id') or not data.get('model'):
        raise UsbError('firmware profile must define id and model: ' + str(target))
    identifiers = data.get('usb') or {}
    if not isinstance(identifiers.get('vendorId'), int) or not isinstance(identifiers.get('productId'), int):
        raise UsbError('firmware profile must define integer usb.vendorId/usb.productId: ' + str(target))
    return data


def ordinary_ids(profile=None):
    """Normal-mode (vendor, product) from the profile, falling back to the model constant."""
    identifiers = (profile or {}).get('usb') or {}
    vendor = identifiers.get('vendorId', DEFAULT_ORDINARY_IDS[0])
    product = identifiers.get('productId', DEFAULT_ORDINARY_IDS[1])
    return int(vendor), int(product)


def _load_pyusb():
    try:
        import usb.core  # noqa: F401  (import fails when PyUSB is missing)
        import usb.util  # noqa: F401
    except ImportError as error:
        raise UsbDependencyError(PYUSB_HINT) from error
    return sys.modules['usb']


def _string(device, index):
    if not index:
        return ''
    try:
        from usb.util import get_string
        return get_string(device, index) or ''
    except Exception:  # noqa: BLE001 - a descriptor may be unreadable; the mode still counts
        return ''


def parse_product(vendor, product, name, ids=None):
    """Classify one (idVendor, idProduct, product string) tuple.

    Returns ``None`` for unrelated devices, so a hub or a phone never looks like
    a camera.  A matching ID with an unparsable descriptor still reports its
    mode, with ``serial``/``cid`` as ``None``; callers must then refuse to act.
    """
    ordinary = tuple(ids or DEFAULT_ORDINARY_IDS)
    if (vendor, product) == EDL_IDS:
        match = EDL_PRODUCT.match(name or '')
        return {'kind': 'edl',
                'cid': match.group(1).upper() if match else None,
                'serial': match.group(2).upper() if match else None}
    if (vendor, product) == ordinary:
        match = ORDINARY_PRODUCT.match(name or '')
        return {'kind': 'ordinary',
                'serial': match.group(1).upper() if match and match.group(1) else None}
    return None


def discover(devices=None, ids=None):
    """Return the camera inventory from PyUSB, or from an injected device list."""
    if devices is None:
        usb = _load_pyusb()
        devices = list(usb.core.find(find_all=True))
    ordinary, edl = [], []
    for device in devices:
        entry = parse_product(device.idVendor, device.idProduct,
                              _string(device, device.iProduct), ids)
        if entry is None:
            continue
        record = {'serial': entry.get('serial')}
        if entry['kind'] == 'edl':
            record['cid'] = entry.get('cid')
            edl.append(record)
        else:
            ordinary.append(record)
    total = len(ordinary) + len(edl)
    mode = 'multiple' if total > 1 else ('edl' if edl else ('ordinary' if ordinary else 'none'))
    return {'mode': mode, 'ordinary': ordinary, 'edl': edl}


def ioreg_targets(platform=None):
    """macOS-only enrichment: USB topology location per camera."""
    if (platform or sys.platform) != 'darwin':
        return {'ordinary': [], 'edl': []}
    try:
        raw = subprocess.check_output(['/usr/sbin/ioreg', '-p', 'IOUSB', '-w0'],
                                      text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return {'ordinary': [], 'edl': []}
    ordinary, edl = [], []
    for line in raw.splitlines():
        match = IOREG_EDL.search(line)
        if match:
            edl.append({'cid': match.group(1).upper(), 'serial': match.group(2).upper(),
                        'location': match.group(3)})
            continue
        match = IOREG_ORDINARY.search(line)
        if match:
            ordinary.append({'serial': match.group(1).upper(), 'location': match.group(2)})
    return {'ordinary': ordinary, 'edl': edl}


def discover_with_location(platform=None, ids=None, devices=None):
    """PyUSB inventory plus macOS location strings when the platform has them."""
    result = discover(devices, ids)
    extra = ioreg_targets(platform)
    for record in result['edl']:
        for row in extra['edl']:
            if row['serial'] == record['serial']:
                record['location'] = row['location']
    for record in result['ordinary']:
        for row in extra['ordinary']:
            if row['serial'] == record['serial']:
                record['location'] = row['location']
    result['location_source'] = 'ioreg' if extra['edl'] or extra['ordinary'] else 'pyusb'
    return result


def require_edl(serial, inventory=None, ids=None):
    """Return the single 9008 record for ``serial``, or raise with a clear reason."""
    inventory = inventory or discover_with_location(ids=ids)
    if inventory['mode'] == 'multiple':
        raise UsbError('multiple matching USB devices are attached; keep only the target camera')
    if inventory['mode'] != 'edl':
        raise UsbError('no 9008/EDL device detected; check the deep-flash cable and the battery')
    records = inventory['edl']
    if len(records) != 1 or (serial and records[0].get('serial') != serial.upper()):
        raise UsbError('the 9008 device identity does not match the expected camera serial')
    return records[0]


def parse_adb_devices(output, model):
    """Pick engineering Root ADB targets for one exact product from ``adb devices -l``."""
    if not model:
        raise UsbError('an ADB product model is required to select the camera')
    rows = []
    for line in (output or '').splitlines()[1:]:
        words = line.split()
        if len(words) < 2 or words[1] != 'device' or f'product:{model}' not in words:
            continue
        transport = next((word.split(':', 1)[1] for word in words
                          if word.startswith('transport_id:')), None)
        usb = next((word.split(':', 1)[1] for word in words if word.startswith('usb:')), None)
        if transport and usb:
            rows.append({'serial': words[0], 'transport': transport, 'usb': usb})
    return rows


def _usb_location_matches(usb, expected):
    values = {str(expected), str(expected).lower()}
    try:
        numeric = int(str(expected), 16)
        values.add(str(numeric))
    except ValueError:
        pass
    return usb in values or (usb.endswith('X') and usb[:-1] in values)


def require_root_adb(adb_output, model, expected_usb=None):
    """Return the single Root ADB target for the profile model, or ``None``.

    After an engineering reboot adb may omit the ``product:`` field even though
    the selected camera's USB location is unchanged.  When a location is
    supplied, fall back to that exact location rather than treating a healthy
    Root camera as absent.
    """
    rows = parse_adb_devices(adb_output, model)
    if not rows and expected_usb:
        for line in (adb_output or '').splitlines()[1:]:
            words = line.split()
            if len(words) < 2 or words[1] != 'device':
                continue
            usb = next((word.split(':', 1)[1] for word in words if word.startswith('usb:')), None)
            transport = next((word.split(':', 1)[1] for word in words
                              if word.startswith('transport_id:')), None)
            if usb and expected_usb and _usb_location_matches(usb, expected_usb) and transport:
                rows.append({'serial': words[0], 'transport': transport, 'usb': usb})
    if len(rows) > 1:
        raise UsbError('multiple prepared cameras are attached; keep only one')
    return rows[0] if rows else None


def target_from_record(record):
    """Turn a discovered 9008 record into the exact target a session may open."""
    serial = (record or {}).get('serial')
    if not serial:
        raise UsbError('the 9008 device did not report a serial; reconnect it and retry')
    cid = record.get('cid')
    if not cid:
        raise UsbError('the 9008 device did not expose a CID in its USB product string; reconnect it')
    return Target(product=f'QUSB_BULK_CID:{cid}_SN:{serial}',
                  serial=serial, location=record.get('location') or '')


def dependency_status():
    """Report optional-dependency availability without importing them at module load."""
    try:
        _load_pyusb()
    except UsbDependencyError as error:
        return {'pyusb': False, 'error': str(error)}
    return {'pyusb': True, 'error': None}


def main():
    import argparse
    parser = argparse.ArgumentParser(description='Inspect Action 5 Pro USB mode and identity.')
    parser.add_argument('--profile', type=Path)
    parser.add_argument('--json', action='store_true', help='accepted for symmetry; output is JSON')
    args = parser.parse_args()
    try:
        profile = load_profile(args.profile)
        payload = discover_with_location(ids=ordinary_ids(profile))
        payload['profile'] = {'id': profile['id'], 'model': profile['model']}
    except UsbError as error:
        payload = {'error': str(error)}
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    return 0 if 'error' not in payload else 1


if __name__ == '__main__':
    sys.exit(main())
