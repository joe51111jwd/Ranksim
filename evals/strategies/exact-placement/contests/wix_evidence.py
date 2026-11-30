"""Extract a contemporaneous, non-exhaustive Wix cohort and independent observer's standings."""

import csv
from pathlib import Path
from urllib.parse import urlsplit
from bs4 import BeautifulSoup

folder = Path(__file__).resolve().parent
roster_url = "https://web.archive.org/web/20170301132130/http://www.wix.com/blog/2016/12/revealing-wixs-very-own-seo-hero/"
results_url = "https://web.archive.org/web/20170314133205/https://beanseohero.com/"
roster = BeautifulSoup((folder / "wix2016_promo.html").read_bytes(), "html.parser")
names = {}
for name in ["Wix SEO Expert:", "SEO Hero – The Search Engine", "Atlanta SEO Hero"]:
    tag = next(
        a for a in roster.select("a[href]") if a.get_text(" ", strip=True) == name
    )
    host = urlsplit(tag["href"]).hostname.removeprefix("www.")
    names[host] = tag["href"]
rank_doc = BeautifulSoup((folder / "wayback_www.html").read_bytes(), "html.parser")
table = rank_doc.find(id="rankings").find_next("div", class_="divTable")
rows = [
    [c.get_text(strip=True) for c in r.select(".divTableCell")]
    for r in table.select(".divTableRow")
]
assert rows[0] == ["Domain", "2nd check", "1st check"]
observed = {r[0]: (int(r[2]), int(r[1])) for r in rows[1:]}
assert len(observed) == 20
with (folder / "wix2017_observer_standings.csv").open("w", newline="") as f:
    w = csv.writer(f, lineterminator="\n")
    w.writerow(["query", "date_ET", "check", "host", "contestant_position", "source"])
    for idx, clock in enumerate(["12:00", "20:00"]):
        for host, places in sorted(observed.items(), key=lambda pair: pair[1][idx]):
            w.writerow(
                ["SEO Hero", "2017-03-13", clock, host, places[idx], results_url]
            )
with (folder / "wix2017_featured_subset.csv").open("w", newline="") as f:
    w = csv.writer(f, lineterminator="\n")
    w.writerow(
        [
            "nominated_host",
            "nominated_url",
            "observer_check_1",
            "observer_check_2",
            "published_inclusion",
            "nomination_source",
            "standings_source",
        ]
    )
    for host, url in names.items():
        places = observed.get(host, ("", ""))
        w.writerow(
            [
                host,
                url,
                *places,
                "featured by Wix as of 2017-03-01",
                roster_url,
                results_url,
            ]
        )
