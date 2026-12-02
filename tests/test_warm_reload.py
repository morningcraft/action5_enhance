"""Validate process-bound warm admission and stock cold-boot behavior."""
import ctypes
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_lifecycle import REPO
sys.path.insert(0,str(REPO/'foundation/host'))
from warm_reload import WarmReload
from file_transaction import File,durable_write


class WarmReloadTests(unittest.TestCase):
    def test_cold_charger_boot_and_unrelated_processes_retain_native_mode(self):
        import subprocess
        with tempfile.TemporaryDirectory() as folder:
            dylib=Path(folder)/'policy.dylib'
            subprocess.run([os.environ.get('A5_ZIG','zig'),'cc','-shared','-fPIC',
                            str(REPO/'workbench/runtime/warm_bootmode.c'),'-o',str(dylib)],check=True)
            code=ctypes.CDLL(str(dylib))
            admit=code.a5_warm_admit
            u=ctypes.c_uint64
            admit.argtypes=[ctypes.c_char_p]*4+[u,u,ctypes.c_uint,ctypes.c_uint,u,u,ctypes.c_uint,ctypes.c_uint]
            admit.restype=ctypes.c_int
            mode=code.a5_warm_mode
            mode.argtypes=[ctypes.c_int,ctypes.c_int,u,u]
            baseline=[b'boot-a',b'boot-a',b'a'*32,b'a'*32,20_000_000_000,1_000_000_000,145,145,100,100,0,0]
            self.assertEqual(admit(*baseline),1)
            for index,value in ((1,b'boot-b'),(3,b'b'*32),(4,1_000_000_000),
                                (4,30_000_000_000),(7,146),(9,101),(11,1)):
                values=list(baseline);values[index]=value
                self.assertEqual(admit(*values),0,values)
            scoped=code.a5_warm_read_allowed
            scoped.argtypes=[ctypes.c_int,u,u,ctypes.c_char_p,ctypes.c_size_t,ctypes.c_size_t]
            node=b'/sys/devices/platform/soc/soc:bootmode/bootmode'
            self.assertEqual(scoped(1,20,1,node,1100,1000),1)
            for allowed,deadline,now,path,caller in ((0,20,1,node,1100),(1,20,20,node,1100),
                    (1,20,1,b'/tmp/bootmode',1100),(1,20,1,node,1476),(1,20,1,node,1000)):
                self.assertEqual(scoped(allowed,deadline,now,path,caller,1000),0)
            for raw in (-1,0,1,2,3,8,9,99):
                self.assertEqual(mode(raw,0,20,1),raw) # real cold/charger boot
                self.assertEqual(mode(raw,1,20,20),raw) # expired lease
                self.assertEqual(mode(raw,1,20,1),0 if raw in (1,8) else raw)

    def test_transient_overrides_are_ownership_checked_and_removed(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder).resolve();stage=root/'stage';stage.mkdir()
            for name in ('warm_launch.py','liba5_warm_reload.so'):
                (stage/name).write_bytes(b'explicit test payload')
            class Service:
                class native:
                    @staticmethod
                    def current_boot_id():return 'fixture-boot'
                calls=[]
                def command(self,*args):
                    self.calls.append(args)
                    if args[:2]==('systemctl','show'):
                        data=next((root/'system').rglob('99-a5-warm-reload.conf')).read_text()
                        command=data.split('ExecStart=')[-1].strip()
                        return '{ path=/usr/bin/python3 ; argv[]='+command+' ; }'
                    return '' 
            service=Service()
            with patch('warm_reload.ROOT',root/'runtime'),patch('warm_reload.SYSTEM',root/'system'):
                manager=WarmReload(stage,service)
                manager.prepared_ns=100
                with patch('warm_reload.boot_ns',return_value=200):
                    manager.start()
                self.assertEqual(len(manager.overrides),1)
                for path in manager.overrides:self.assertTrue(path.is_file())
                for role in (0,1):
                    durable_write(manager.folder/f'gui-{role}.ack',File(f'{12+role} 15 1 0\n'.encode(),0o600))
                manager.verify({'dji_gui_on_disp0':[('12','15')],'dji_gui_on_disp1':[('13','15')]})
                with self.assertRaisesRegex(RuntimeError,'current generation'):
                    manager.verify({'dji_gui_on_disp0':[('100','15')],'dji_gui_on_disp1':[('13','15')]})
                paths=list(manager.overrides)
                manager.close()
                self.assertFalse(any(path.exists() for path in paths))
                self.assertFalse((manager.folder/'intent.json').exists())

    def test_expired_launcher_retains_original_runtime_and_no_warm_environment(self):
        import importlib.util
        spec=importlib.util.spec_from_file_location('warm_launch',REPO/'workbench/runtime/warm_launch.py')
        launch=importlib.util.module_from_spec(spec);spec.loader.exec_module(launch)
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder).resolve();run=root/'run';run.mkdir()
            with (patch.object(launch,'RUN',run),patch.object(launch.os,'execve') as execute,
                    patch.object(launch,'arm',side_effect=ValueError('expired')),
                    patch.object(sys,'argv',['warm_launch.py','gui']),
                    patch.dict(os.environ,{'A5_WARM_GUI_TOKEN':'stale','LD_PRELOAD':'stale'})):
                launch.main()
                program,args,env=execute.call_args.args
                self.assertEqual(program,'/usr/bin/dji_gui_on_disp0')
                self.assertEqual(args,[program])
                self.assertEqual(env['LD_PRELOAD'],'libqcom_adapter.so')
                self.assertFalse(any(k.startswith('A5_WARM_GUI_') for k in env))

    def test_delayed_native_boot_receipt_is_awaited_before_power_window(self):
        from camera_lifecycle import CameraDevice
        from warm_reload import WarmReceiptPending
        from unittest.mock import Mock
        camera=object.__new__(CameraDevice)
        generation={'fixture':'generation'}
        camera.observe=Mock(return_value={'generation':generation})
        clock=[0.0]
        def sleep(seconds):clock[0]+=seconds
        manager=Mock()
        def receipt(_):
            if clock[0]<4.0:raise WarmReceiptPending('OEM query has not run')
            return {'receipt':True}
        manager.verify.side_effect=receipt
        with (patch('camera_lifecycle.time.monotonic',side_effect=lambda:clock[0]),
                patch('camera_lifecycle.time.sleep',side_effect=sleep)):
            camera.wait_power(generation,{},manager)
        self.assertGreaterEqual(clock[0],12.0)
        self.assertGreaterEqual(manager.display_ready.call_count,20)
        clock[0]=0
        manager.verify.side_effect=WarmReceiptPending('absent')
        with (patch('camera_lifecycle.time.monotonic',side_effect=lambda:clock[0]),
                patch('camera_lifecycle.time.sleep',side_effect=sleep)):
            with self.assertRaisesRegex(RuntimeError,'timed out'):
                camera.wait_power(generation,{},manager)

    def test_warm_entry_wins_over_actual_foundation_execstart_dropin(self):
        from warm_reload import OVERRIDE
        persistent=REPO/'foundation/runtime/service-gui.conf'
        configs={'91-a5-foundation.conf':persistent.read_text(),
                 OVERRIDE:'[Service]\nExecStart=\nExecStart=/usr/bin/python3 -B /run/nonce/warm_launch.py gui\n'}
        active=None
        for name in sorted(configs):
            for line in configs[name].splitlines():
                if line.startswith('ExecStart='):active=line[len('ExecStart='):]
        self.assertEqual(active,'/usr/bin/python3 -B /run/nonce/warm_launch.py gui')

    def test_interrupted_recovery_context_binds_boot_and_exact_pending_snapshots(self):
        from warm_reload import context_bytes,check_recovery_context
        state={'files':[{'name':'owned/file','before':None,'after':{'sha256':'a'*64,'mode':420}}]}
        proof=File(context_bytes('boot-a',state,'a'*32),0o600)
        check_recovery_context(proof,'boot-a',state)
        for boot,tx,file in (('boot-b',state,proof),('boot-a',{'files':[]},proof),
                             ('boot-a',state,None),('boot-a',state,File(proof.data,0o644))):
            with self.assertRaisesRegex(RuntimeError,'does not match'):
                check_recovery_context(file,boot,tx)

    def test_interrupted_entry_is_retired_only_for_its_bound_nonce(self):
        from warm_reload import context_bytes,check_recovery_context,entry_file
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary).resolve();runtime=root/'runtime';runtime.mkdir(mode=0o700)
            folder=runtime/('a'*32);folder.mkdir(mode=0o700)
            system=root/'system';path=system/'gui.service.d/99-a5-warm-reload.conf';path.parent.mkdir(parents=True)
            durable_write(path,entry_file(folder,'gui'))
            durable_write(folder/'intent.json',File(b'explicit interrupted intent',0o600))
            class Service:
                def command(self,*args):return ''
            state={'files':[]};context=check_recovery_context(File(context_bytes('boot',state,'a'*32),0o600),'boot',state)
            with patch('warm_reload.ROOT',runtime),patch('warm_reload.SYSTEM',system):
                manager=WarmReload(root,Service());manager.retire_recovery(context)
                self.assertFalse(path.exists());self.assertFalse((folder/'intent.json').exists())
                durable_write(path,File(b'foreign operator entry',0o644))
                with self.assertRaisesRegex(RuntimeError,'changed outside'):
                    manager.retire_recovery(context)
                self.assertEqual(path.read_bytes(),b'foreign operator entry')
