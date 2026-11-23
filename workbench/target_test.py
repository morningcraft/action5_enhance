"""Explicit operator entry for test-only Phase A; never automatically installs."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import uuid

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'workbench'));sys.path.insert(0,str(ROOT/'tools'));sys.path.insert(0,str(ROOT/'foundation/host'))
from target_gate import (BANNER,CONFIRMATION,COHORT,read_config,validate_device_info)
from candidate_policy import TARGET_PHASE


def operator_flow(prompt,show,read_device,cohort=None):
    version=(cohort or COHORT)['foundation'];confirmation='TEST-'+version+'-OFF'
    show(BANNER+'\nPhase A：仅实验机四包迁移/回滚；ADAPTERS DISABLED。')
    show('请先在离线预览中审查方案。仅在确认这是实验机、已完成备份、允许写入本批完整四包且native/adapters均关闭时继续；不是stock/reference/首发机。')
    if prompt('输入 '+confirmation+' 确认，其他输入取消：').strip()!=confirmation:return None
    camera=prompt('输入实验机八位机身标识（不是ADB占位序列号）：').strip().upper()
    import re
    if not re.fullmatch('[A-F0-9]{8}',camera):return None
    info=validate_device_info(read_device(camera),camera,cohort)  # Read-only and only after the explicit scope confirmation.
    show('目标信息（只读）：\n'+json.dumps(info,ensure_ascii=False,sort_keys=True,indent=2))
    if prompt('核对实验机与备份后，再输入同一八位标识进入计划页（不会自动安装）：').strip().upper()!=camera:return None
    return camera,info


def device_info(camera):
    from device_host import DeviceHost
    return DeviceHost(camera).target_test_info()


def main():
    if len(sys.argv)!=1:raise ValueError('target-test entry accepts no bypass arguments')
    loaded=read_config(ROOT)
    if loaded is None:raise ValueError('signed target-test policy missing; ordinary releases cannot use this entry')
    print(BANNER,flush=True)
    preview=subprocess.Popen(['sh',str(ROOT/'workbench/Start-Offline.command')],cwd=ROOT,stdin=subprocess.DEVNULL)
    camera_server=None
    try:
        try:result=operator_flow(input,lambda text:print(text,flush=True),device_info,loaded[0].get('cohort'))
        except EOFError:result=None
        if result is None:print('已取消；没有进入相机模式或提交设备写入。');return 2
        camera,info=result
        with tempfile.TemporaryDirectory(prefix='a5-target-confirm-') as directory:
            receipt=Path(directory)/'operator.json'
            doc={'schema':1,'phase':TARGET_PHASE,'camera_id':camera,'config_sha256':loaded[1],
                 'confirmation':'TEST-'+loaded[0].get('cohort',COHORT)['foundation']+'-OFF','backup_confirmed':True,'launcher_pid':os.getpid(),
                 'created_at':int(time.time()),'nonce':uuid.uuid4().hex,'device':info}
            fd=os.open(receipt,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,'w') as out:json.dump(doc,out);out.flush();os.fsync(out.fileno())
            camera_server=subprocess.Popen(['node',str(ROOT/'workbench/local-server.mjs'),'--camera',camera,'--operator-confirmation',str(receipt),'--release-key',str(ROOT/'workbench/release-public.pem')],cwd=ROOT,stdout=subprocess.PIPE,text=True)
            url=camera_server.stdout.readline().strip()
            if not url.startswith('http://127.0.0.1:'):raise RuntimeError('target-test camera Workbench did not return a local endpoint')
            print(BANNER+'\n已进入受限相机计划页；仍须检查计划并逐次确认应用。\n'+url,flush=True)
            subprocess.run(['open',url],check=True)
            return camera_server.wait()
    finally:
        if camera_server and camera_server.poll() is None:camera_server.terminate();camera_server.wait(timeout=5)
        if preview.poll() is None:preview.terminate();preview.wait(timeout=5)

if __name__=='__main__':
    try:raise SystemExit(main())
    except (ValueError,RuntimeError,OSError) as error:print('TARGET TEST STOPPED: '+str(error),file=sys.stderr);raise SystemExit(2)
