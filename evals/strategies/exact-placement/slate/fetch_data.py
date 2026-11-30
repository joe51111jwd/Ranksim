"""Fetch the research release and verify its permanent byte fingerprint."""

import hashlib
from pathlib import Path
import sys
from urllib.request import urlopen

ARCHIVE = "benchmark_dataset_links.zip"
URL = (
    "https://raw.githubusercontent.com/rag24/AIO/58f57d7db8c932bc67dcd9b94474db3223d65452/data/"
    + ARCHIVE
)
DIGEST = "8f3f045c4c5d54cbf6864e3df068a1b84b010260721e16b7685a71897839d201"
target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name(ARCHIVE)
data = target.read_bytes() if target.exists() else urlopen(URL, timeout=180).read()
if hashlib.sha256(data).hexdigest() != DIGEST:
    raise SystemExit("Input bytes disagree with the pinned source")
if not target.exists():
    target.write_bytes(data)
print(target.resolve())
