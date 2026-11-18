"""One SDK request on an already-rooted camera selected by the host."""
import json
import os
from pathlib import Path
import re

from camera_lifecycle import CameraDevice
from sdk_device import SDKDevice
from file_transaction import File, durable_write
from packages import json_bytes

STAGE=Path("/data/local/a5-sdk-stage")
STORE=Path("/data/local/a5-sdk-journal")


def main():
    folder=Path(__file__).resolve().parent
    if os.geteuid()!=0 or folder.parent!=STAGE or not re.fullmatch(r"run-[0-9a-f]{16}",folder.name):
        raise ValueError("invalid SDK staging location")
    CameraDevice(folder, None).verify_profile()
    request=json.loads((folder/"request.json").read_bytes())
    device=SDKDevice(Path("/"),STORE)
    operations={
        "install": lambda:device.change(request["id"],folder/"package.tar.gz"),
        "uninstall":lambda:device.change(request["id"]),
        "status":lambda:device.status(request["id"]),
        "run":lambda:device.run(request["id"]),
        "recover":lambda:device.recover(request["id"]),
    }
    try:
        result={"ok":True,"result":operations[request["action"]]()}
    except Exception as error:
        result={"ok":False,"error":str(error)}
    durable_write(folder/"receipt.json",File(json_bytes(result),0o600))
    print(json.dumps(result,ensure_ascii=False))


if __name__=="__main__":
    main()
