#!/usr/bin/env python3
"""Refresh Guwahati filings and re-read only the projects that changed.

The register and each filing page are fetched again. A project is re-read,
including the model step, when its filed numbers, links, or page bytes differ
from the last successful run. The first run records that baseline and re-reads
only projects whose numbers already differ from the published inventory.
"""

import argparse
import hashlib
import json
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fetch_guwahati import CACHE, LIST_URL, REG_HTML, fetch, one, ongoing, projects_from, slug

ROOT = Path(__file__).parent
INV = ROOT / "site" / "inventory.js"
PAGE = ROOT / "site" / "index.html"
STATE = CACHE / "daily-state.json"
IST = ZoneInfo("Asia/Kolkata")
DASH = "\u2013"
FACT_KEYS = (
    "completion", "completion_as_of", "infra_pct", "infra_as_of", "money",
    "nocs", "units", "certs", "land", "land_as_of", "land_note",
    "cases", "cases_as_of", "cases_note", "missing",
)
COMPARE_KEYS = (
    "name", "promoter", "location", "district", "approved", "expiry", "source",
    "quarter", "total", "sold", "unsold", "sold_by_type", "plots", "plots_sold",
    "plots_unsold", "registered_units", "mix", "flag", "form_url", "quarter_url",
)
COMMERCIAL = re.compile(r"shop|office|commercial|showroom", re.I)
RESIDENTIAL = re.compile(r"apartment|appart|flat|bhk|residential|duplex|villa", re.I)


def load_inventory():
    text = INV.read_text()
    return json.loads(text.split("=", 1)[1].strip().rstrip(";"))


def save_inventory(rows):
    tmp = INV.with_suffix(".js.tmp")
    tmp.write_text("window.INVENTORY = " + json.dumps(rows, ensure_ascii=False) + ";\n")
    tmp.replace(INV)


def whole(value):
    if value is None or value == "":
        return None
    number = float(value)
    if abs(number - round(number)) < 1e-6:
        return int(round(number))
    return round(number, 2)


def quarter_label(as_of):
    text = as_of or ""
    months = re.search(
        r"(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)\s*[-–/]\s*"
        r"(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)",
        text,
        re.I,
    )
    year = re.search(r"(20\d{2})", text)
    if not months or not year:
        return re.sub(r"\s+", " ", text).strip()
    start, end = months.group(1).upper()[:3], months.group(2).upper()[:3]
    label = {
        ("JAN", "MAR"): f"Jan{DASH}Mar",
        ("APR", "JUN"): f"Apr{DASH}Jun",
        ("JUL", "SEP"): f"Jul{DASH}Sep",
        ("OCT", "DEC"): f"Oct{DASH}Dec",
    }.get((start, end), f"{start.title()}{DASH}{end.title()}")
    return f"{label} {year.group(1)}"


def file_sha(url, folder):
    if not url:
        return ""
    path = CACHE / folder / f"{slug(url)}.html"
    if not path.exists():
        return ""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def blank_row():
    return {
        "duplicate": "",
        "area": "",
        "area_source": "",
        "lat": None,
        "lng": None,
        "handover": "",
        "builder_n": 0,
        "builder_oc": 0,
        "popularity": None,
        "completion": None,
        "completion_as_of": "",
        "infra_pct": None,
        "infra_as_of": "",
        "money": None,
        "nocs": [],
        "units": [],
        "certs": {"architect": False, "engineer": False, "encumbrance": False, "litigation": False, "jamabandi": False},
        "land": None,
        "land_as_of": "",
        "land_note": "",
        "cases": None,
        "cases_as_of": "",
        "cases_note": "",
        "missing": [],
    }


def stock_of(rec):
    source = rec.get("source") or ""
    if source.startswith("form A"):
        return "registered"
    if rec.get("total_apartments") is None and rec.get("units_at_registration") is None and not rec.get("total_plots"):
        return "uncounted"
    kinds = rec.get("sold_by_type") or ""
    if COMMERCIAL.search(kinds) and not RESIDENTIAL.search(kinds):
        return "commercial"
    return "flats"


def project_fields(rec):
    total = whole(rec.get("total_apartments"))
    registered = whole(rec.get("units_at_registration"))
    if (rec.get("source") or "").startswith("form A"):
        total = registered
    return {
        "name": rec.get("name") or "",
        "promoter": rec.get("promoter") or "",
        "location": rec.get("location") or "",
        "district": rec.get("district") or "",
        "approved": rec.get("approved") or "",
        "expiry": rec.get("expiry") or "",
        "source": rec.get("source") or "",
        "quarter": quarter_label(rec.get("as_of") or ""),
        "total": total,
        "sold": whole(rec.get("sold_apartments")),
        "unsold": whole(rec.get("unsold_apartments")),
        "sold_by_type": rec.get("sold_by_type") or "",
        "plots": whole(rec.get("total_plots")),
        "plots_sold": whole(rec.get("sold_plots")),
        "plots_unsold": whole(rec.get("unsold_plots")),
        "registered_units": registered,
        "mix": rec.get("mix") or "",
        "flag": rec.get("flag") or "",
        "form_url": rec.get("preview") or "",
        "quarter_url": rec.get("quarterly") or "",
    }


def snapshot(row):
    return {key: row.get(key) if row.get(key) is not None else ("" if key not in {
        "total", "sold", "unsold", "plots", "plots_sold", "plots_unsold", "registered_units",
    } else None) for key in COMPARE_KEYS}


def changed_keys(before, after):
    return [key for key in COMPARE_KEYS if before.get(key) != after.get(key)]


def apply_fields(row, fields, stock):
    row.update(fields)
    if not row.get("stock"):
        row["stock"] = stock


def keep_previous_facts(row, facts):
    for key in FACT_KEYS:
        new = facts.get(key)
        old = row.get(key)
        if new in (None, "", [], {}) and old not in (None, "", [], {}):
            facts[key] = old


def place_missing(rows):
    """Fill a locality and a map pin for projects that do not have one yet.

    Existing names and addresses stay as published. A repeated registration
    string is left untouched by the register lookup in place_areas.
    """
    from collections import Counter

    from place_areas import CACHE as GEO
    from place_areas import fallback_area, geocode, named_area

    for row in rows:
        if row.get("area"):
            continue
        area = named_area(row.get("location") or "")
        if area:
            row["area"] = area
            row["area_source"] = "locality"
    counts = Counter((row.get("area") or fallback_area(row.get("location") or "")) for row in rows)
    for row in rows:
        if row.get("area"):
            continue
        area = fallback_area(row.get("location") or "")
        if area and counts[area] >= 2:
            row["area"] = area
            row["area_source"] = "address"
    cache = json.loads(GEO.read_text()) if GEO.exists() else {}
    for name in sorted({row.get("area") or "" for row in rows}):
        if name and name not in cache:
            geocode(name, cache)
    GEO.parent.mkdir(parents=True, exist_ok=True)
    GEO.write_text(json.dumps(cache, indent=1))
    for row in rows:
        if row.get("lat") is not None:
            continue
        hit = cache.get(row.get("area") or "")
        if not hit:
            continue
        row["lat"] = hit["lat"]
        row["lng"] = hit["lng"]


def stamp_read_date(when):
    label = f"read {when.strftime('%-d %B %Y')}"
    updated = ROOT / "site" / "updated.json"
    updated.write_text(json.dumps({"read": label[5:]}) + "\n")
    if not PAGE.exists():
        return
    text = PAGE.read_text()
    fresh = re.sub(
        r"read \d{1,2} [A-Z][a-z]+ \d{4}",
        label,
        text,
        count=1,
    )
    if fresh != text:
        PAGE.write_text(fresh)


def page_changed(previous, current):
    # An empty baseline means that file had not been hashed yet, not that the filing changed.
    if not previous or not current:
        return False
    return previous != current


def refresh_rows(force):
    fetch(LIST_URL, REG_HTML, timeout=90, force=force)
    pool = ongoing(projects_from(REG_HTML.read_text(errors="ignore")))
    from concurrent.futures import ThreadPoolExecutor, as_completed
    found = []
    with ThreadPoolExecutor(max_workers=4) as pool_ex:
        futures = [pool_ex.submit(one, project, force) for project in pool]
        for fut in as_completed(futures):
            found.append(fut.result())
    return found


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="Compare cached filings and print diffs. Do not write or call the model.")
    args = parser.parse_args()
    rows = load_inventory()
    by_reg = {row["reg"]: row for row in rows}
    print(f"inventory {len(rows)}", flush=True)
    fresh = refresh_rows(force=not args.check)
    print(f"ongoing filings {len(fresh)}", flush=True)
    if not args.check and len(fresh) < int(len(rows) * 0.8):
        raise SystemExit(f"refusing to update: only {len(fresh)} filings came back, inventory has {len(rows)}")

    state = {}
    if STATE.exists():
        state = json.loads(STATE.read_text())
    first_run = not state
    fresh_ok = []
    failed = set()
    for rec in fresh:
        if rec.get("error"):
            print(f"skip {rec.get('reg')} {rec['error']}", flush=True)
            failed.add(rec.get("reg"))
            continue
        fresh_ok.append(rec)
    fresh_by_reg = defaultdict(list)
    for rec in fresh_ok:
        fresh_by_reg[rec["reg"]].append(rec)
    inv_by_reg = defaultdict(list)
    for row in rows:
        inv_by_reg[row["reg"]].append(row)
    # A repeated registration string is a wrapped cell, not two edits of one project.
    ambiguous = {
        reg for reg in set(fresh_by_reg) | set(inv_by_reg)
        if len(fresh_by_reg.get(reg, [])) > 1 or len(inv_by_reg.get(reg, [])) > 1
    }
    if ambiguous:
        print(f"left unchanged, registration repeats {len(ambiguous)}", flush=True)

    next_state = {}
    changed = []
    added = []
    for reg, recs in fresh_by_reg.items():
        if reg in ambiguous or reg in failed:
            if reg in state:
                next_state[reg] = state[reg]
            elif reg in inv_by_reg:
                next_state[reg] = {"fields": snapshot(inv_by_reg[reg][0]), "form": "", "quarter": ""}
            continue
        rec = recs[0]
        fields = project_fields(rec)
        digest = {
            "fields": fields,
            "form": file_sha(fields["form_url"], "form"),
            "quarter": file_sha(fields["quarter_url"], "q"),
        }
        next_state[reg] = digest
        previous = state.get(reg)
        row = by_reg.get(reg)
        field_diff = changed_keys(snapshot(row), fields) if row else list(COMPARE_KEYS)
        page_diff = bool(previous) and (
            page_changed(previous.get("form"), digest["form"]) or page_changed(previous.get("quarter"), digest["quarter"])
        )
        if row is None:
            added.append(reg)
            row = blank_row()
            row["reg"] = reg
            row["stock"] = stock_of(rec)
            apply_fields(row, fields, row["stock"])
            rows.append(row)
            by_reg[reg] = row
            changed.append(reg)
            continue
        if field_diff or page_diff:
            if field_diff:
                print(f"diff {reg} {', '.join(field_diff)}", flush=True)
            else:
                print(f"diff {reg} filing page", flush=True)
            apply_fields(row, fields, row.get("stock") or stock_of(rec))
            changed.append(reg)

    removed = [
        reg for reg in inv_by_reg
        if reg not in next_state and reg not in failed and reg not in ambiguous
    ]
    if not args.check:
        gone = set(removed)
        rows = [row for row in rows if row["reg"] not in gone]
    if removed:
        print(f"left the ongoing list {len(removed)}", flush=True)
    print(f"added {len(added)} changed {len(changed)}", flush=True)

    if args.check:
        return

    save_inventory(rows)
    if changed:
        from buyer_facts import apply_models, load_env, prepare_one, stamp
        key = ""
        env_path = ROOT / ".env"
        if env_path.exists():
            key = load_env().get("GOOGLE_API_KEY", "")
        else:
            print("no .env, model reads skipped", flush=True)
        chosen = [by_reg[reg] for reg in changed if reg in by_reg and reg not in set(removed)]
        # Reload so by_reg points at the saved list after removals.
        rows = load_inventory()
        by_reg = {row["reg"]: row for row in rows}
        chosen = [by_reg[reg] for reg in changed if reg in by_reg]
        for i, row in enumerate(chosen, 1):
            print(f"reading {i}/{len(chosen)} {row['name']}", flush=True)
            try:
                facts = prepare_one(row)
                if key:
                    apply_models(facts, key)
                keep_previous_facts(row, facts)
                stamp(row, facts)
                save_inventory(rows)
            except Exception as exc:
                print(f"read failed {row.get('name')} {type(exc).__name__}", flush=True)
    from handover import main as handover_main
    handover_main()
    rows = load_inventory()
    place_missing(rows)
    save_inventory(rows)
    try:
        from geocode_addresses import refresh
        refresh(rows)
    except Exception:
        print("address geocode skipped", flush=True)
    CACHE.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(next_state))
    try:
        from asking_prices import main as prices_main
        prices_main()
    except Exception as exc:
        print(f"asking prices skipped {type(exc).__name__}", flush=True)
    stamp_read_date(datetime.now(IST))
    if first_run:
        print("baseline saved", flush=True)
    print("published", flush=True)


if __name__ == "__main__":
    main()
