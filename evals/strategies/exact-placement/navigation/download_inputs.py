"""Fetch the pinned public benchmark inputs. No live searches or provider credentials."""

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import tempfile
from urllib.request import urlopen

SIGIR = "https://raw.githubusercontent.com/rag24/AIO/58f57d7db8c932bc67dcd9b94474db3223d65452/data/"
GOKER = "https://huggingface.co/datasets/goker/comp-serp-data/resolve/6816c8512b00ed650a1a59c9eafb2e75384740b5/"
PRIMARY = {
    "queries.csv": (
        SIGIR + "AIO_Benchmark_Dataset_v1.csv",
        "653ef0387f8467abed0db9bf3acdbfde5dc6c83ff0448a993608d8cc05c0029d",
    ),
    "links.zip": (
        SIGIR + "benchmark_dataset_links.zip",
        "8f3f045c4c5d54cbf6864e3df068a1b84b010260721e16b7685a71897839d201",
    ),
    "orcas.tsv.gz": (
        "https://msmarco.z22.web.core.windows.net/msmarcoranking/orcas.tsv.gz",
        "b0345e7b61e410b0727a1f58ec5bfcded6f97fb8f1d59ead7b2e74b0fb3f30ba",
    ),
}
SUPPLEMENT = {
    "goker1queries.csv": (
        GOKER + "raw/keywords/keywords.csv",
        "2acbbb2234f4ca70e6da5181aace905e7e535555beadcc59c279f5b60bfa24b5",
    ),
    "coupon_serps.csv": (
        GOKER + "processed/serps.csv",
        "73fe29fb7e2509a2711ff51c12133f8d66dff9af73373438f3d10b7e47aee9a4",
    ),
}


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def download(directory, files):
    directory.mkdir(parents=True, exist_ok=True)
    for name, (url, expected) in files.items():
        target = directory / name
        if target.exists():
            if checksum(target) != expected:
                raise ValueError(f"Existing {target} differs from the pinned release.")
        else:
            with tempfile.NamedTemporaryFile(dir=directory, delete=False) as output:
                tmp = Path(output.name)
            try:
                with urlopen(url, timeout=120) as response, tmp.open("wb") as out:
                    shutil.copyfileobj(response, out)
                if checksum(tmp) != expected:
                    raise ValueError(f"Unexpected checksum for {url}.")
                os.replace(tmp, target)
            finally:
                tmp.unlink(missing_ok=True)
        print(f"{expected}  {target}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument(
        "--supplement", action="store_true", help="Also download the coupon study"
    )
    args = parser.parse_args()
    download(args.directory, PRIMARY | (SUPPLEMENT if args.supplement else {}))
