"""Render the prepublication forecasts and the traced Google board from the public archives."""

from datetime import datetime
import json
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

from score import DAY, OUT, read_pulls

HERE = Path(__file__).resolve().parent
TARGET = "trimble viewpoint alternative"
BLUE = "#164d85"
GREEN = "#0b664a"
INK = "#233344"


def write_figure():
    report = json.loads((HERE / "results.json").read_text())
    case_rows = [r for r in report["rows"] if r["observations"]["pull-a"]]
    captures = [capture[TARGET] for capture in read_pulls(DAY).values()]
    times = [
        datetime.fromisoformat(stamp)
        .astimezone(ZoneInfo("America/New_York"))
        .strftime("%H:%M")
        for stamp, _ in captures
    ]
    fig = plt.figure(figsize=(10.6, 8.2), facecolor="white")
    ax = fig.add_axes([0.04, 0.035, 0.92, 0.93])
    ax.set(xlim=(0, 10), ylim=(0, 11))
    ax.axis("off")

    def label(x, y, text, *, bold=False, color=INK, size=11, ha="left"):
        ax.text(
            x,
            y,
            text,
            fontsize=size,
            color=color,
            fontweight="bold" if bold else "normal",
            ha=ha,
            va="center",
            family="DejaVu Sans",
        )

    label(0, 10.77, "Where did the four SmartCrew pages land?", size=19, bold=True)
    label(
        0,
        10.27,
        "Predictions were frozen before publication. Google US English organic results were captured on Nov 19, 2026.",
        size=10,
    )
    label(0, 9.72, "Target query", bold=True)
    label(5, 9.72, "Forecast", bold=True, color=BLUE, ha="center")
    for col, name in enumerate(("Pull A", "Pull B", "Pull C")):
        label(6.55 + 1.5 * col, 9.72, name, bold=True, ha="center")
    for row_index, row in enumerate(case_rows):
        y = 9.16 - row_index * 0.45
        label(0, y, row["query"])
        label(5, y, f"#{row['prediction']}", color=BLUE, ha="center", bold=True)
        for col, obs in enumerate(row["observations"].values()):
            rank = obs["observed"]
            value = "Outside 10" if rank == OUT else f"#{rank}"
            label(
                6.55 + 1.5 * col,
                y,
                value,
                color=INK if rank == OUT else GREEN,
                ha="center",
            )
    label(
        0,
        7.18,
        "Four of 16 planned queries had captures. Each column follows the same four URLs.",
        size=10,
    )
    label(
        0,
        6.55,
        "Who ranked above and below SmartCrew for “trimble viewpoint alternative”?",
        size=14,
        bold=True,
    )
    label(0, 6.00, "Rank", bold=True)
    for x, letter, clock in zip((1.15, 4.12, 7.1), "ABC", times):
        label(x, 6.00, f"Pull {letter} · {clock} ET", bold=True, color=BLUE)
    for position in range(1, 11):
        y = 5.51 - (position - 1) * 0.47
        ax.axhline(y - 0.22, color="#e5e9ed", lw=0.6)
        label(0.03, y, f"#{position}")
        for col, (_, rivals) in enumerate(captures):
            field = (urlsplit(rivals[position]).hostname or "").removeprefix("www.")
            x = (1.15, 4.12, 7.1)[col]
            if field == "smartcrewhq.com":
                ax.add_patch(
                    Rectangle(
                        (x - 0.08, y - 0.18),
                        2.78,
                        0.36,
                        facecolor="#dff4e8",
                        edgecolor="none",
                    )
                )
                label(x, y, "SmartCrew", bold=True, color=GREEN)
            else:
                label(x, y, field, size=10)
    label(
        0,
        0.64,
        "The submitted page was forecast at #4. Each row shows the host of the recorded URL.",
        size=10,
    )
    label(
        0,
        0.26,
        "Source: RankSim draft ledger and the three archived Serper captures. Later edits may affect these early observations.",
        size=9,
    )
    fig.savefig(HERE / "landings.png", dpi=150, facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    write_figure()
