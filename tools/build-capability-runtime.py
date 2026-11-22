#!/usr/bin/env python3
"""Build the Foundation-owned SD2 policy wrapper, independently of four packages."""
import argparse
from pathlib import Path
import subprocess
ROOT=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--zig',default='zig');p.add_argument('--output',type=Path,required=True)
p.add_argument('--client',action='store_true',help='build Foundation forwarding library instead of policy')
p.add_argument('--host',action='store_true',help='host harness policy; not a camera binary')
a=p.parse_args()
if subprocess.check_output([a.zig,'version'],text=True).strip()!='0.16.0':raise SystemExit('Zig 0.16.0 required')
a.output.parent.mkdir(parents=True,exist_ok=True)
cmd=[a.zig,'cc','-O2','-g0','-Wl,--strip-debug','-shared','-fPIC','-Wall','-Wextra','-Werror']
if not a.host:cmd+=['-target','aarch64-linux-gnu','-mbranch-protection=standard']
source=ROOT/'foundation/runtime'/('capability_client.c' if a.client else 'capability_policy.c')
subprocess.run([*cmd,'-I',str(ROOT/'foundation/sdk/include'),str(source),*([str(ROOT/'foundation/runtime/capability_adapters.c')] if a.client else []),'-ldl','-pthread','-o',str(a.output)],check=True)
print(a.output)
