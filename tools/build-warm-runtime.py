#!/usr/bin/env python3
"""Compile the installer-owned ARM64 GUI startup shim."""
import argparse
from pathlib import Path
import subprocess

ROOT=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--zig',default='zig')
parser.add_argument('--output',type=Path,default=ROOT/'workbench/runtime/liba5_warm_reload.so')
args=parser.parse_args()
if subprocess.check_output([args.zig,'version'],text=True).strip()!='0.16.0':
    raise SystemExit('Use the verified Zig 0.16.0 toolchain')
args.output.parent.mkdir(parents=True,exist_ok=True)
subprocess.run([args.zig,'cc','-target','aarch64-linux-gnu','-O2','-g0','-shared','-fPIC',
                '-Wl,--strip-debug','-mbranch-protection=standard','-fvisibility=hidden','-Wall','-Wextra','-Werror',
                str(ROOT/'workbench/runtime/warm_bootmode.c'),'-ldl','-o',str(args.output)],check=True)
print(args.output)
