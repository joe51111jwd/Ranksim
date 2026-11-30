"""Replay on saved organizer pages. Install beautifulsoup4. No Google calls."""

import csv
import json
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

HERE = Path(__file__).resolve().parent
GERMAN = {
    2024: ("RankensteinSEO", ["2024-05-10", "2024-05-13", "2024-05-14"]),
    2025: ("Keywordkönig", ["2025-06-09", "2025-06-10", "2025-06-11"]),
}
ADV = "https://advise.so/seo-contest/"


def write_csv(name, rows):
    with (HERE / name).open("w", newline="", encoding="utf-8") as fp:
        writer = csv.DictWriter(fp, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def host(value):
    parsed = urlsplit(value if "://" in value else "//" + value)
    return parsed.hostname.lower().removeprefix("www.")


def tagged_json(html, variable):
    return json.loads(re.search(rf"var {variable} = JSON.parse\('(.*?)'\);", html)[1])


tables, charts, summary = [], [], {}
for year, (query, dates) in GERMAN.items():
    source = f"https://www.agenturtipp.de/sichtbarkeit/seo-contest-{year}/"
    html = (HERE / f"contest{year}.html").read_text(encoding="utf-8")
    doc = BeautifulSoup(html, "html.parser")
    table = next(
        t for t in doc.find_all("table") if "Stichtag" in t.find("tr").get_text()
    )
    ranked = {day: {} for day in dates}
    for row in table.find_all("tr")[1:]:
        cells = [cell.get_text(" ", strip=True) for cell in row.find_all("td")]
        contestant = host(re.search(r"\(([^()]+)\)$", cells[1])[1])
        for day, cell in zip(dates, cells[2:5], strict=True):
            match = re.search(r"\(Platz (\d+)\)", cell)
            if match:
                rank = int(match[1])
                assert (
                    rank not in ranked[day] and contestant not in ranked[day].values()
                )
                ranked[day][rank] = contestant
    for day, results in ranked.items():
        assert set(results) == set(range(1, 11)), (day, results)
        for rank, domain in sorted(results.items()):
            tables.append(
                dict(query=query, date=day, position=rank, host=domain, source=source)
            )
    historical = tagged_json(html, "rankings")
    labels = tagged_json(html, "labels")
    assert {host(key) for key in historical} == set(ranked[dates[-1]].values())
    first_day_visible = []
    for series, points in historical.items():
        for point in points:
            day, month = (int(part) for part in point["date"].split("."))
            if point["date"] == labels[0] and point["position"] <= 5:
                first_day_visible.append(point["position"])
            charts.append(
                dict(
                    query=query,
                    date=f"{year}-{month:02}-{day:02}",
                    series_url=series,
                    returned_url=point.get("url") or "",
                    chart_value=point["position"],
                    source=source,
                )
            )
    early = {ranked[dates[0]][n] for n in range(1, 6)}
    late = {ranked[dates[-1]][n] for n in range(1, 6)}
    summary[query] = dict(
        dates=dates,
        first_top_five=[ranked[dates[0]][n] for n in range(1, 6)],
        last_top_five=[ranked[dates[-1]][n] for n in range(1, 6)],
        retained=len(early & late),
        retained_hosts=sorted(early & late),
        entering=len(late - early),
        entering_hosts=sorted(late - early),
        chart_series=len(historical),
        chart_x_axis_dates=len(labels),
        first_chart_day_top_five_slots_visible=sorted(first_day_visible),
    )
write_csv("official_checkpoint_ranks.csv", tables)
write_csv(
    "official_daily_chart.csv",
    sorted(charts, key=lambda r: (r["date"], r["chart_value"], r["series_url"])),
)
html = (HERE / "advise.html").read_text(encoding="utf-8")
snapshots = json.loads(re.search(r"const snapshots = (\[.*?\]);", html)[1])
entries = []
as_of = datetime(2026, 11, 30, 23, 59)
for snapshot in reversed(snapshots):
    at = datetime.strptime(snapshot["label"], "%B %d, %Y %I:%M %p")
    if at > as_of:
        continue
    for entry in snapshot["entries"] or [{}]:
        entries.append(
            dict(
                publisher_local_time=snapshot["label"],
                capture_id=snapshot["id"],
                captured_count=len(snapshot["entries"]),
                observed_position=entry.get("position", ""),
                domain=entry.get("domain", ""),
                url=entry.get("url", ""),
                source=ADV,
            )
        )
assert {r["capture_id"] for r in entries} >= {
    "4020c4c1-0bef-42f8-abff-b4ab034dec47",
    "68a040fe-fa50-44b7-9232-e41cf544799c",
    "1cd97db5-d83f-4ec5-9ae3-475999671118",
    "9b346f8d-0eac-40d2-be29-54f5858f7572",
    "7bd397eb-481a-4070-9dee-9093a9ca2658",
    "d8420b3f-dde9-4c04-bff7-ef6e1e56778b",
}, "Live page no longer includes all original evidence. Use the archived derived CSV."
write_csv("advise_snapshots.csv", entries)
summary["quimbleshaw"] = dict(
    snapshots=len({r["capture_id"] for r in entries}),
    positive_snapshots=len({r["capture_id"] for r in entries if r["captured_count"]}),
    observed_domains=sorted({r["domain"] for r in entries if r["domain"]}),
)
(HERE / "contest_replay.json").write_text(
    json.dumps(summary, ensure_ascii=False, indent=2) + "\n"
)
