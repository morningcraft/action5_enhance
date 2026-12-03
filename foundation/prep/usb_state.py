"""Read-only host USB state for the Workbench preparation flow.

This is intentionally a classifier, not a transport: it does not open USB,
reset a device, or invoke an EDL client.  The small ``runner`` seam keeps all
host observations injectable for offline tests.
"""
import plistlib
import re
import shutil
import subprocess
import sys

import usb_devices

EDL_IDS = (0x05C6, 0x9008)
QDL_IDS = (0x05C6, 0x900E)


def _run(runner, command, timeout):
    """Normalize the injected runner to ``(returncode, text)``."""
    value = runner(command, timeout=timeout)
    if isinstance(value, tuple) and len(value) == 2:
        return value[0], value[1] or ''
    return 0, value or ''


def _host_runner(command, timeout):
    """Run only tools exposed by PATH; tests can remove PATH to forbid probes."""
    if not shutil.which(command[0].rsplit('/', 1)[-1]):
        return 127, ''
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return 127, ''
    return completed.returncode, (completed.stdout or '') + (completed.stderr or '')


def _location(value):
    if isinstance(value, int):
        return '%08X' % value
    return str(value) if value is not None else None


def _plist_devices(raw):
    try:
        source = raw.encode('utf-8', 'surrogateescape') if isinstance(raw, str) else raw
        tree = plistlib.loads(source)
    except (TypeError, ValueError, plistlib.InvalidFileException):
        return None
    rows = []

    def walk(value):
        if isinstance(value, dict):
            vendor, product = value.get('idVendor'), value.get('idProduct')
            if isinstance(vendor, int) and isinstance(product, int):
                row = {'vid': vendor, 'pid': product,
                       'name': value.get('USB Product Name') or value.get('IORegistryEntryName') or ''}
                serial = value.get('USB Serial Number')
                if serial:
                    row['serial'] = str(serial)
                location = _location(value.get('locationID'))
                if location:
                    row['location'] = location
                rows.append(row)
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)
    walk(tree)
    return rows


def _text_devices(raw):
    rows, current = [], None
    for line in (raw or '').splitlines():
        name = re.search(r'\+\-o\s+([^\s@]+)(?:@([0-9A-Fa-f]+))?', line)
        if name:
            current = {'name': name.group(1), 'vid': None, 'pid': None}
            if name.group(2):
                current['location'] = name.group(2).upper()
            rows.append(current)
            continue
        if current is None:
            continue
        vendor = re.search(r'"idVendor"\s*=\s*(0x[0-9A-Fa-f]+|\d+)', line)
        product = re.search(r'"idProduct"\s*=\s*(0x[0-9A-Fa-f]+|\d+)', line)
        label = re.search(r'"USB Product Name"\s*=\s*"([^"]*)"', line)
        serial = re.search(r'"USB Serial Number"\s*=\s*"([^"]*)"', line)
        if vendor:
            current['vid'] = int(vendor.group(1), 0)
        if product:
            current['pid'] = int(product.group(1), 0)
        if label:
            current['name'] = label.group(1)
        if serial:
            current['serial'] = serial.group(1)
    return [row for row in rows if row['vid'] is not None and row['pid'] is not None]


def _records(devices, ordinary_ids):
    ordinary, edl, qdl = [], [], []
    for item in devices:
        parsed = usb_devices.parse_product(item.get('vid'), item.get('pid'),
                                           item.get('name') or '', ordinary_ids)
        row = {key: item[key] for key in ('serial', 'location') if item.get(key) is not None}
        # macOS commonly reports a placeholder USB serial.  The Action/QUSB
        # product descriptor carries the actual physical-camera identity, so
        # it wins whenever present.  EDL also requires its CID for targeting.
        if parsed and parsed.get('serial'):
            row['serial'] = parsed['serial']
        if parsed and parsed.get('cid'):
            row['cid'] = parsed['cid']
        if (item.get('vid'), item.get('pid')) == ordinary_ids:
            ordinary.append(row)
        elif (item.get('vid'), item.get('pid')) == EDL_IDS:
            edl.append(row)
        elif (item.get('vid'), item.get('pid')) == QDL_IDS:
            qdl.append(row)
    total = len(ordinary) + len(edl) + len(qdl)
    mode = 'multiple' if total > 1 else ('ordinary' if ordinary else ('edl' if edl else ('qdl' if qdl else 'none')))
    return {'mode': mode, 'ordinary': ordinary, 'edl': edl, 'qdl': qdl, 'devices': devices}


def inventory(profile=None, platform=None, runner=None):
    """Return recognized camera modes plus all visible USB host-device rows.

    macOS uses IORegistry's plist form first because it preserves physical
    topology.  Parsing falls back to IORegistry text.  Other hosts use the
    existing optional PyUSB discovery path.
    """
    profile = profile or usb_devices.load_profile()
    ordinary_ids = usb_devices.ordinary_ids(profile)
    platform = platform or sys.platform
    if platform == 'darwin':
        if runner is None:
            runner = _host_runner
        plist_command = ['/usr/sbin/ioreg', '-a', '-p', 'IOUSB', '-r', '-c', 'IOUSBHostDevice', '-d', '1']
        code, raw = _run(runner, plist_command, 5)
        devices = _plist_devices(raw) if code == 0 else None
        if devices is None:
            text_command = ['/usr/sbin/ioreg', '-p', 'IOUSB', '-r', '-c', 'IOUSBHostDevice', '-d', '1']
            _, raw = _run(runner, text_command, 5)
            devices = _text_devices(raw)
        return _records(devices, ordinary_ids)

    discovered = usb_devices.discover(ids=ordinary_ids)
    devices = []
    for kind in ('ordinary', 'edl'):
        for record in discovered.get(kind, []):
            vendor, product = ordinary_ids if kind == 'ordinary' else EDL_IDS
            item = {'vid': vendor, 'pid': product, 'name': kind}
            item.update({key: value for key, value in record.items() if value is not None})
            devices.append(item)
    return _records(devices, ordinary_ids)


def _adb_rows(text, model):
    rows = []
    for line in (text or '').splitlines():
        parts = line.split()
        if len(parts) < 2 or parts[1] != 'device':
            continue
        if model and ('product:' + model) not in parts:
            continue
        rows.append(parts[0])
    return rows


def _fastboot_rows(text):
    return [parts[0] for line in (text or '').splitlines()
            if len(parts := line.split()) >= 2 and parts[1] == 'fastboot']


def _auth_hint(auth_log):
    lowered = (auth_log or '').lower()
    if any(word in lowered for word in ('usb', 'accessory', 'author', 'denied')):
        return '日志显示 USB/配件授权相关记录；请查看 macOS 弹窗并点“允许”。'
    return None


def status(profile=None, serial=None, inventory=None, adb_text=None, fastboot_text=None,
           auth_log=None, runner=None, platform=None):
    """Classify one observed host state without performing a device action.

    Passing any fixture observation suppresses probing of every omitted source;
    this makes fixture calls incapable of accidentally inspecting a host.
    """
    supplied = any(value is not None for value in
                   (inventory, adb_text, fastboot_text, auth_log))
    profile = profile or usb_devices.load_profile()
    platform = platform or sys.platform
    model = profile.get('model')
    runner = runner or _host_runner
    if inventory is None:
        inventory = {'mode': 'none', 'ordinary': [], 'edl': [], 'qdl': [], 'devices': []} if supplied else globals()['inventory'](profile, platform, runner)
    if adb_text is None:
        adb_text = '' if supplied else _run(runner, ['adb', 'devices', '-l'], 5)[1]
    if fastboot_text is None:
        fastboot_text = '' if supplied else _run(runner, ['fastboot', 'devices'], 5)[1]
    if auth_log is None and not supplied and platform == 'darwin':
        auth_log = _run(runner, ['/usr/bin/log', 'show', '--last', '2m', '--style', 'compact',
                                 '--predicate', '(process == "tccd" OR process == "usbmuxd")'], 8)[1]

    ordinary = inventory.get('ordinary') or []
    edl = inventory.get('edl') or []
    qdl = inventory.get('qdl') or []
    devices = inventory.get('devices') or []
    adb = _adb_rows(adb_text, model)
    fastboot = _fastboot_rows(fastboot_text)
    hints = []
    auth = _auth_hint(auth_log)
    if auth:
        hints.append(auth)
    exact_ordinary = (len(ordinary) == 1 and (not serial or
                      str(ordinary[0].get('serial') or '').upper() == serial.upper()))
    ambiguous = inventory.get('mode') == 'multiple' or sum(map(len, (ordinary, edl, qdl))) > 1
    if ambiguous:
        state, message = 'usb-other', '检测到多个目标 USB 状态；请只保留需要操作的一台相机。'
    elif qdl:
        state, message = 'qdl-900e', 'Qualcomm 900e/QDL 中间态；不是 EDL 或正常相机。请断电后长按电源 10–20 秒。'
        hints.append('不要把 900e 当作 EDL，也不要执行 fastboot/ADB 操作。')
    elif edl:
        state, message = 'edl-9008', 'Qualcomm 9008 EDL 已枚举；可由设备验收方继续准备。'
    elif exact_ordinary and len(adb) == 1:
        state, message = 'adb-ready', '目标相机的 ADB 已就绪。'
    elif fastboot and not ordinary:
        state, message = 'fastboot-ready', 'fastboot 已就绪；本 Root 流程不使用 fastboot。'
    elif ordinary:
        state, message = 'dji-normal-no-adb', 'DJI 普通 USB 已枚举，但目标相机 ADB 未就绪。'
        hints.append('检查 macOS USB 授权弹窗，重新插拔数据线或更换数据口。')
    elif devices:
        state, message = 'usb-other', '发现非目标 USB 设备；未把它当作相机。'
    else:
        state, message = 'absent', '未发现目标 USB；检查数据线、端口、相机开机状态和授权。'
    return {'state': state, 'message': message, 'hints': hints,
            'authorization_hint': auth, 'mode': inventory.get('mode', 'none'),
            'adb_count': len(adb), 'fastboot_count': len(fastboot),
            'ordinary_count': len(ordinary), 'edl_count': len(edl), 'qdl_count': len(qdl)}
