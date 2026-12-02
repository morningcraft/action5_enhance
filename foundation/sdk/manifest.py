"""Deterministic namespace and integrity rules for explicit SDK tools."""
import gzip
import io
import json
from pathlib import Path
import re
import tarfile

from a5_sdk import API
from file_transaction import File, current
from packages import BASE, PROFILE, VERSION, json_bytes

ID = re.compile(r"(?:example-health|sdk-[a-z][a-z0-9]*(?:-[a-z0-9]+)*)")
LIMIT = 256 * 1024
NAMES = ("a5_sdk.py", "main.py")
MINIMUM = (0, 4, 2)


def namespace(tool):
    if not isinstance(tool, str) or len(tool) > 48 or not ID.fullmatch(tool):
        raise ValueError("choose example-health or a valid sdk- name")
    return f"{BASE}/sdk/{tool}"


def describe(tool, version, files, requires=">=0.4.2,<0.6.0"):
    if requires not in (">=0.4.2,<0.5.0",">=0.4.2,<0.6.0"):raise ValueError("unsupported tool Foundation dependency")
    space = namespace(tool)
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        raise ValueError("invalid SDK tool version")
    expected = {f"{space}/{name}" for name in NAMES}
    if set(files) != expected or any(value.mode != 0o644 or not 0 < len(value.data) <= LIMIT
                                    for value in files.values()):
        raise ValueError("SDK tool must own its two declared Python files only")
    return {"schema": 1, "protocol": 2, "kind": "sdk-tool", "api": API, "id": tool,
            "version": version, "profile": PROFILE, "entry": f"{space}/main.py",
            "requires": {"foundation": requires},
            "files": [{"path": name, **file.pin()} for name, file in sorted(files.items())]}


def pack(source, output):
    source = Path(source)
    spec = json.loads((source/"capability.json").read_bytes())
    if (set(spec) != {"id", "version", "api", "entry"} or spec["api"] != API or spec["entry"] != "main.py"):
        raise ValueError("unsupported capability source manifest")
    space = namespace(spec["id"])
    main = current(source/"main.py")
    if main is None:
        raise ValueError("missing main.py")
    if len(main.data) > LIMIT:
        raise ValueError("SDK entry source is too large")
    compile(main.data, "main.py", "exec")
    api = Path(__file__).with_name("a5_sdk.py").read_bytes()
    files = {f"{space}/main.py": File(main.data), f"{space}/a5_sdk.py": File(api)}
    doc = describe(spec["id"], spec["version"], files)
    with Path(output).open("xb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as zipped:
        with tarfile.open(fileobj=zipped, mode="w", format=tarfile.USTAR_FORMAT) as target:
            for name, file in {"manifest.json": File(json_bytes(doc)), **files}.items():
                row = tarfile.TarInfo(name)
                row.size, row.mode = len(file.data), file.mode
                target.addfile(row, io.BytesIO(file.data))
    return doc


def load(filename):
    filename = Path(filename)
    if not filename.is_file() or filename.stat().st_size > 3*LIMIT:
        raise ValueError("missing or oversized SDK archive")
    with gzip.open(filename, "rb") as source:
        unpacked = source.read(3 * LIMIT + 16 * 1024 + 1)
    if len(unpacked) > 3 * LIMIT + 16 * 1024:
        raise ValueError("SDK archive expanded beyond its limit")
    files = {}
    with tarfile.open(fileobj=io.BytesIO(unpacked), mode="r:") as archive:
        for i, row in enumerate(archive):
            if i >= 3 or not row.isfile() or row.name in files or not 0 < row.size <= LIMIT:
                raise ValueError("invalid SDK archive member")
            with archive.extractfile(row) as source:
                files[row.name] = File(source.read(), row.mode)
    raw = files.pop("manifest.json", None)
    if raw is None or raw.mode != 0o644:
        raise ValueError("missing SDK manifest")
    incoming = json.loads(raw.data)
    wanted = describe(incoming["id"], incoming["version"], files, incoming.get("requires",{}).get("foundation"))
    if raw.data != json_bytes(wanted):
        raise ValueError("SDK package manifest or payload digest differs")
    for name,value in files.items():
        compile(value.data, Path(name).name, "exec")
    return wanted, files
