"""Asking prices by bedroom, from Magicbricks project pages.

A price is kept only when the page's RERA number is the same registration
as the filing. 99acres and Housing.com did not return these pages.
"""

import json
import re
import time
from pathlib import Path

from curl_cffi import requests

ROOT = Path(__file__).parent
INV = ROOT / "site" / "inventory.js"
OUT = ROOT / "site" / "asking.json"
CACHE = ROOT / "cache" / "asking_fetch.json"
CITY = "2280"


def load_inventory():
    text = INV.read_text()
    return json.loads(text.split("=", 1)[1].strip().rstrip(";"))


def norm_reg(value):
    return re.sub(r"\s+", " ", (value or "").upper()).strip()


def tokens(value):
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).split()


def same_project(filed, suggested):
    left, right = tokens(filed), tokens(suggested)
    if not left or not right:
        return False
    if left == right:
        return True
    return len(left) >= 2 and all(token in right for token in left)


def slug(result):
    parts = [re.sub(r"[^a-z0-9]+", "-", part.lower()).strip("-") for part in result.split(",")]
    return "-".join(part for part in parts if part)


def project_url(result, psmid):
    token = ("MB" + str(psmid)).encode().hex()
    return f"https://www.magicbricks.com/{slug(result)}-pdpid-{token}"


def configs_from(pricing):
    grouped = {}
    for key, rows in (pricing or {}).items():
        if key == "All":
            continue
        match = re.match(r"(\d+)\s*BHK", key or "")
        if not match:
            continue
        bhk = match.group(1)
        bucket = grouped.setdefault(bhk, {"bhk": bhk, "mins": [], "maxs": [], "listed": 0})
        for row in rows or []:
            bucket["listed"] += 1
            low, high = row.get("minPriceD"), row.get("maxPriceD")
            if isinstance(low, (int, float)) and low > 0:
                bucket["mins"].append(int(low))
            if isinstance(high, (int, float)) and high > 0:
                bucket["maxs"].append(int(high))
    configs = []
    for bhk in sorted(grouped, key=int):
        bucket = grouped[bhk]
        configs.append({
            "bhk": bhk,
            "min": min(bucket["mins"]) if bucket["mins"] else None,
            "max": max(bucket["maxs"]) if bucket["maxs"] else None,
            "listed": bucket["listed"],
        })
    return configs


def main():
    rows = load_inventory()
    by_name = {}
    for row in rows:
        units = [u for u in (row.get("units") or []) if str(u.get("bhk") or "").isdigit() and 1 <= int(u["bhk"]) <= 9]
        if not units or not row.get("name"):
            continue
        by_name.setdefault(row["name"].strip(), set()).add(norm_reg(row["reg"]))
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    session = requests.Session()
    matched = 0
    for index, (name, regs) in enumerate(sorted(by_name.items()), start=1):
        if cache.get(name, {}).get("done"):
            matched += len(cache[name].get("hits") or {})
            continue
        try:
            found = fetch_name(session, name, regs)
        except Exception as exc:
            print("error", name, type(exc).__name__, flush=True)
            time.sleep(2)
            continue
        cache[name] = {"done": True, "hits": found}
        matched += len(found)
        CACHE.write_text(json.dumps(cache))
        if index % 20 == 0 or found:
            write_output(cache)
            print(f"{index}/{len(by_name)} {name} -> {len(found)}", flush=True)
        time.sleep(0.4)
    write_output(cache)
    projects = json.loads(OUT.read_text())["projects"]
    print("projects", len(projects), "priced", sum(1 for item in projects.values() if any(c.get("min") for c in item["configs"])))


def fetch_name(session, name, regs):
    time.sleep(0.35)
    suggested = session.get(
        "https://www.magicbricks.com/mbutility/homepageAutoSuggest",
        params={"searchtxt": name, "city": CITY},
        impersonate="chrome",
        timeout=25,
    )
    if suggested.status_code != 200:
        return {}
    body = suggested.json()
    hits = {}
    seen = set()
    for item in ((body.get("locationMap") or {}).get("PROJECT") or [])[:4]:
        if not same_project(name, item.get("psmName") or item.get("result") or ""):
            continue
        psmid = item.get("rfnum")
        result = item.get("result") or ""
        if not psmid or psmid in seen:
            continue
        seen.add(psmid)
        time.sleep(0.35)
        page = session.get(project_url(result, psmid), impersonate="chrome", timeout=30)
        if page.status_code != 200 or "SERVER_PRELOADED_STATE_" not in page.text:
            continue
        match = re.search(r"window\.SERVER_PRELOADED_STATE_\s*=\s*(\{.*?\})\s*;\s*</script>", page.text, re.S)
        if not match:
            continue
        data = json.loads(match.group(1))
        detail = ((data.get("projectDetailData") or {}).get("prjMobileBean") or {}).get("detailBean") or {}
        numbers = [norm_reg(detail.get("reraId"))]
        numbers += [norm_reg(item) for item in (detail.get("reraIdList") or [])]
        numbers = [item for item in numbers if item]
        configs = configs_from(((data.get("projectPageSeoStaticData") or {}).get("pdpUnitPricing")))
        if not configs:
            continue
        for reg in regs:
            if reg in numbers:
                hits[reg] = {"name": name, "configs": configs}
    return hits


def write_output(cache):
    projects = {}
    for entry in cache.values():
        for reg, hit in (entry.get("hits") or {}).items():
            projects[reg] = hit
    OUT.write_text(json.dumps({
        "source": "Magicbricks",
        "note": "Advertised asking prices. Kept only when the listing RERA number is the filing.",
        "projects": projects,
    }, separators=(",", ":")))


if __name__ == "__main__":
    main()
