"""Download public research sources into an empty sibling cache. No Google calls."""

import argparse
import hashlib
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
BASE = "https://raw.githubusercontent.com/marcusquinn/quimbleshaw/00849e96d761b6c8952d915036b4aabed87a20f9/"
SOURCES = {
    "contest2024.html": "https://www.agenturtipp.de/sichtbarkeit/seo-contest-2024/",
    "contest2025.html": "https://www.agenturtipp.de/sichtbarkeit/seo-contest-2025/",
    "advise.html": "https://advise.so/seo-contest/",
    "quimbleshaw_meme_upload.html": BASE + "public/index.html",
    "wix2016_promo.html": "https://web.archive.org/web/20170301132130id_/http://www.wix.com/blog/2016/12/revealing-wixs-very-own-seo-hero/",
    "wayback_www.html": "https://web.archive.org/web/20170314133205id_/https://beanseohero.com/",
    "wix2019_organizer_final.html": "https://web.archive.org/web/20191221170017id_/https://www.wix.com/seo-battle",
    "wix2019_announcement.html": "https://www.searchenginejournal.com/wix-seo-battle-competitors/319247/",
}
if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", type=Path)
    dest = p.parse_args().directory
    dest.mkdir(parents=True, exist_ok=True)
    for name, uri in SOURCES.items():
        path = dest / name
        if path.exists():
            raise FileExistsError(f"Choose an empty directory. Existing file: {path}")
        request = Request(
            uri, headers={"User-Agent": "Mozilla/5.0 public evidence research"}
        )
        with urlopen(request, timeout=24) as source:
            raw = source.read()
        path.write_bytes(raw)
        print(hashlib.sha256(raw).hexdigest(), name)
