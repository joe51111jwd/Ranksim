"""Download six original Dataverse CSVs from a pinned manifest without any credentials."""

import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("RANKSIM_FORWARD_DATA_DIR", HERE)).resolve()


def download(record):
    out = ROOT / record["file"]
    if out.exists():
        with out.open("rb") as data:
            if (
                hashlib.file_digest(data, "sha256").hexdigest()
                == record["sha256_original_csv"]
            ):
                return f"{out.name} already verified"
    temporary = out.with_suffix(".part")
    original_md5 = hashlib.md5()
    sha = hashlib.sha256()
    try:
        with httpx.stream(
            "GET", record["download"], follow_redirects=True, timeout=90
        ) as response:
            response.raise_for_status()
            with temporary.open("wb") as output:
                for chunk in response.iter_bytes(1024 * 1024):
                    output.write(chunk)
                    sha.update(chunk)
                    original_md5.update(chunk)
        if (
            temporary.stat().st_size != record["size"]
            or sha.hexdigest() != record["sha256_original_csv"]
            or original_md5.hexdigest() != record["checksum"]["value"]
        ):
            raise ValueError(
                f"Input failed its original-file digest or size check: {out.name}"
            )
        temporary.replace(out)
    finally:
        temporary.unlink(missing_ok=True)
    return f"{out.name} verified"


if __name__ == "__main__":
    ROOT.mkdir(parents=True, exist_ok=True)
    sources = json.loads((HERE / "verified_files.json").read_text())
    with ThreadPoolExecutor(max_workers=3) as pool:
        for result in pool.map(download, sources):
            print(result, flush=True)
