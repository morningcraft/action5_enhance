#!/usr/bin/env python3
"""Validate public knowledge navigation and the checked-in topology asset."""
from pathlib import Path
import re
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
docs=[*sorted((ROOT/"knowledge").rglob("*.md")),
      ROOT/"foundation/sdk/README.md",ROOT/"examples/example-health/README.md"]
links=0
for doc in docs:
    text=doc.read_text()
    if not text.startswith("# ") or re.search(r"/"+"Users/|[0-9A-F]{8}@[0-9a-f]+|transport_id:",text):
        raise SystemExit(f"private or malformed content: {doc.relative_to(ROOT)}")
    for target in re.findall(r"\]\(([^ )#]+)(?:#[^ )]+)?\)",text):
        if "://" in target or not (doc.parent/target).exists():
            raise SystemExit(f"unresolved source: {doc.relative_to(ROOT)} {target}")
        links+=1
asset=ET.parse(ROOT/"knowledge/assets/topology.svg").getroot()
assert asset.tag=="{http://www.w3.org/2000/svg}svg"
all_text=" ".join(asset.itertext())
for label in ("Foundation","a5CLI","photo-enhance","devtools-ui","a5ext"):
    assert label in all_text
print(f"{len(docs)} Markdown pages, {links} local links, topology SVG OK")
