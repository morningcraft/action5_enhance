#!/usr/bin/env python3
"""Compare rebuilt camera packages against the verified baseline."""
import argparse
import hashlib
import json
from pathlib import Path

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('baseline',type=Path)
parser.add_argument('packages',type=Path)
args=parser.parse_args()
expected=json.loads(args.baseline.read_bytes())
actual=json.loads((args.packages/'build.json').read_bytes())
if actual!=expected:
    raise SystemExit('Build metadata differs from the verified baseline')
for name,sha in expected['artifacts'].items():
    path=args.packages/name
    if hashlib.sha256(path.read_bytes()).hexdigest()!=sha:
        raise SystemExit('Payload differs: '+name)
print('All four camera packages match the verified baseline')
