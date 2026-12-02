"""Device-side package action for a previously verified rooted camera."""
import json
import os
from pathlib import Path
import re

import device_services as services
from camera_lifecycle import CameraDevice
from file_transaction import File, durable_write
from lifecycle import read_state

BASE = Path('/data/local/a5-workbench-protocol2')


def execute(stage, request):
    device = CameraDevice(stage, services, journals=BASE / 'journal')
    device.verify_profile()
    action = request['action']
    if action == 'engineering':
        return {'enabled': device.engineering(request.get('enabled'))}
    if action == 'rollback-plan':
        return device.rollback_plan(request['packages'])
    if action == 'recover':
        with device.writable():
            return device.recover()
    with device.writable():
        if action == 'install':
            return device.change(install=sorted(stage.glob('*.tar.gz')), expected_versions=request['expected'])
        if action == 'rollback':
            return device.change(rollback=request['packages'], expected_versions=request['expected'],
                                 expected_history=request.get('history'))
        if action == 'uninstall':
            return device.change(remove=request['packages'], expected_versions=request['expected'])
    raise ValueError('unknown package operation')


def main():
    stage = Path(__file__).resolve().parent
    if os.geteuid() != 0 or stage.parent != BASE or not re.fullmatch(r'run-[a-f0-9]{16}', stage.name):
        raise SystemExit('invalid workbench lifecycle stage')
    services.private_directory(BASE)
    services.private_directory(stage)
    try:
        request = json.loads((stage/'request.json').read_bytes())
        result = {'ok': True, 'result': execute(stage, request)}
    except Exception as error:
        result = {'ok': False, 'error': str(error)}
    durable_write(stage/'receipt.json', File((json.dumps(result, sort_keys=True)+'\n').encode(),0o600))


if __name__ == '__main__':
    main()
