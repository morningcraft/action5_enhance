"""Operating contract for explicit Action 5 SDK commands."""
import json
import os
from pathlib import Path
import stat

API = "a5-sdk-tool/v1"
HEALTH_SCHEMA = "a5-sdk-health/v1"
PATHS = {
    "packages": Path("data/local/a5-2x/active-packages.json"),
    "boot": Path("run/a5-2x/foundation-status.json"),
}


def _read(root, name):
    root = Path(root).resolve(strict=True)
    path = root / PATHS[name]
    if path.resolve(strict=True) != path:
        raise ValueError("SDK facts must be read from their canonical paths")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_size > 64 * 1024:
            raise ValueError("invalid Foundation fact file")
        data = source.read(64 * 1024 + 1)
    if len(data) != info.st_size:
        raise ValueError("Foundation state changed during observation")
    return json.loads(data)


def foundation_health(root):
    """Read Foundation status and version agreement using protocol 2 facts."""
    active = _read(root, "packages")
    boot = _read(root, "boot")
    versions = {key: value["version"] for key, value in active["packages"].items()}
    ready = (active["protocol"] == boot["protocol"] == 2 and boot["ready"] is True and
             versions == boot["packages"] and "foundation" in versions)
    return {"schema": HEALTH_SCHEMA, "ready": ready, "protocol": active["protocol"],
            "profile": active["profile"], "packages": versions}
