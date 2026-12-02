"""Sold share against months left until the filed handover.

Each point is one ongoing Guwahati project on Assam RERA. Sold share is
flats reported sold divided by flats on the latest filing. Months are from
1 December 2026 to the likely completion date on the registration form.
A negative month means that date has already passed. Inconsistent sales
filings and duplicate registrations are left out of the fit.
"""

import json
import re
from datetime import date
from pathlib import Path

import numpy as np
from scipy import stats

ROOT = Path(__file__).parent
ASOF = date(2026, 12, 1)
OUT = ROOT / "handover_sold.png"


def load():
    text = (ROOT / "site" / "inventory.js").read_text()
    return json.loads(text.split("=", 1)[1].strip().rstrip(";"))


def inconsistent(row):
    return bool(re.search(r"sales|quarter", row.get("flag") or "", re.I))


def months_until(handover):
    day, month, year = (int(part) for part in handover.split("-"))
    return (date(year, month, day) - ASOF).days / 30.4375


def sample(rows):
    points = []
    skipped = {"no date": 0, "no units": 0, "inconsistent": 0, "duplicate": 0, "bad share": 0, "passed": 0, "out of stock": 0}
    for row in rows:
        if row.get("duplicate"):
            skipped["duplicate"] += 1
            continue
        if inconsistent(row):
            skipped["inconsistent"] += 1
            continue
        if not row.get("handover"):
            skipped["no date"] += 1
            continue
        months = months_until(row["handover"])
        if months < 0:
            skipped["passed"] += 1
            continue
        total = row.get("total")
        sold = row.get("sold")
        if total is None or sold is None or total <= 0:
            skipped["no units"] += 1
            continue
        share = 100 * sold / total
        if share < 0 or share > 100:
            skipped["bad share"] += 1
            continue
        if row.get("unsold") == 0:
            skipped["out of stock"] += 1
            continue
        points.append((row, months, share))
    return points, skipped


def apply_popularity(rows):
    """Rank sold share against the handover line, for handovers still ahead.

    Only projects whose filed handover is December 2026 or later, and which
    still have units unsold, are ranked. A date before this month is left
    blank. A project with nothing left unsold is out of stock and is left
    blank too. 100 is the most popular in this set, 0 the least.
    """
    points, skipped = sample(rows)
    for row in rows:
        row["popularity"] = None
    if len(points) < 3:
        return None, points, skipped
    x = np.array([p[1] for p in points])
    y = np.array([p[2] for p in points])
    fit = stats.linregress(x, y)
    residual = y - (fit.intercept + fit.slope * x)
    rank = stats.rankdata(residual, method="average")
    span = len(points) - 1
    for (row, _, _), place in zip(points, rank):
        row["popularity"] = int(round((place - 1) / span * 100))
    return fit, points, skipped


def main():
    rows = load()
    fit, points, skipped = apply_popularity(rows)
    (ROOT / "site" / "inventory.js").write_text(
        "window.INVENTORY = " + json.dumps(rows, ensure_ascii=False) + ";\n"
    )
    scored = [row for row in rows if row["popularity"] is not None]
    print(f"scores {len(scored)}  range {min(r['popularity'] for r in scored)}–{max(r['popularity'] for r in scored)}")
    ranked = sorted(scored, key=lambda r: r["popularity"])
    print("least")
    for row in ranked[:5]:
        print(f"  {row['popularity']:>3}  {row['sold']}/{row['total']}  {row['handover']}  {row['name']}")
    print("most")
    for row in ranked[-5:]:
        print(f"  {row['popularity']:>3}  {row['sold']}/{row['total']}  {row['handover']}  {row['name']}")
    x = np.array([p[1] for p in points])
    y = np.array([p[2] for p in points])
    print(f"n {len(points)}")
    print(f"slope {fit.slope:.4f} percentage points per month")
    print(f"intercept {fit.intercept:.2f}")
    print(f"r {fit.rvalue:.3f}  r2 {fit.rvalue ** 2:.3f}  p {fit.pvalue:.4g}")
    print(f"months {x.min():.1f} to {x.max():.1f}")
    print(f"sold share median {np.median(y):.1f}")
    print("skipped", skipped)

    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(8.2, 5.4), dpi=140)
    ax.scatter(x, y, s=28, c="#8f2d16", alpha=0.75, linewidths=0, zorder=3)
    grid = np.linspace(x.min(), x.max(), 100)
    ax.plot(grid, fit.intercept + fit.slope * grid, color="#1c1914", linewidth=1.4, zorder=2)
    ax.axvline(0, color="#5e584e", linewidth=0.8, linestyle="--", zorder=1)
    ax.set_xlabel("Months until the filed handover, from December 2026")
    ax.set_ylabel("Sold, percent of units on the filing")
    ax.set_title(
        "Handovers from December 2026 onward\n"
        f"n = {len(points)}    slope = {fit.slope:.2f} points per month    r = {fit.rvalue:.2f}"
    )
    ax.set_ylim(-3, 103)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    fig.tight_layout()
    fig.savefig(OUT)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
