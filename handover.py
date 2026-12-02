"""Handover month and builder project counts from Assam RERA.

The handover date is the likely completion on Form A for this project.
Dates under "projects launched in the last five years" belong to older
projects and are ignored. A project in this list has no completion or
occupancy certificate on the register, so none is treated as ready to move.
"""

import json
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from fetch_guwahati import CACHE, cells_of, fetch

ROOT = Path(__file__).parent
INV = ROOT / "site" / "inventory.js"
REG = CACHE / "registered_projects.html"
DATE = r"([0-9]{2}-[0-9]{2}-[0-9]{4})"
BLANK = {"", "---", "--"}


def project_body(html):
    cut = re.search(r"Projects launched by the promoter", html, re.I)
    return html[:cut.start()] if cut else html


def first_date(html, label):
    match = re.search(re.escape(label) + r"</label>.{0,500}?<b>\s*" + DATE, html, re.I | re.S)
    if not match:
        return ""
    day, month, year = (int(part) for part in match.group(1).split("-"))
    if not (1 <= month <= 12 and 1990 <= year <= 2045):
        return ""
    return match.group(1)


def handover_of(html):
    body = project_body(html)
    for label in (
        "Likely date of completing the project",
        "Revised date of completion",
        "Projected date of completion",
    ):
        found = first_date(body, label)
        if found:
            return found
    return ""


def slug(url):
    return re.sub(r"[^A-Za-z0-9._-]", "_", url.rstrip("/").split("/")[-1])[:80]


def promoter_key(name):
    """Group M/S, Pvt and Ltd spellings of the same promoter."""
    text = (name or "").upper().replace("&", " AND ")
    text = re.sub(r"\bM\s*/\s*S\b\.?", " ", text)
    text = re.sub(r"\bMESSRS\b", " ", text)
    text = re.sub(r"[^A-Z0-9 ]", " ", text)
    parts = text.split()
    suffixes = {"PRIVATE", "PVT", "LIMITED", "LTD", "LLP", "INC", "COMPANY", "CORPORATION", "CO"}
    while parts and parts[-1] in suffixes:
        parts.pop()
    return " ".join(parts)


def promoter_stats():
    html = REG.read_text(errors="ignore")
    start = html.find('id="compliant_hearing"')
    end = html.find("</table>", start)
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", html[start:end], re.S)[1:]
    total, occupancy = Counter(), Counter()
    for row in rows:
        cells = cells_of(row)
        if len(cells) < 14:
            continue
        key = promoter_key(cells[5][0])
        if not key:
            continue
        total[key] += 1
        if cells[13][0] not in BLANK:
            occupancy[key] += 1
    return total, occupancy


def main():
    text = INV.read_text()
    inventory = json.loads(text.split("=", 1)[1].strip().rstrip(";"))
    total, occupancy = promoter_stats()
    jobs = []
    for row in inventory:
        url = row.get("form_url") or ""
        if not url:
            continue
        dest = CACHE / "form" / f"{slug(url)}.html"
        if not dest.exists() or dest.stat().st_size < 500:
            jobs.append((url, dest))
    print(f"forms to fetch {len(jobs)}", flush=True)
    if jobs:
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = [pool.submit(fetch, url, dest) for url, dest in jobs]
            for i, fut in enumerate(as_completed(futures), 1):
                try:
                    fut.result()
                except Exception as exc:
                    print("fetch failed", exc, flush=True)
                if i % 40 == 0 or i == len(futures):
                    print(f"fetched {i}/{len(futures)}", flush=True)
    dated = 0
    for row in inventory:
        url = row.get("form_url") or ""
        dest = CACHE / "form" / f"{slug(url)}.html" if url else None
        row["handover"] = ""
        if dest and dest.exists() and dest.stat().st_size > 500:
            row["handover"] = handover_of(dest.read_text(errors="ignore"))
        if row["handover"]:
            dated += 1
        name = promoter_key(row.get("promoter") or "")
        row["builder_n"] = total.get(name, 0)
        row["builder_oc"] = occupancy.get(name, 0)
    from handover_sold import apply_popularity
    apply_popularity(inventory)
    INV.write_text("window.INVENTORY = " + json.dumps(inventory, ensure_ascii=False) + ";\n")
    print(f"handover dates {dated}/{len(inventory)}", flush=True)


if __name__ == "__main__":
    main()
