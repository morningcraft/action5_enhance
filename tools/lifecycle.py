#!/usr/bin/env python3
"""Operate on an explicitly isolated, synthetic device root."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'foundation/host'))
from lifecycle import FixtureDevice, create_fixture, read_state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fixture', type=Path, required=True)
    operations = parser.add_subparsers(dest='operation', required=True)
    for name in ('init', 'boot', 'recover', 'status'):
        operations.add_parser(name)
    operations.add_parser('install').add_argument('archives', nargs='+')
    operations.add_parser('uninstall').add_argument('packages', nargs='+')
    args = parser.parse_args()
    if args.operation == 'init':
        create_fixture(args.fixture)
        result = {'fixture': True}
    else:
        device = FixtureDevice(args.fixture)
        if args.operation == 'install':
            result = device.change(install=args.archives)
        elif args.operation == 'uninstall':
            result = device.change(remove=args.packages)
        elif args.operation == 'recover':
            result = device.recover()
        elif args.operation == 'boot':
            result = device.boot(read_state(device.root))
        else:
            result = {'packages': read_state(device.root), 'pending': device.pending.exists()}
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError) as error:
        raise SystemExit(str(error))
