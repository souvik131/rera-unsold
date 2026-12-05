"""Buyer facts for each Guwahati project.

Typed fields come from the registration form and the latest quarterly
return. Completion percent and the land letters are read from the uploaded
PDFs: text when the file has it, otherwise Gemini. Construction letters use
Gemini 3.8 Flash. The non-encumbrance and no-litigation certificates use
Gemini 4 Argon.
"""

import base64
import json
import re
import subprocess
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).parent
CACHE = ROOT / "cache"
DOCS = CACHE / "docs"
READS = CACHE / "buyer_read"
INV = ROOT / "site" / "inventory.js"
ASOF = date(2026, 12, 1)
UA = "guwahati-rera-map/1.0 (personal research of public Assam RERA filings)"

FLASH = "gemini-3.8-flash"
ARGON = "gemini-4-argon"
# USD per 1M tokens. Flash price holds through 31 Dec 2026. Argon price is from 1 Dec 2026.
# Output includes thinking tokens.
PRICES = {FLASH: (0.75, 3.75), ARGON: (4.0, 20.0)}
SPEND = []

NOC_KEYS = [
    ("Roads", r"ROAD"),
    ("Water", r"WATER"),
    ("Electricity", r"ELECTRIC"),
    ("Sewage", r"SEW"),
    ("Storm water", r"STORM"),
    ("Fire", r"FIRE"),
]


def load_env():
    env = {}
    for line in (ROOT / ".env").read_text().splitlines():
        if not line.strip() or line.strip().startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        env[name.strip()] = value.strip().strip('"').strip("'")
    return env


def load_inventory():
    text = INV.read_text()
    return json.loads(text.split("=", 1)[1].strip().rstrip(";"))


def save_inventory(rows):
    INV.write_text("window.INVENTORY = " + json.dumps(rows, ensure_ascii=False) + ";\n")


def slug(url):
    return re.sub(r"[^A-Za-z0-9._-]", "_", (url or "").rstrip("/").split("/")[-1])[:80]


def html_of(folder, url):
    if not url:
        return ""
    path = CACHE / folder / f"{slug(url)}.html"
    if path.exists() and path.stat().st_size > 500:
        return path.read_text(errors="ignore")
    return ""


def cells(row):
    found = []
    for cell in re.findall(r"<td[^>]*>([\s\S]*?)</td>", row, re.I):
        text = re.sub(r"<[^>]+>", " ", cell)
        text = re.sub(r"\s+", " ", text).strip()
        found.append(text)
    return found


def rows_of(chunk):
    return re.findall(r"<tr[^>]*>([\s\S]*?)</tr>", chunk, re.I)


def num(value):
    if value is None:
        return None
    cleaned = str(value).replace(",", "").strip()
    m = re.search(r"-?\d+(?:\.\d+)?", cleaned)
    if not m:
        return None
    return float(m.group(0))


def date_key(value):
    m = re.fullmatch(r"(\d{2})[-/](\d{2})[-/](\d{4})", value or "")
    if not m:
        return (0, 0, 0)
    d, month, year = (int(part) for part in m.groups())
    return (year, month, d)


def yes_no(text):
    t = (text or "").upper()
    if re.search(r"\bYES\b|OBTAINED|GRANTED", t) and not re.search(r"NOT OBTAINED|YET TO|NOT BEEN", t):
        return "Yes"
    if re.search(r"\bNO\b|APPLIED|YET TO|NOT APPLIED|HAVE NOT", t):
        return "No"
    return "Not stated"


def nocs_of(html):
    found = {}
    chunk = re.search(r"Approvals/ NOCs from various agencies([\s\S]{0,6000}?)</table>", html, re.I)
    if chunk:
        for row in rows_of(chunk.group(1)):
            cols = cells(row)
            if len(cols) < 3 or cols[0].upper() in ("FACILITY", ""):
                continue
            found[cols[0].upper()] = yes_no(cols[2])
    fire = None
    stat = re.search(r"Statutory Approvals([\s\S]{0,4000}?)</table>", html, re.I)
    if stat:
        for row in rows_of(stat.group(1)):
            cols = cells(row)
            if len(cols) >= 2 and re.search(r"FIRE", cols[0], re.I):
                fire = yes_no(cols[1])
    out = []
    for label, pat in NOC_KEYS:
        status = "Not stated"
        for name, value in found.items():
            if re.search(pat, name):
                status = value
                break
        if label == "Fire" and fire and status != "Yes":
            status = fire
        out.append({"name": label, "status": status})
    return out


def units_of(html):
    chunk = re.search(r"Type of apartments to be constructed([\s\S]{0,5000}?)</table>", html, re.I)
    if not chunk:
        return []
    units = []
    for row in rows_of(chunk.group(1)):
        cols = cells(row)
        if len(cols) < 4 or re.search(r"type of bhk|^type$", cols[0], re.I):
            continue
        count = num(cols[3])
        carpet = num(cols[2]) if len(cols) > 2 else None
        if not count:
            continue
        units.append({
            "label": cols[0],
            "bhk": cols[1],
            "carpet": carpet,
            "count": int(count) if count == int(count) else count,
            "towers": num(cols[4]) if len(cols) > 4 else None,
        })
    return units


def amount_in(chunk, label):
    m = re.search(re.escape(label) + r"</td>\s*<td[^>]*>\s*([^<]*)", chunk, re.I)
    return num(m.group(1)) if m else None


def money_of(html):
    parts = re.split(r"Financial Information for quarter ending on", html, flags=re.I)
    latest = None
    as_of = ""
    for part in parts[1:]:
        if "Amount collected from allottees" not in part:
            continue
        heading = re.sub(r"<[^>]+>", " ", part[:160])
        heading = re.sub(r"\s+", " ", heading).strip()
        collected = amount_in(part, "Amount collected from allottees against booked plots and/or apartments")
        built = (
            amount_in(part, "Expenditure on construction of apartments")
            or amount_in(part, "Cost of construction of apartments")
            or 0
        )
        infra = (
            amount_in(part, "Expenditure on infrastructure & other structure")
            or amount_in(part, "Cost of infrastructure & other structure")
            or 0
        )
        latest = (collected, built + infra)
        dated = re.search(r"\d{2}/\d{2}/\d{4}", heading)
        as_of = dated.group(0) if dated else ""
    if not latest or latest[0] is None:
        return None
    collected, spent = latest
    if collected < 1 and spent < 1:
        level, note = "green", "Little has been collected from buyers, and little is recorded as spent."
    elif collected < 1:
        level, note = "green", f"{spent:.1f} lakh spent on the building, with under 1 lakh collected from buyers."
    else:
        ratio = spent / collected
        if ratio >= 0.75:
            level = "green"
        elif ratio >= 0.40:
            level = "yellow"
        else:
            level = "red"
        note = f"{spent:.1f} lakh spent on construction and infrastructure against {collected:.1f} lakh collected from buyers."
    return {"level": level, "collected": collected, "spent": spent, "as_of": as_of, "note": note}


def documents(html):
    found = []
    for row in rows_of(html):
        href = re.search(r"href=['\"](https?://[^'\"]+)['\"]", row, re.I)
        if not href:
            continue
        cols = cells(row)
        if not cols:
            continue
        desc = max(cols, key=len)
        dated = next((c for c in cols if re.fullmatch(r"\d{2}-\d{2}-\d{4}", c)), "")
        found.append({"desc": desc.upper(), "date": dated, "url": href.group(1)})
    return found


def latest(docs, pattern):
    matched = [d for d in docs if re.search(pattern, d["desc"])]
    if not matched:
        return None
    matched.sort(key=lambda d: date_key(d["date"]))
    return matched[-1]


def doc_id(url):
    return slug(url) or "doc"


def download(url):
    dest = DOCS / f"{doc_id(url)}.pdf"
    if dest.exists() and dest.stat().st_size > 1000:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as res:
        data = res.read()
    if data[:4] != b"%PDF" and b"%PDF" not in data[:20]:
        dest.write_bytes(data)
        return dest
    dest.write_bytes(data)
    return dest


def pdf_text(path):
    try:
        out = subprocess.run(["pdftotext", "-q", str(path), "-"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return out.stdout or ""


def percents(text):
    vals = []
    for raw in re.findall(r"(\d{1,3}(?:\.\d+)?)\s*%", text):
        value = float(raw)
        if 0 <= value <= 100:
            vals.append(value)
    return vals


def read_progress(text):
    vals = percents(text)
    if not vals:
        return None
    dates = re.findall(r"\d{2}[-/]\d{2}[-/]\d{4}", text)
    return {"pct": int(vals[-1]) if vals[-1] == int(vals[-1]) else round(vals[-1], 1), "as_of": dates[-1] if dates else "", "source": "text"}


def read_free(text):
    if re.search(r"free from (?:all )?encumbrances", text, re.I):
        return {"status": "free", "source": "text", "note": "The certificate says the land is free from encumbrances."}
    if re.search(r"encumbrance|mortgage", text, re.I) and len(text) > 80:
        return {"status": "charged", "source": "text", "note": "The certificate records an encumbrance."}
    return None


def read_case(text):
    if re.search(r"no litigation is pending|no case is pending|nil litigation", text, re.I):
        dates = re.findall(r"\d{2}[-/]\d{2}[-/]\d{4}", text)
        return {"status": "none", "as_of": dates[-1] if dates else "", "source": "text", "note": "The certificate says no litigation is pending."}
    if re.search(r"litigation is pending|case is pending|suit is pending", text, re.I):
        return {"status": "pending", "as_of": "", "source": "text", "note": "The certificate says a case is pending."}
    return None


def gemini(key, model, pdf, prompt):
    body = {
        "contents": [{
            "parts": [
                {"inline_data": {"mime_type": "application/pdf", "data": base64.b64encode(pdf).decode()}},
                {"text": prompt},
            ]
        }],
        "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
    }
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as res:
            payload = json.loads(res.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace").replace(key, "")
        message = ""
        try:
            message = json.loads(detail).get("error", {}).get("message", "")
        except json.JSONDecodeError:
            message = detail
        raise RuntimeError(f"HTTP {exc.code}: {message[:240]}") from exc
    text = payload["candidates"][0]["content"]["parts"][0]["text"]
    return json.loads(text), payload.get("usageMetadata") or {}


PROGRESS_PROMPT = (
    "Read this construction certificate. Reply with JSON only: "
    '{"pct": number or null, "as_of": "DD-MM-YYYY or empty", "note": "one sentence"}. '
    "pct is the latest percent of work done, between 0 and 100. "
    "If several quarters are listed, use the latest quarter. Use null when no percent can be read."
)
FREE_PROMPT = (
    "Read this non-encumbrance certificate. Reply with JSON only: "
    '{"status": "free" or "charged" or "unreadable", "as_of": "DD-MM-YYYY or empty", "note": "one sentence"}. '
    "status is free only when the land is stated free of encumbrances. "
    "status is charged when a mortgage or other charge is recorded."
)
CASE_PROMPT = (
    "Read this no-litigation certificate, including text that is rotated. Reply with JSON only: "
    '{"status": "none" or "pending" or "unreadable", "as_of": "DD-MM-YYYY or empty", "note": "one sentence"}. '
    "status is none only when no litigation is pending. as_of is the end of the period searched."
)


def cached_read(url):
    path = READS / f"{doc_id(url)}.json"
    if path.exists():
        return json.loads(path.read_text())
    return None


def store_read(url, result):
    READS.mkdir(parents=True, exist_ok=True)
    (READS / f"{doc_id(url)}.json").write_text(json.dumps(result))


def note_spend(model, usage):
    incoming = int(usage.get("promptTokenCount") or 0)
    thoughts = int(usage.get("thoughtsTokenCount") or 0)
    outgoing = int(usage.get("candidatesTokenCount") or 0) + thoughts
    price_in, price_out = PRICES[model]
    dollars = incoming * price_in / 1_000_000 + outgoing * price_out / 1_000_000
    SPEND.append({"model": model, "in": incoming, "out": outgoing, "thoughts": thoughts, "usd": dollars})
    print(f"  {model} in {incoming} out {outgoing} thoughts {thoughts} ${dollars:.4f}", flush=True)
    return dollars


def spend_summary():
    by_model = {}
    for item in SPEND:
        slot = by_model.setdefault(item["model"], {"calls": 0, "in": 0, "out": 0, "thoughts": 0, "usd": 0.0})
        slot["calls"] += 1
        slot["in"] += item["in"]
        slot["out"] += item["out"]
        slot["thoughts"] += item["thoughts"]
        slot["usd"] += item["usd"]
    total = sum(item["usd"] for item in SPEND)
    print(f"spent ${total:.4f} on {len(SPEND)} calls", flush=True)
    for model, slot in by_model.items():
        print(
            f"  {model}: {slot['calls']} calls, in {slot['in']}, out {slot['out']} "
            f"(thoughts {slot['thoughts']}), ${slot['usd']:.4f}",
            flush=True,
        )
    return total


def ask(key, model, url, prompt, accept):
    saved = cached_read(url)
    if saved and "error" not in saved:
        return saved
    path = download(url)
    data = path.read_bytes()
    result = {"error": "not a pdf"}
    if data[:5].startswith(b"%PDF") or b"%PDF" in data[:20]:
        for attempt in range(5):
            try:
                result, usage = gemini(key, model, data, prompt)
                if isinstance(result, dict):
                    note_spend(model, usage)
                else:
                    result = {"error": "model did not return a JSON object"}
                break
            except Exception as exc:
                result = {"error": str(exc)[:240]}
                if "limit: 0" in result["error"]:
                    break
                if "429" in result["error"] or "503" in result["error"]:
                    time.sleep(8 * (attempt + 1))
                    continue
                break
    if accept(result):
        result["source"] = "model"
        store_read(url, result)
        time.sleep(2)
    elif result.get("error") and result["error"] != "not a pdf":
        time.sleep(2)
    return result


def missing_of(facts):
    """Gaps the certificate count does not already show.

    A certificate that was never uploaded is visible in the certificate
    total. An empty unit table is a description gap, not a missing letter.
    """
    missing = []
    if facts["certs"]["architect"] and facts["completion"] is None:
        missing.append("A readable completion percent")
    if facts["certs"]["engineer"] and facts["infra_pct"] is None:
        missing.append("A readable infrastructure percent")
    if facts["certs"]["encumbrance"] and facts["land"] is None:
        missing.append("A readable non-encumbrance certificate")
    if facts["certs"]["litigation"] and facts["cases"] is None:
        missing.append("A readable no-litigation certificate")
    if not facts["money"]:
        missing.append("Quarterly cash figures")
    return missing


def blank():
    return {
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


def apply_html(row):
    facts = blank()
    form = html_of("form", row.get("form_url"))
    quarter = html_of("q", row.get("quarter_url"))
    facts["nocs"] = nocs_of(form) if form else []
    facts["units"] = units_of(form) if form else []
    facts["money"] = money_of(quarter) if quarter else None
    docs = documents(form) + documents(quarter)
    picked = {
        "architect": latest(docs, r"ARCHITECT"),
        "engineer": latest(docs, r"ENGINEER"),
        "encumbrance": latest(docs, r"NON ENCUMBRANCE"),
        "litigation": latest(docs, r"LITIGATION"),
        "jamabandi": latest(docs, r"JAMABANDI"),
    }
    for key, doc in picked.items():
        facts["certs"][key] = bool(doc)
    facts["_docs"] = {k: v for k, v in picked.items() if v}
    return facts


def apply_text(facts):
    docs = facts.get("_docs") or {}
    for kind, reader in (("architect", read_progress), ("engineer", read_progress)):
        doc = docs.get(kind)
        if not doc:
            continue
        try:
            path = download(doc["url"])
        except Exception:
            continue
        got = reader(pdf_text(path))
        if not got:
            continue
        if kind == "architect":
            facts["completion"] = got["pct"]
            facts["completion_as_of"] = got["as_of"] or doc["date"]
        else:
            facts["infra_pct"] = got["pct"]
            facts["infra_as_of"] = got["as_of"] or doc["date"]
    for kind, reader, status_key, date_key_name, note_key in (
        ("encumbrance", read_free, "land", "land_as_of", "land_note"),
        ("litigation", read_case, "cases", "cases_as_of", "cases_note"),
    ):
        doc = docs.get(kind)
        if not doc:
            continue
        try:
            path = download(doc["url"])
        except Exception:
            continue
        got = reader(pdf_text(path))
        if not got:
            continue
        facts[status_key] = got["status"]
        facts[date_key_name] = got.get("as_of") or doc["date"]
        facts[note_key] = got["note"]


def apply_models(facts, key):
    docs = facts.get("_docs") or {}
    if facts["completion"] is None and docs.get("architect"):
        got = ask(key, FLASH, docs["architect"]["url"], PROGRESS_PROMPT, lambda r: "pct" in r)
        if got.get("error"):
            print("architect read failed", got["error"], flush=True)
        if got.get("pct") is not None:
            facts["completion"] = got["pct"]
            facts["completion_as_of"] = got.get("as_of") or docs["architect"]["date"]
    if facts["infra_pct"] is None and docs.get("engineer"):
        got = ask(key, FLASH, docs["engineer"]["url"], PROGRESS_PROMPT, lambda r: "pct" in r)
        if got.get("error"):
            print("engineer read failed", got["error"], flush=True)
        if got.get("pct") is not None:
            facts["infra_pct"] = got["pct"]
            facts["infra_as_of"] = got.get("as_of") or docs["engineer"]["date"]
    if facts["land"] is None and docs.get("encumbrance"):
        got = ask(key, ARGON, docs["encumbrance"]["url"], FREE_PROMPT, lambda r: r.get("status") in ("free", "charged", "unreadable"))
        if got.get("error"):
            print("encumbrance read failed", got["error"], flush=True)
        if got.get("status"):
            facts["land"] = got["status"]
            facts["land_as_of"] = got.get("as_of") or docs["encumbrance"]["date"]
            facts["land_note"] = got.get("note") or ""
    if facts["cases"] is None and docs.get("litigation"):
        got = ask(key, ARGON, docs["litigation"]["url"], CASE_PROMPT, lambda r: r.get("status") in ("none", "pending", "unreadable"))
        if got.get("error"):
            print("litigation read failed", got["error"], flush=True)
        if got.get("status"):
            facts["cases"] = got["status"]
            facts["cases_as_of"] = got.get("as_of") or docs["litigation"]["date"]
            facts["cases_note"] = got.get("note") or ""


def stamp(row, facts):
    facts.pop("_docs", None)
    facts["missing"] = missing_of(facts)
    for key, value in facts.items():
        row[key] = value


def gather(rows):
    DOCS.mkdir(parents=True, exist_ok=True)
    prepared = [(row, apply_html(row)) for row in rows]
    urls = []
    for _, facts in prepared:
        for doc in (facts.get("_docs") or {}).values():
            urls.append(doc["url"])
    unique = list(dict.fromkeys(urls))
    print(f"documents {len(unique)}", flush=True)
    done = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(download, url) for url in unique]
        for fut in as_completed(futures):
            done += 1
            try:
                fut.result()
            except Exception as exc:
                print("download failed", str(exc)[:120], flush=True)
            if done % 80 == 0 or done == len(futures):
                print(f"downloaded {done}/{len(futures)}", flush=True)
    for _, facts in prepared:
        apply_text(facts)
    return prepared


def handover_key(row):
    try:
        handover = datetime.strptime(row.get("handover") or "", "%d-%m-%Y").date()
    except ValueError:
        return (2, date.max, row.get("name") or "", row.get("reg") or "")
    group = 0 if handover >= ASOF else 1
    return (group, handover, row.get("name") or "", row.get("reg") or "")


def prepare_one(row):
    facts = apply_html(row)
    for doc in (facts.get("_docs") or {}).values():
        try:
            download(doc["url"])
        except Exception as exc:
            print("download failed", row.get("name"), str(exc)[:120], flush=True)
    apply_text(facts)
    return facts


def closest_rows(rows, count):
    upcoming = []
    for row in rows:
        try:
            handover = datetime.strptime(row.get("handover") or "", "%d-%m-%Y").date()
        except ValueError:
            continue
        if handover >= ASOF:
            upcoming.append((handover, row.get("name") or "", row.get("reg") or "", row))
    upcoming.sort(key=lambda item: item[:3])
    return [item[3] for item in upcoming[:count]]


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--names", help="Comma-separated project names to read. Omit to read every project.")
    parser.add_argument("--closest", type=int, help="Read the N soonest handovers on or after 1 Dec 2026.")
    args = parser.parse_args()
    rows = load_inventory()
    if args.names and args.closest:
        raise SystemExit("use either --names or --closest")
    if args.names:
        wanted = {name.strip().upper() for name in args.names.split(",") if name.strip()}
        chosen = [row for row in rows if row["name"].upper() in wanted]
        missing = wanted - {row["name"].upper() for row in chosen}
        if missing:
            raise SystemExit(f"unknown projects: {', '.join(sorted(missing))}")
    elif args.closest:
        chosen = closest_rows(rows, args.closest)
        for row in chosen:
            print(f"batch {row.get('handover')} {row['name']}", flush=True)
    else:
        chosen = sorted(rows, key=handover_key)
    print(f"projects {len(chosen)}", flush=True)
    DOCS.mkdir(parents=True, exist_ok=True)
    key = load_env().get("GOOGLE_API_KEY", "")
    for i, row in enumerate(chosen, 1):
        print(f"reading {i}/{len(chosen)} {row.get('handover') or '—'} {row['name']}", flush=True)
        facts = prepare_one(row)
        if key:
            apply_models(facts, key)
        stamp(row, facts)
        save_inventory(rows)
        money = facts["money"]["level"] if facts["money"] else "—"
        print(
            f"  built {facts['completion']} infra {facts['infra_pct']} money {money} "
            f"land {facts['land']} cases {facts['cases']}",
            flush=True,
        )
    spend_summary()
    with_pct = sum(1 for r in rows if r.get("completion") is not None)
    print(f"completion percents {with_pct}/{len(rows)}", flush=True)


if __name__ == "__main__":
    main()
