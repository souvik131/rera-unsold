"""Broker assistant for homes handing over in the next three months.

The model may only recommend projects this module returns. Notes sit beside
the filing and never change it.
"""

import calendar
import json
import os
import re
import urllib.error
import urllib.request
import uuid
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).parent
INV = ROOT / "site" / "inventory.js"
ASKING = ROOT / "site" / "asking.json"
NOTES = Path(os.environ.get("PARRAMATO_NOTES", ROOT / "data" / "notes.json"))
MODEL = "gemini-3.8-flash"
KINDS = {"price", "brochure", "geo", "site", "floor", "vastu", "video", "photo"}
TAGS = {"project", "flat", "builder"}

SYSTEM = """You are the Parramato assistant for a broker in Guwahati.
Recommend only projects returned by search_inventory. Those projects hand over within the next 3 months.
Never invent a project, a price, a floor, or a facing.
Match the customer's bedroom, budget, and place first. Then prefer land that is free, no pending case, and a building that is further along.
When a budget is given, put projects with an asking price inside that budget in group "priced". Put projects that fit but have no price in group "unpriced". Leave out projects whose known price is entirely above the budget.
Use calculate when the broker asks for an EMI or a price per square foot.
When the broker states a fact to remember, add a proposal. Do not say it has been saved.
Write reply for a broker. Use plain words. Do not mention tools, groups, filings, or registration numbers. Include the monthly payment when you calculated one, and say when a price is not published.
Reply with JSON only:
{"reply":"short answer","picks":[{"reg":"","reason":"one sentence","group":"priced"}],"proposals":[{"tag":"project","reg":"","builder":"","kind":"price","text":"","url":"","amount":null,"bhk":"","floor":"","facing":""}]}
kind is one of price, brochure, geo, site, floor, vastu, video, photo.
tag is project, flat, or builder. A floor, facing, vastu, or a price for one home uses tag flat.
"""


def load_key():
    candidates = [
        Path(os.environ.get("PARRAMATO_DESK_ENV", "/etc/parramato/desk.env")),
        ROOT / ".env",
    ]
    env = {}
    for path in candidates:
        if not path.exists():
            continue
        for line in path.read_text().splitlines():
            if not line.strip() or line.strip().startswith("#") or "=" not in line:
                continue
            name, value = line.split("=", 1)
            env[name.strip()] = value.strip().strip('"').strip("'")
        if env.get("GOOGLE_API_KEY"):
            break
    return env.get("GOOGLE_API_KEY", "")


def load_inventory():
    text = INV.read_text()
    return json.loads(text.split("=", 1)[1].strip().rstrip(";"))


def load_asking():
    if not ASKING.exists():
        return {}
    payload = json.loads(ASKING.read_text())
    return payload.get("projects") or {}


def load_notes():
    if not NOTES.exists():
        return []
    try:
        payload = json.loads(NOTES.read_text())
    except json.JSONDecodeError:
        return []
    notes = payload.get("notes") if isinstance(payload, dict) else None
    return notes if isinstance(notes, list) else []


def save_notes(notes):
    NOTES.parent.mkdir(parents=True, exist_ok=True)
    tmp = NOTES.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"notes": notes}, ensure_ascii=False, indent=2))
    os.replace(tmp, NOTES)


def add_months(day, count):
    month_index = day.month - 1 + count
    year = day.year + month_index // 12
    month = month_index % 12 + 1
    last = calendar.monthrange(year, month)[1]
    return date(year, month, min(day.day, last))


def handover_date(row):
    raw = row.get("handover") or ""
    parts = raw.split("-")
    if len(parts) != 3:
        return None
    try:
        dd, mm, yyyy = (int(part) for part in parts)
        return date(yyyy, mm, dd)
    except ValueError:
        return None


def in_window(row, today=None):
    today = today or date.today()
    when = handover_date(row)
    if when is None:
        return False
    return today <= when <= add_months(today, 3)


def carpet_sqft(unit):
    carpet = unit.get("carpet")
    if carpet is None:
        return None
    try:
        return round(float(carpet) * 10.7639104167)
    except (TypeError, ValueError):
        return None


def prices_of(reg, asking):
    hit = asking.get(reg) or {}
    found = []
    for config in hit.get("configs") or []:
        if config.get("min") is None:
            continue
        found.append({
            "bhk": str(config.get("bhk") or ""),
            "min": config.get("min"),
            "max": config.get("max"),
            "source": "advertised",
        })
    return found


def note_prices(notes, reg):
    found = []
    for note in notes:
        if note.get("kind") != "price" or note.get("reg") != reg or note.get("amount") is None:
            continue
        found.append({
            "bhk": str(note.get("bhk") or ""),
            "min": note.get("amount"),
            "max": note.get("amount"),
            "source": "note",
        })
    return found


def brief(row, asking, notes):
    units = []
    for unit in row.get("units") or []:
        beds = unit.get("bhk")
        if beds in (None, ""):
            continue
        units.append({
            "bhk": str(beds),
            "sqft": carpet_sqft(unit),
            "count": unit.get("count"),
        })
    money = row.get("money") or {}
    related = [
        {
            "kind": note.get("kind"),
            "text": note.get("text") or "",
            "url": note.get("url") or "",
            "bhk": note.get("bhk") or "",
            "floor": note.get("floor") or "",
            "facing": note.get("facing") or "",
            "amount": note.get("amount"),
            "tag": note.get("tag"),
        }
        for note in notes
        if note.get("reg") == row.get("reg") or (
            note.get("tag") == "builder" and note.get("builder") and note.get("builder").lower() == (row.get("promoter") or "").lower()
        )
    ]
    return {
        "reg": row.get("reg"),
        "name": row.get("name"),
        "builder": row.get("promoter"),
        "area": row.get("area") or "",
        "place": row.get("location") or "",
        "handover": row.get("handover"),
        "unsold": row.get("unsold"),
        "built": row.get("completion"),
        "land": row.get("land") or "",
        "cases": row.get("cases") or "",
        "money": money.get("level") or "",
        "units": units[:8],
        "prices": prices_of(row.get("reg"), asking) + note_prices(notes, row.get("reg")),
        "notes": related[:8],
    }


def window_rows():
    asking = load_asking()
    notes = load_notes()
    rows = []
    for row in load_inventory():
        if row.get("duplicate") or row.get("flag"):
            continue
        if not in_window(row):
            continue
        rows.append(brief(row, asking, notes))
    return rows


def overlaps_budget(prices, budget_max):
    if budget_max is None:
        return True
    known = [price for price in prices if price.get("min") is not None]
    if not known:
        return True
    return any(price["min"] <= budget_max for price in known)


def search_inventory(args):
    bhk = str(args.get("bhk") or "").strip()
    area = str(args.get("area") or "").strip().lower()
    budget = args.get("budget_max")
    try:
        budget = float(budget) if budget not in (None, "") else None
    except (TypeError, ValueError):
        budget = None
    matched = []
    for row in window_rows():
        if bhk:
            beds = [unit["bhk"] for unit in row["units"]]
            if bhk == "5":
                if not any(bed.isdigit() and int(bed) >= 5 for bed in beds):
                    continue
            elif bhk not in beds:
                continue
        if area and area not in f"{row['area']} {row['place']}".lower():
            continue
        if not overlaps_budget(row["prices"], budget):
            continue
        group = "unpriced"
        if row["prices"] and budget is not None and any(price["min"] <= budget for price in row["prices"]):
            group = "priced"
        elif row["prices"] and budget is None:
            group = "priced"
        item = dict(row)
        item["group"] = group
        matched.append(item)
    return {"count": len(matched), "projects": matched[:12]}


def calculate(args):
    result = {}
    try:
        principal = float(args.get("principal") or 0)
        rate = float(args.get("annual_rate_percent") or 0)
        years = float(args.get("years") or 0)
    except (TypeError, ValueError):
        principal = rate = years = 0
    if principal > 0 and rate > 0 and years > 0:
        monthly = rate / 12 / 100
        payments = int(years * 12)
        factor = (1 + monthly) ** payments
        emi = principal * monthly * factor / (factor - 1)
        result["emi"] = round(emi)
        result["months"] = payments
    try:
        price = float(args.get("price") or 0)
        sqft = float(args.get("sqft") or 0)
    except (TypeError, ValueError):
        price = sqft = 0
    if price > 0 and sqft > 0:
        result["rupee_per_sqft"] = round(price / sqft)
    if not result:
        result["error"] = "Need a principal, annual rate, and years, or a price and square feet."
    return result


def gemini(key, body):
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as res:
            return json.loads(res.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace").replace(key, "")
        raise RuntimeError(f"HTTP {exc.code}: {detail[:240]}") from exc


TOOLS = [{
    "functionDeclarations": [
        {
            "name": "search_inventory",
            "description": "Projects handing over in the next 3 months. This is the only list you may recommend from.",
            "parameters": {
                "type": "object",
                "properties": {
                    "bhk": {"type": "string", "description": "1, 2, 3, 4, or 5 for five or more. Empty for any."},
                    "budget_max": {"type": "number", "description": "Maximum asking price in rupees."},
                    "area": {"type": "string", "description": "Locality words such as Beltola or Six Mile."},
                },
            },
        },
        {
            "name": "calculate",
            "description": "EMI from principal, annual interest percent, and years. Or rupees per square foot from price and sqft.",
            "parameters": {
                "type": "object",
                "properties": {
                    "principal": {"type": "number"},
                    "annual_rate_percent": {"type": "number"},
                    "years": {"type": "number"},
                    "price": {"type": "number"},
                    "sqft": {"type": "number"},
                },
            },
        },
    ]
}]


def parse_json_text(text):
    text = (text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?", "", text).strip()
        text = re.sub(r"```$", "", text).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{[\s\S]*\}", text)
        if not match:
            return {"reply": text, "picks": [], "proposals": []}
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            return {"reply": text, "picks": [], "proposals": []}


def call_tool(name, args):
    if name == "search_inventory":
        return search_inventory(args or {})
    if name == "calculate":
        return calculate(args or {})
    return {"error": "Unknown tool"}


def money_words(amount):
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        return ""
    if amount >= 10000000:
        text = f"{amount / 10000000:.2f}".rstrip("0").rstrip(".")
        return f"{text} crore"
    if amount >= 100000:
        text = f"{amount / 100000:.1f}".rstrip("0").rstrip(".")
        return f"{text} lakh"
    return f"₹{int(amount):,}"


def spoken_name(name):
    name = str(name or "").strip()
    return name.title() if name.isupper() else name


def search_status(args, result):
    parts = []
    bhk = str(args.get("bhk") or "").strip()
    if bhk:
        parts.append(f"a {bhk} BHK")
    budget = args.get("budget_max")
    if budget not in (None, ""):
        parts.append(f"under {money_words(budget)}")
    area = str(args.get("area") or "").strip()
    if area:
        parts.append(f"around {area}")
    count = result.get("count", 0)
    homes = "home" if count == 1 else "homes"
    if parts:
        return f"Found {count} {homes} handing over in the next 3 months, with {' '.join(parts)}."
    return f"Found {count} {homes} handing over in the next 3 months."


def calculate_status(args, result):
    if result.get("emi"):
        years = args.get("years") or ""
        rate = args.get("annual_rate_percent") or ""
        principal = money_words(args.get("principal") or 0)
        return f"Monthly payment on {principal} at {rate}% for {years} years is ₹{int(result['emi']):,}."
    if result.get("rupee_per_sqft"):
        return f"That works out to ₹{int(result['rupee_per_sqft']):,} per square foot."
    return "That calculation needs a loan amount, interest rate, and years, or a price and size."


def tool_status(name, args, result):
    if name == "search_inventory":
        return search_status(args, result)
    if name == "calculate":
        return calculate_status(args, result)
    return ""


def answer(messages):
    reply = ""
    picks = []
    proposals = []
    for event in answer_events(messages):
        if event.get("type") == "answer":
            reply = event.get("reply") or ""
            picks = event.get("picks") or []
        elif event.get("type") == "proposal":
            proposals.append(event.get("proposal"))
        elif event.get("type") == "error":
            raise RuntimeError(event.get("text") or "The assistant could not answer.")
    return {"reply": reply, "picks": picks, "proposals": proposals}


def answer_events(messages):
    key = load_key()
    if not key:
        yield {"type": "error", "text": "The assistant is not available right now."}
        return
    contents = []
    for message in messages[-8:]:
        role = "user" if message.get("role") == "user" else "model"
        text = str(message.get("text") or "").strip()
        if text:
            contents.append({"role": role, "parts": [{"text": text}]})
    if not contents or contents[-1]["role"] != "user":
        yield {"type": "error", "text": "Type the customer's requirement first."}
        return
    allowed = {row["reg"] for row in window_rows()}
    names = {row.get("reg"): spoken_name(row.get("name")) for row in load_inventory()}
    yield {"type": "status", "text": "Looking through homes handing over in the next 3 months."}
    picks = []
    reply = ""
    proposals = []
    for round_index in range(4):
        payload = gemini(key, {
            "systemInstruction": {"parts": [{"text": SYSTEM}]},
            "contents": contents,
            "tools": TOOLS,
            "generationConfig": {"temperature": 0.2},
        })
        candidate = (payload.get("candidates") or [{}])[0]
        content = candidate.get("content") or {}
        parts = content.get("parts") or []
        contents.append({"role": "model", "parts": parts})
        calls = [part.get("functionCall") for part in parts if part.get("functionCall")]
        if not calls:
            text = "\n".join(part.get("text") or "" for part in parts)
            parsed = parse_json_text(text)
            reply = str(parsed.get("reply") or "").strip()
            picks = parsed.get("picks") if isinstance(parsed.get("picks"), list) else []
            proposals = parsed.get("proposals") if isinstance(parsed.get("proposals"), list) else []
            break
        responses = []
        for call in calls:
            name = call.get("name") or ""
            args = call.get("args") or {}
            result = call_tool(name, args)
            spoken = tool_status(name, args, result)
            if spoken:
                yield {"type": "status", "text": spoken}
            responses.append({"functionResponse": {"name": name, "response": result}})
        contents.append({"role": "user", "parts": responses})
        if round_index < 3:
            yield {"type": "status", "text": "Choosing the closest matches."}
    else:
        reply = "I could not finish that. Please ask again."
    clean_picks = []
    seen = set()
    for pick in picks:
        if not isinstance(pick, dict):
            continue
        reg = str(pick.get("reg") or "")
        if reg not in allowed or reg in seen:
            continue
        seen.add(reg)
        group = pick.get("group") if pick.get("group") in {"priced", "unpriced"} else "unpriced"
        clean_picks.append({
            "reg": reg,
            "reason": str(pick.get("reason") or "")[:280],
            "group": group,
        })
    clean_picks = clean_picks[:5]
    clean_proposals = []
    for proposal in proposals[:4]:
        cleaned = clean_proposal(proposal)
        if cleaned:
            clean_proposals.append(cleaned)
    yield {
        "type": "answer",
        "reply": reply or "Here are the homes that hand over in the next 3 months.",
        "picks": clean_picks,
    }
    for proposal in clean_proposals:
        yield {"type": "proposal", "proposal": proposal}
    asking = load_asking()
    notes = load_notes()
    looked = 0
    for pick in clean_picks:
        reg = pick["reg"]
        if prices_of(reg, asking) or note_prices(notes, reg):
            continue
        if looked >= 2:
            break
        name = names.get(reg) or "this home"
        yield {"type": "status", "text": f"We don't have an asking price for {name}. Checking public listings."}
        looked += 1
        row = next((item for item in load_inventory() if item.get("reg") == reg), None)
        proposal = public_price(key, row) if row and reg in allowed else None
        if proposal:
            yield {"type": "status", "text": f"Found a public asking price for {name}. It is not kept until you confirm it."}
            yield {"type": "proposal", "proposal": proposal}
        else:
            yield {"type": "status", "text": f"No clear public price for {name}, so it stays without a price."}
    yield {"type": "done"}


def clean_proposal(proposal):
    if not isinstance(proposal, dict):
        return None
    kind = str(proposal.get("kind") or "")
    tag = str(proposal.get("tag") or "")
    if kind not in KINDS or tag not in TAGS:
        return None
    amount = proposal.get("amount")
    try:
        amount = int(amount) if amount not in (None, "") else None
    except (TypeError, ValueError):
        amount = None
    return {
        "tag": tag,
        "reg": str(proposal.get("reg") or ""),
        "builder": str(proposal.get("builder") or "")[:120],
        "kind": kind,
        "text": str(proposal.get("text") or "")[:400],
        "url": str(proposal.get("url") or "")[:300],
        "amount": amount,
        "bhk": clean_bhk(proposal.get("bhk")),
        "floor": str(proposal.get("floor") or "")[:20],
        "facing": str(proposal.get("facing") or "")[:20],
        "source": proposal.get("source") or "",
    }


def public_price(key, row):
    reg = row.get("reg")
    prompt = (
        "Search for a public asking price for this exact Guwahati project. "
        f"Name: {row.get('name')}. Registration: {reg}. "
        'Reply JSON only: {"amount": number or null, "bhk": "", "note": "one sentence with the source"}. '
        "amount is rupees. Use null when the result is a different project or a different city."
    )
    try:
        payload = gemini(key, {
            "contents": [{"parts": [{"text": prompt}]}],
            "tools": [{"google_search": {}}],
            "generationConfig": {"temperature": 0},
        })
    except RuntimeError:
        return None
    parts = ((payload.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
    text = "\n".join(part.get("text") or "" for part in parts)
    parsed = parse_json_text(text)
    amount = parsed.get("amount")
    try:
        amount = int(float(amount))
    except (TypeError, ValueError):
        return None
    if amount < 100000:
        return None
    return {
        "tag": "flat" if parsed.get("bhk") else "project",
        "reg": reg,
        "builder": row.get("promoter") or "",
        "kind": "price",
        "text": str(parsed.get("note") or "Asking price seen on a public listing.")[:400],
        "url": "",
        "amount": amount,
        "bhk": clean_bhk(parsed.get("bhk")),
        "floor": "",
        "facing": "",
        "source": "web",
    }


def clean_bhk(value):
    match = re.search(r"\d+", str(value or ""))
    return match.group(0)[:2] if match else ""


def store_note(data, email):
    kind = str(data.get("kind") or "")
    tag = str(data.get("tag") or "")
    if kind not in KINDS or tag not in TAGS:
        raise ValueError("That note could not be saved.")
    amount = data.get("amount")
    try:
        amount = int(amount) if amount not in (None, "") else None
    except (TypeError, ValueError):
        amount = None
    note = {
        "id": uuid.uuid4().hex[:12],
        "tag": tag,
        "reg": str(data.get("reg") or "")[:80],
        "builder": str(data.get("builder") or "")[:120],
        "kind": kind,
        "text": str(data.get("text") or "")[:400],
        "url": str(data.get("url") or "")[:300],
        "amount": amount,
        "bhk": clean_bhk(data.get("bhk")),
        "floor": str(data.get("floor") or "")[:20],
        "facing": str(data.get("facing") or "")[:20],
        "source": "web" if data.get("source") == "web" else "conversation",
        "by": email,
        "at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
    }
    if tag != "builder" and not note["reg"]:
        raise ValueError("Say which home that note belongs to.")
    if tag != "builder":
        known = {row.get("reg") for row in load_inventory()}
        if note["reg"] not in known:
            raise ValueError("That home is not in the inventory.")
    if tag == "builder" and not note["builder"]:
        raise ValueError("Say which builder that note belongs to.")
    notes = load_notes()
    notes.append(note)
    save_notes(notes[-400:])
    return note
