"""Develop, verify, exercise and remove a small SDK capability in a fixture."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import unittest

import test_lifecycle as common

sys.path.insert(0,str(common.REPO/"foundation/sdk"))
from manifest import load, namespace, pack
from sdk_device import SDKDevice
from packages import PROFILE, STATE


class SDKTests(unittest.TestCase):
    def setUp(self):
        common.PackageLifecycle.setUp(self)
        optional=[common.DIST/f"a5-{name}-{version}-{PROFILE}.tar.gz" for name,version in
                  (("photo-enhance","0.4.1"),("devtools-ui","0.4.0"))]
        self.device.change(install=[*common.PACKAGES,*optional])
        self.before=(self.root/STATE).read_bytes()
        self.before_boot=(self.root/"run/a5-2x/foundation-status.json").read_bytes()
        self.archive=self.folder/"example.tar.gz"
        self.sdk=SDKDevice(self.root,self.root/".sdk-journal")

    def tool(self,*args,success=True):
        process=subprocess.run([sys.executable,"-B",str(common.REPO/"tools/a5ext"),*map(str,args)],
                               capture_output=True,text=True,timeout=20)
        self.assertEqual(process.returncode==0,success,process.stderr)
        return json.loads(process.stdout) if success else process.stderr

    def test_developer_loop_with_signed_archive(self):
        example=common.REPO/"examples/example-health"
        version=self.tool("pack",example,"--output",self.archive)
        self.assertEqual(version["id"],"example-health")
        second=self.folder/"second.tar.gz"
        pack(example,second)
        self.assertEqual(hashlib.sha256(self.archive.read_bytes()).digest(),
                         hashlib.sha256(second.read_bytes()).digest())
        private=self.folder/"private.pem"
        public=self.folder/"public.pem"
        signature=self.folder/"example.sig"
        subprocess.run(["node","-e",
          "const c=require('node:crypto'),f=require('node:fs');const k=c.generateKeyPairSync('ed25519');"
          "f.writeFileSync(process.argv[1],k.privateKey.export({type:'pkcs8',format:'pem'}),{mode:0o600});"
          "f.writeFileSync(process.argv[2],k.publicKey.export({type:'spki',format:'pem'}))",
          str(private),str(public)],check=True)
        self.tool("sign",self.archive,"--private-key",private,"--output",signature)
        approvals=("--public-key",public,"--signature",signature)
        self.assertTrue(self.tool("verify",self.archive,*approvals)["verified"])
        plan=self.tool("plan",self.archive,*approvals)
        self.assertFalse(plan["service_restart"])
        self.assertFalse(plan["entry_runs_during_install"])
        candidate=self.tool("import-test",self.archive,*approvals,"--fixture",self.root)
        self.assertTrue(candidate["baseline_unchanged"] and candidate["health"]["ready"])
        self.assertEqual(len(candidate["health"]["packages"]),4)
        self.assertEqual(self.sdk.status("example-health")["installed"],None)
        self.assertEqual((self.root/STATE).read_bytes(),self.before)
        self.assertEqual((self.root/"run/a5-2x/foundation-status.json").read_bytes(),self.before_boot)
        self.assertFalse((self.root/namespace("example-health")/"main.py").exists())
        broken=self.folder/"broken.sig"
        broken.write_bytes(bytes(64))
        self.assertIn("verification failed",self.tool("verify",self.archive,
          "--public-key",public,"--signature",broken,success=False))

    def test_interrupted_install_restores_owned_scope(self):
        pack(common.REPO/"examples/example-health",self.archive)
        snippet=("import os,sys; sys.path[:0]=sys.argv[1:3]; from pathlib import Path;"
                 "from sdk_device import SDKDevice;r=Path(sys.argv[3]);"
                 "SDKDevice(r,r/'.sdk-journal').change('example-health',sys.argv[4],after_write=lambda _:os._exit(83))")
        crash=subprocess.run([sys.executable,"-B","-c",snippet,
            str(common.REPO/"foundation/sdk"),str(common.REPO/"foundation/host"),
            str(self.root),str(self.archive)],check=False)
        self.assertEqual(crash.returncode,83)
        self.assertTrue(self.sdk.status("example-health")["pending"])
        self.assertEqual(self.sdk.recover("example-health")["phase"],"rolled-back")
        self.assertEqual(self.sdk.status("example-health")["installed"],None)
        self.assertEqual((self.root/STATE).read_bytes(),self.before)
