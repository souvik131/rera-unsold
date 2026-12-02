"""Unsold inventory for ongoing Guwahati projects on Assam RERA.

Ongoing means Kamrup Metro (plus a few North Guwahati filings in Kamrup district)
with no completion or occupancy certificate. Unsold flats come from quarterly
progress pages: total apartments minus sold at registration minus sales in
each later quarter. Projects with no quarterly filing yet only have the unit
count from Form A, so sold and unsold are left blank.
"""

import csv
import json
import re
import ssl
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).parent
CACHE = ROOT / "cache"
REG_HTML = CACHE / "registered_projects.html"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
LIST_URL = "https://rera.assam.gov.in/admincontrol/registered_projects/1"
CTX = ssl.create_default_context()


def fetch(url, dest=None, timeout=45, force=False):
    if dest and not force and dest.exists() and dest.stat().st_size > 500:
        return dest.read_text(errors="ignore")
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    last = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
                data = r.read()
            text = data.decode("utf-8", "ignore")
            if dest and len(text) < 500 and dest.exists() and dest.stat().st_size > 500:
                raise RuntimeError("short response")
            if dest:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(text)
            return text
        except Exception as e:
            last = e
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"{url} {last}")


def cells_of(row):
    """The register wraps each cell at 29 characters with a <br>, often mid-word."""
    out = []
    for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S):
        hrefs = re.findall(r'href="([^"]+)"', c)
        parts = re.split(r"<br\s*/?>", c, flags=re.I)
        cleaned = [re.sub(r"<[^>]+>", "", p) for p in parts]
        text = cleaned[0] if cleaned else ""
        for prev, part in zip(cleaned, cleaned[1:]):
            text += ("" if len(prev) == 29 else " ") + part
        out.append((re.sub(r"\s+", " ", text).strip(), hrefs))
    return out


def projects_from(html):
    start = html.find('id="compliant_hearing"')
    end = html.find("</table>", start)
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", html[start:end], re.S)[1:]
    out = []
    for row in rows:
        c = cells_of(row)
        if len(c) < 19:
            continue
        district = c[7][0].upper()
        location = c[6][0]
        guwahati = district == "KAMRUP METRO" or (
            "GUWAHATI" in location.upper() or "NORTH GUWAHATI" in location.upper()
        )
        if not guwahati:
            continue
        out.append({
            "reg": c[1][0],
            "name": c[4][0],
            "promoter": c[5][0],
            "location": re.sub(r"\s+", " ", location),
            "district": c[7][0],
            "preview": (c[9][1] or c[10][1] or [""])[0],
            "completion": c[12][0],
            "occupancy": c[13][0],
            "quarterly": (c[15][1] or [""])[0],
            "approved": c[17][0],
            "expiry": c[18][0],
        })
    return out


def ongoing(projects):
    blank = {"", "---", "--"}
    return [p for p in projects if p["completion"] in blank and p["occupancy"] in blank]


def num(s):
    if s is None:
        return None
    m = re.search(r"-?\d+(?:\.\d+)?", str(s).replace(",", ""))
    return float(m.group()) if m else None


def field(html, label):
    m = re.search(re.escape(label) + r"</td>\s*<td[^>]*>\s*([^<]*)", html, re.I)
    return num(m.group(1)) if m else None


def sales_rows(chunk, start_label, end_label):
    m = re.search(re.escape(start_label) + r"([\s\S]*?)" + end_label, chunk, re.I)
    if not m:
        return []
    sales = []
    for row in re.findall(r"<tr[^>]*>([\s\S]*?)</tr>", m.group(1)):
        cells = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c)).strip()
                 for c in re.findall(r"<td[^>]*>([\s\S]*?)</td>", row)]
        if len(cells) < 3 or cells[0] in ("S.No.", "") or cells[1] in ("Type/Size",):
            continue
        if re.search(r"total", cells[1], re.I):
            continue
        sold = num(cells[2]) or 0
        if cells[1] in ("", "-") and sold == 0:
            continue
        sales.append({"type": cells[1] or "unspecified", "sold": sold})
    if len(sales) > 1:
        total = sum(s["sold"] for s in sales)
        for s in sales:
            rest = total - s["sold"]
            if s["sold"] > 0 and abs(s["sold"] - rest) < 0.01:
                sales = [x for x in sales if x is not s]
                break
    return sales


def parse_quarterly(html):
    name = re.search(r"Project Name\s*:\s*([^<]+)", html)
    reg = re.search(r"Project Registration Number\s*:\s*([^<]+)", html)
    parts = re.split(r"Financial Information for quarter ending on", html, flags=re.I)
    quarters = []
    for part in parts[1:]:
        heading = re.sub(r"<[^>]+>", " ", part[:180])
        heading = re.sub(r"\s+", " ", heading).strip()
        heading = re.split(r"Cash Inflow|Amount", heading)[0].strip(" ;")
        quarters.append({
            "quarter": heading[:80],
            "total": field(part, "Total Apartments in the colony/ project/ block/ tower"),
            "sold_reg": field(part, "Apartments sold upto the date of Registration"),
            "sales": sales_rows(part, "Apartments booked in the Quarter Ended", r"(?:Details of garages|Expenditure on Infrastructure|List of Uploaded)"),
            "plots": field(part, "Total Plots in the colony"),
            "plots_reg": field(part, "Plots sold upto the date of Registration"),
            "plot_sales": sales_rows(part, "Plots sold in the Quarter", r"(?:Details of the Booked Apartments|Details of garages|Expenditure on Infrastructure)"),
        })
    return {
        "name": name.group(1).strip() if name else "",
        "reg": reg.group(1).strip() if reg else "",
        "quarters": quarters,
    }


def rollup(quarters, total_key, reg_key, sales_key):
    known = [q for q in quarters if q[total_key] is not None]
    if not known:
        return None
    total = known[-1][total_key]
    sold_reg = known[-1][reg_key] or 0
    by_type = {}
    quarter_sums = []
    for q in quarters:
        s = sum(x["sold"] for x in q[sales_key])
        quarter_sums.append(s)
        for x in q[sales_key]:
            by_type[x["type"]] = by_type.get(x["type"], 0) + x["sold"]
    incremental = sold_reg + sum(quarter_sums)
    last = quarter_sums[-1] if quarter_sums else 0
    flag = ""
    if total <= 0 and incremental <= 0:
        sold, method = 0, "none"
    elif incremental <= total + 0.5:
        sold, method = incremental, "registration plus each quarter"
    elif last <= total + 0.5 and last >= sold_reg:
        sold, method = max(sold_reg, last), "latest quarter looked cumulative"
        flag = "quarterly sales add up to more than the total; used the latest quarter"
        by_type = {}
        for x in quarters[-1][sales_key]:
            by_type[x["type"]] = x["sold"]
    else:
        sold, method = min(total, max(sold_reg, last)), "capped"
        flag = "sales figures exceed the stated total"
    unsold = None if total is None else max(0, total - sold)
    return {
        "total": total,
        "sold_reg": sold_reg,
        "sold": sold,
        "unsold": unsold,
        "by_type": by_type,
        "method": method,
        "flag": flag,
        "as_of": known[-1]["quarter"],
        "n_quarters": len(quarters),
    }


def parse_form(html):
    """Unit count from Form A. This is inventory at registration, not unsold."""
    apartments = []
    m = re.search(r"Type of apartments to be constructed[\s\S]*?<table[^>]*>([\s\S]*?)</table>", html, re.I)
    if m:
        for row in re.findall(r"<tr[^>]*>([\s\S]*?)</tr>", m.group(1)):
            cells = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c)).strip()
                     for c in re.findall(r"<td[^>]*>([\s\S]*?)</td>", row)]
            if len(cells) < 4 or cells[0] in ("Type",):
                continue
            n = num(cells[3])
            if n:
                apartments.append({"type": cells[0], "bhk": cells[1], "carpet_sqm": num(cells[2]), "n": n})
    plots = []
    m = re.search(r"Sizes of the plots to be offered[\s\S]*?<table[^>]*>([\s\S]*?)</table>", html, re.I)
    if m:
        for row in re.findall(r"<tr[^>]*>([\s\S]*?)</tr>", m.group(1)):
            cells = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c)).strip()
                     for c in re.findall(r"<td[^>]*>([\s\S]*?)</td>", row)]
            if len(cells) < 2 or "Plot Area" in cells[0]:
                continue
            area, n = num(cells[0]), num(cells[1])
            # A single row with the whole site area is the land parcel, not plots for sale.
            if n and area and area < 2000:
                plots.append({"area_sqm": area, "n": n})
    return {"apartments": apartments, "plots": plots}


def slug(url):
    return re.sub(r"[^A-Za-z0-9._-]", "_", url.rstrip("/").split("/")[-1])[:80]


def one(project, force=False):
    rec = dict(project)
    rec.update({
        "source": "", "as_of": "", "total_apartments": None, "sold_apartments": None,
        "unsold_apartments": None, "sold_by_type": "", "total_plots": None,
        "sold_plots": None, "unsold_plots": None, "units_at_registration": None,
        "mix": "", "flag": "", "error": "",
    })
    try:
        if project["quarterly"]:
            html = fetch(project["quarterly"], CACHE / "q" / f"{slug(project['quarterly'])}.html", force=force)
            parsed = parse_quarterly(html)
            flats = rollup(parsed["quarters"], "total", "sold_reg", "sales")
            plots = rollup(parsed["quarters"], "plots", "plots_reg", "plot_sales")
            rec["source"] = "quarterly progress"
            if flats and flats["total"]:
                rec.update({
                    "as_of": flats["as_of"],
                    "total_apartments": flats["total"],
                    "sold_apartments": flats["sold"],
                    "unsold_apartments": flats["unsold"],
                    "sold_by_type": "; ".join(f"{k}: {v:g}" for k, v in flats["by_type"].items() if v),
                    "flag": flats["flag"],
                })
            if plots and plots["total"]:
                # Promoters sometimes type the site area (sq m) into "total plots".
                if plots["total"] != int(plots["total"]):
                    rec["flag"] = (rec["flag"] + "; " if rec["flag"] else "") + "plot total is a land area, not a plot count"
                else:
                    rec.update({
                        "total_plots": plots["total"],
                        "sold_plots": plots["sold"],
                        "unsold_plots": plots["unsold"],
                        "as_of": rec["as_of"] or plots["as_of"],
                        "flag": rec["flag"] or plots["flag"],
                    })
            if not rec["source"] or (rec["total_apartments"] is None and rec["total_plots"] is None):
                rec["source"] = "quarterly progress, no unit count"
        elif project["preview"]:
            html = fetch(project["preview"], CACHE / "form" / f"{slug(project['preview'])}.html", force=force)
            form = parse_form(html)
            n = sum(a["n"] for a in form["apartments"])
            rec["source"] = "form A at registration, sales not filed"
            rec["units_at_registration"] = n or None
            rec["total_apartments"] = n or None
            rec["mix"] = "; ".join(f"{a['bhk']} BHK x {a['n']:g}" for a in form["apartments"] if a["n"])
            if form["plots"]:
                rec["total_plots"] = sum(p["n"] for p in form["plots"])
                rec["mix"] = (rec["mix"] + "; " if rec["mix"] else "") + f"plots x {rec['total_plots']:g}"
        else:
            rec["source"] = "no public filing link"
    except Exception as e:
        rec["error"] = str(e)[:180]
        rec["source"] = rec["source"] or "fetch failed"
    return rec


def main():
    CACHE.mkdir(parents=True, exist_ok=True)
    html = fetch(LIST_URL, REG_HTML, timeout=90)
    pool = ongoing(projects_from(html))
    print(f"ongoing Guwahati projects {len(pool)}", flush=True)
    done = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = [ex.submit(one, p) for p in pool]
        for i, fut in enumerate(as_completed(futs), 1):
            done.append(fut.result())
            if i % 50 == 0 or i == len(futs):
                print(f"{i}/{len(futs)}", flush=True)
    done.sort(key=lambda r: -(r["unsold_apartments"] or 0))
    fields = ["reg", "name", "promoter", "location", "district", "approved", "expiry",
              "source", "as_of", "total_apartments", "sold_apartments", "unsold_apartments",
              "sold_by_type", "total_plots", "sold_plots", "unsold_plots",
              "units_at_registration", "mix", "flag", "error", "quarterly", "preview"]
    out = ROOT / "guwahati_unsold.csv"
    with out.open("w", newline="") as f:
        w = csv.DictWriter(f, fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(done)
    (ROOT / "guwahati_unsold.json").write_text(json.dumps(done, indent=1))
    with_unsold = [r for r in done if r["unsold_apartments"] is not None]
    print("with an unsold figure", len(with_unsold),
          "unsold apartments", sum(r["unsold_apartments"] for r in with_unsold),
          "unsold plots", sum(r["unsold_plots"] or 0 for r in done))
    print("wrote", out)


if __name__ == "__main__":
    main()
