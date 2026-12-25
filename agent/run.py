"""Open broker agent.

The model chooses a skill and a tool. Python only checks that a home it
names is actually on the register, and that a note stays a proposal.
"""

import ast
import hashlib
import json
import re
import uuid
from datetime import date

import desk

ROOT = desk.ROOT
SKILLS = ROOT / "agent" / "skills"
AGENT = ROOT / "agent" / "AGENT.md"
MAX_ROUNDS = 8
PICKS = 6
ID_RE = re.compile(r"^[A-Za-z0-9-]{8,80}$")
TYPE_RE = re.compile(
    r"\b(new flats?|rera|under construction|handover|handing over|"
    r"resale|re-sale|second[- ]hand|"
    r"rent|rental|lease|"
    r"commercial|shop|office|"
    r"land|plot|katha|bigha)\b",
    re.I,
)
SEARCH_RE = re.compile(r"\b(bhk|bedroom|budget|looking for|customer wants|site visit|near|around)\b", re.I)
CALC_RE = re.compile(r"\b(emi|interest|percent)\b|%", re.I)
ASK_TYPE = (
    "What type of property is the customer interested in? "
    "A new flat, a resale home, resale commercial, a home for rent, commercial for rent, or land."
)


def user_text(messages):
    return " ".join(str((message or {}).get("text") or "") for message in messages or [] if (message or {}).get("role") == "user")


def needs_property_type(messages):
    latest = str(((messages or [{}])[-1] or {}).get("text") or "")
    if CALC_RE.search(latest):
        return False
    if TYPE_RE.search(user_text(messages)):
        return False
    return bool(SEARCH_RE.search(latest))


def agent_note():
    try:
        return AGENT.read_text().strip()
    except OSError:
        return "You are the Parramato assistant for a broker in Guwahati."


def skill_files():
    if not SKILLS.exists():
        return []
    return sorted(path for path in SKILLS.glob("*.md") if path.is_file())


def skill_summary(path):
    text = path.read_text(errors="replace").strip()
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    title = lines[0].lstrip("# ").strip() if lines else path.stem
    body = ""
    for line in lines[1:]:
        if line.startswith("#"):
            continue
        body = line
        break
    return {"name": path.stem, "title": title, "summary": body[:180]}


def list_skills():
    return {"skills": [skill_summary(path) for path in skill_files()]}


def read_skill(args):
    name = re.sub(r"[^a-z0-9-]", "", str((args or {}).get("name") or "").lower())
    path = SKILLS / f"{name}.md"
    if not name or not path.exists():
        return {"error": "There is no procedure by that name.", "available": [item["name"] for item in list_skills()["skills"]]}
    return {"name": name, "procedure": path.read_text(errors="replace")[:6000]}


def beds_of(row):
    beds = {str(unit.get("bhk")) for unit in row.get("units") or [] if unit.get("bhk") not in (None, "")}
    return sorted(beds, key=lambda bed: int(bed) if bed.isdigit() else 99)


def public_row(row):
    return {
        "reg": row.get("reg"),
        "name": desk.spoken_name(row.get("name")),
        "builder": row.get("builder") or "",
        "area": row.get("area") or "",
        "handover": row.get("handover") or "",
        "bhk": beds_of(row),
        "unsold": row.get("unsold"),
        "built": row.get("built"),
        "popularity": row.get("popularity"),
        "risk": row.get("risk"),
        "location_score": row.get("location"),
        "prices": (row.get("prices") or [])[:4],
        "km": row.get("km"),
        "where": row.get("where") or "",
    }


def handover_filter(row, handover):
    kind = str(handover or "").strip().lower()
    if kind in ("", "any"):
        return True
    if kind in ("next_3_months", "next3", "3months"):
        return desk.in_window(row)
    when = desk.handover_date(row)
    if kind == "upcoming":
        return when is not None and when >= date.today()
    return True


def annotate_place(rows, area):
    placed = desk.maps_place(area) if area else None
    if not placed:
        return None
    lat, lng = placed["lat"], placed["lng"]
    place = desk.place_title(area)
    for row in rows:
        dist = desk.haversine(lat, lng, row.get("lat"), row.get("lng"))
        row["km"] = None if dist is None else round(dist, 1)
        if dist is None:
            row["where"] = f"In {row['area']}" if row.get("area") else "In Guwahati"
        elif row.get("area") and desk.in_area(row, area.lower()):
            row["where"] = f"In {row['area']}, {desk.km_words(dist)} from {place}"
        elif row.get("area"):
            row["where"] = f"{desk.km_words(dist)} from {place}, in {row['area']}"
        else:
            row["where"] = f"{desk.km_words(dist)} from {place}"
    return placed


def search_homes(args):
    args = args or {}
    bhk = str(args.get("bhk") or "").strip()
    area = " ".join(str(args.get("area") or "").split())
    builder = str(args.get("builder") or "").strip().lower()
    query = str(args.get("query") or "").strip().lower()
    handover = str(args.get("handover") or "").strip().lower()
    sort = str(args.get("sort") or "").strip().lower()
    budget = args.get("budget_max")
    try:
        budget = float(budget) if budget not in (None, "") else None
    except (TypeError, ValueError):
        budget = None
    try:
        limit = int(args.get("limit") or 4)
    except (TypeError, ValueError):
        limit = 6
    limit = min(8, max(1, limit))
    pool = []
    for row in desk.catalog_rows():
        if not handover_filter(row, handover):
            continue
        if not desk.fits_home(row, bhk, budget):
            continue
        if builder and builder not in (row.get("builder") or "").lower():
            continue
        if query and query not in f"{row.get('name') or ''} {row.get('area') or ''} {row.get('place') or ''}".lower():
            continue
        item = dict(row)
        if item["prices"] and budget is not None and any(price.get("min") is not None and price["min"] <= budget for price in item["prices"]):
            item["group"] = "priced"
        elif item["prices"] and budget is None:
            item["group"] = "priced"
        else:
            item["group"] = "unpriced"
        pool.append(item)
    placed = annotate_place(pool, area) if area else None
    if placed and sort == "risk":
        near = [row for row in pool if row.get("km") is not None and row["km"] <= 6]
        pool = near or pool
        pool.sort(key=lambda row: row["risk"] if row.get("risk") is not None else 101)
    elif placed and sort == "popularity":
        near = [row for row in pool if row.get("km") is not None and row["km"] <= 6]
        pool = near or pool
        pool.sort(key=lambda row: -(row["popularity"] if row.get("popularity") is not None else -1))
    elif placed:
        pool.sort(key=lambda row: row["km"] if row.get("km") is not None else 10000)
    elif sort == "risk":
        pool.sort(key=lambda row: row["risk"] if row.get("risk") is not None else 101)
    elif sort == "popularity":
        pool.sort(key=lambda row: -(row["popularity"] if row.get("popularity") is not None else -1))
    else:
        pool.sort(key=lambda row: desk.handover_date(row) or date.max)
    chosen = []
    for row in pool[:limit]:
        item = public_row(row)
        item["group"] = row.get("group") or "unpriced"
        chosen.append(item)
    return {
        "matched": len(pool),
        "placed": bool(placed),
        "place": desk.place_title(area) if area else "",
        "projects": chosen,
    }


def find_home(args, include_flagged=True):
    reg = " ".join(str((args or {}).get("reg") or "").split()).lower()
    name = " ".join(str((args or {}).get("name") or "").split()).lower()
    rows = desk.catalog_rows(include_flagged=include_flagged)
    if reg:
        exact = [row for row in rows if (row.get("reg") or "").lower() == reg]
        if exact:
            return exact[:1], False
    if not name and not reg:
        return [], False
    needle = name or reg
    exact = [row for row in rows if (row.get("name") or "").lower() == needle]
    if exact:
        return exact[:1], False
    partial = [row for row in rows if needle in (row.get("name") or "").lower() or needle in (row.get("reg") or "").lower()]
    return partial[:5], len(partial) > 1


def open_home(args):
    found, several = find_home(args)
    if not found:
        return {"error": "That home is not on the register."}
    if several:
        return {
            "several": True,
            "projects": [{"reg": row.get("reg"), "name": desk.spoken_name(row.get("name")), "area": row.get("area") or ""} for row in found],
        }
    row = found[0]
    item = public_row(row)
    item["address"] = (row.get("place") or "")[:240]
    item["units"] = (row.get("units") or [])[:8]
    item["notes"] = (row.get("notes") or [])[:8]
    item["money"] = row.get("money") or ""
    item["builder_projects"] = row.get("builder_n") or 0
    item["builder_with_occupancy"] = row.get("builder_oc") or 0
    if row.get("flag"):
        item["filing"] = "This filing is marked inconsistent."
    return {"project": item}


def compare_homes(args):
    regs = (args or {}).get("regs") or []
    if isinstance(regs, str):
        regs = [part.strip() for part in regs.split(",")]
    projects = []
    for reg in list(regs)[:6]:
        found, _several = find_home({"reg": reg})
        if found:
            projects.append(public_row(found[0]))
    if len(projects) < 2:
        return {"error": "Name two homes that are on the register."}
    return {"projects": projects}


def builder_record(args):
    name = " ".join(str((args or {}).get("name") or "").split()).lower()
    if len(name) < 3:
        return {"error": "Say which builder."}
    rows = [row for row in desk.catalog_rows(include_flagged=True) if name in (row.get("builder") or "").lower()]
    if not rows:
        return {"error": "That builder is not on the register."}
    rows.sort(key=lambda row: desk.handover_date(row) or date.max)
    promoter = rows[0].get("builder") or name
    return {
        "builder": promoter,
        "projects": len(rows),
        "with_occupancy_certificate": max(row.get("builder_oc") or 0 for row in rows),
        "homes": [public_row(row) for row in rows[:12]],
    }


def inventory_summary(args):
    args = args or {}
    area = " ".join(str(args.get("area") or "").split()).lower()
    handover = str(args.get("handover") or "").strip().lower()
    rows = []
    for row in desk.catalog_rows():
        if area and not desk.in_area(row, area):
            continue
        if not handover_filter(row, handover):
            continue
        rows.append(row)
    counts = {}
    for row in rows:
        label = row.get("area") or "Unplaced"
        counts[label] = counts.get(label, 0) + 1
    top = sorted(counts.items(), key=lambda item: item[1], reverse=True)[:8]
    return {
        "projects": len(rows),
        "handover_next_3_months": sum(1 for row in rows if desk.in_window(row)),
        "with_an_asking_price": sum(1 for row in rows if row.get("prices")),
        "areas": [{"area": label, "projects": count} for label, count in top],
    }


def eval_math(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -eval_math(node.operand)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
        left = eval_math(node.left)
        right = eval_math(node.right)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if right == 0:
            raise ValueError("divide by zero")
        return left / right
    raise ValueError("only plain arithmetic")


def calculate(args):
    args = dict(args or {})
    expression = str(args.get("expression") or "").strip()
    if expression:
        if len(expression) > 200:
            return {"error": "That calculation is too long."}
        try:
            value = eval_math(ast.parse(expression, mode="eval").body)
        except (SyntaxError, ValueError, ZeroDivisionError):
            return {"error": "Use numbers with plus, minus, times, and divide."}
        return {"value": round(value, 2), "expression": expression}
    return desk.calculate(args)


def web_search(key, args):
    query = " ".join(str((args or {}).get("query") or "").split())
    if len(query) < 3:
        return {"error": "Say what to look up."}
    if not key:
        return {"error": "Web search is not available right now."}
    try:
        payload = desk.gemini(key, {
            "contents": [{"role": "user", "parts": [{"text": query[:300]}]}],
            "tools": [{"google_search": {}}],
            "generationConfig": {"temperature": 0},
        })
    except RuntimeError:
        return {"error": "The web lookup did not finish."}
    parts = ((payload.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
    text = "\n".join(part.get("text") or "" for part in parts).strip()
    if not text:
        return {"error": "Nothing clear came back from that lookup."}
    return {"query": query[:300], "result": text[:2000]}


def draft_note(args):
    cleaned = desk.clean_proposal(args or {})
    if not cleaned:
        return {"error": "Say what the note is, and which home or builder it belongs to."}
    if cleaned["tag"] != "builder" and not cleaned["reg"]:
        return {"error": "Say which home that note belongs to."}
    if cleaned["tag"] == "builder" and not cleaned["builder"]:
        return {"error": "Say which builder that note belongs to."}
    cleaned["saved"] = False
    return {"proposal": cleaned, "saved": False}


TOOLS = [{
    "functionDeclarations": [
        {
            "name": "list_skills",
            "description": "List the procedures in the skills folder. Read one before a kind of question you have not handled in this conversation.",
            "parameters": {"type": "object", "properties": {}},
        },
        {
            "name": "read_skill",
            "description": "Read one procedure from the skills folder.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Skill name, such as site-visit, one-home, prices, or calculate."},
                },
            },
        },
        {
            "name": "search_homes",
            "description": "Search the Guwahati register. When area is set, that place is put on Google Maps and the closest homes come first unless sort says otherwise.",
            "parameters": {
                "type": "object",
                "properties": {
                    "bhk": {"type": "string", "description": "1, 2, 3, 4, or 5 for five or more."},
                    "budget_max": {"type": "number", "description": "Maximum asking price in rupees."},
                    "area": {"type": "string", "description": "Place the customer named. Placed on Google Maps."},
                    "builder": {"type": "string"},
                    "query": {"type": "string", "description": "Words from a project or locality name."},
                    "handover": {"type": "string", "description": "next_3_months, upcoming, or any."},
                    "sort": {"type": "string", "description": "closest, handover, risk, or popularity. Empty follows the place, then the handover date."},
                    "limit": {"type": "integer"},
                },
            },
        },
        {
            "name": "open_home",
            "description": "One project from the register, by registration or name.",
            "parameters": {
                "type": "object",
                "properties": {
                    "reg": {"type": "string"},
                    "name": {"type": "string"},
                },
            },
        },
        {
            "name": "compare_homes",
            "description": "The same figures for two or more homes, side by side.",
            "parameters": {
                "type": "object",
                "properties": {
                    "regs": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
        {
            "name": "builder_record",
            "description": "Projects by one promoter, and how many have an occupancy certificate.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                },
            },
        },
        {
            "name": "inventory_summary",
            "description": "Counts of what is on the register. Optional area and handover window.",
            "parameters": {
                "type": "object",
                "properties": {
                    "area": {"type": "string"},
                    "handover": {"type": "string"},
                },
            },
        },
        {
            "name": "calculate",
            "description": "EMI, rupees per square foot, or plain arithmetic. This is the calculation tool.",
            "parameters": {
                "type": "object",
                "properties": {
                    "principal": {"type": "number"},
                    "annual_rate_percent": {"type": "number"},
                    "years": {"type": "number"},
                    "price": {"type": "number"},
                    "sqft": {"type": "number"},
                    "expression": {"type": "string", "description": "Numbers with plus, minus, times, and divide."},
                },
            },
        },
        {
            "name": "web_search",
            "description": "Look up a public page. Use for a price, a brochure, or a fact that is not on the register.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                },
            },
        },
        {
            "name": "draft_note",
            "description": "Propose a note for the broker to confirm. It is not saved by this call.",
            "parameters": {
                "type": "object",
                "properties": {
                    "tag": {"type": "string"},
                    "reg": {"type": "string"},
                    "builder": {"type": "string"},
                    "kind": {"type": "string"},
                    "text": {"type": "string"},
                    "url": {"type": "string"},
                    "amount": {"type": "number"},
                    "bhk": {"type": "string"},
                    "floor": {"type": "string"},
                    "facing": {"type": "string"},
                    "phone": {"type": "string"},
                    "role": {"type": "string"},
                },
            },
        },
        {
            "name": "search_listings",
            "description": "Search resale, rent, and land listings on the desk. kind is resale_residential, resale_commercial, rent_residential, rent_commercial, or land_sale.",
            "parameters": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string"},
                    "bhk": {"type": "string"},
                    "area": {"type": "string"},
                    "query": {"type": "string"},
                    "budget_max": {"type": "number"},
                },
            },
        },
    ]
}]


def call_tool(name, args, key):
    if name == "list_skills":
        return list_skills()
    if name == "read_skill":
        return read_skill(args)
    if name == "search_homes":
        return search_homes(args)
    if name == "open_home":
        return open_home(args)
    if name == "compare_homes":
        return compare_homes(args)
    if name == "builder_record":
        return builder_record(args)
    if name == "inventory_summary":
        return inventory_summary(args)
    if name == "calculate":
        return calculate(args)
    if name == "web_search":
        return web_search(key, args)
    if name == "draft_note":
        return draft_note(args)
    if name == "search_listings":
        import listings
        return listings.search_listings(args)
    return {"error": "That action is not available."}


def tool_status(name, args, result):
    args = args or {}
    if name == "list_skills":
        return "Checking which procedure fits this question."
    if name == "read_skill":
        title = str(args.get("name") or "that").replace("-", " ")
        return f"Reading the {title} procedure."
    if name == "search_homes":
        result = result if isinstance(result, dict) else {}
        if args.get("area"):
            return desk.search_status(
                {"area": args.get("area") or "", "need": args.get("query") or "", "bhk": args.get("bhk") or "", "budget_max": args.get("budget_max")},
                result,
            )
        count = result.get("matched")
        homes = "home" if count == 1 else "homes"
        return f"Found {count} {homes} on the register."
    if name == "open_home":
        project = (result or {}).get("project") or {}
        label = project.get("name") or args.get("name") or "that home"
        return f"Opening {label}."
    if name == "compare_homes":
        return "Comparing those homes."
    if name == "builder_record":
        return f"Looking up {args.get('name') or 'that builder'} on the register."
    if name == "inventory_summary":
        return "Counting what is on the register."
    if name == "calculate":
        return desk.calculate_status(args, result or {})
    if name == "web_search":
        return "Looking that up on the web."
    if name == "draft_note":
        return "Drafted a note. It is kept only if you confirm it."
    if name == "search_listings":
        count = (result or {}).get("matched")
        return f"Found {count} listings on the desk."
    return ""


def message_text(message):
    text = str(message.get("text") or "").strip()
    picks = message.get("picks") if isinstance(message.get("picks"), list) else []
    lines = []
    for pick in picks[:PICKS]:
        if not isinstance(pick, dict):
            continue
        reg = str(pick.get("reg") or "").strip()
        reason = str(pick.get("reason") or "").strip()
        if reg:
            lines.append(f"Suggested {reg}. {reason}")
    if lines:
        text = (text + "\n" + "\n".join(lines)).strip()
    return text[:4000]


def transcript(messages, homes):
    contents = []
    budget = 28000
    used = 0
    picked = []
    for message in reversed(list(messages or [])):
        if not isinstance(message, dict):
            continue
        role = "user" if message.get("role") == "user" else "model"
        text = message_text(message)
        if not text:
            continue
        if used + len(text) > budget and picked:
            break
        picked.append({"role": role, "parts": [{"text": text}]})
        used += len(text)
    contents = list(reversed(picked))
    if homes and not any("Suggested " in (part.get("text") or "") for item in contents for part in item["parts"]):
        kept, note = desk.prior_homes(homes)
        if note and contents:
            contents[-1]["parts"][0]["text"] += note
        elif note:
            contents.append({"role": "user", "parts": [{"text": note.strip()}]})
        _ = kept
    if contents and contents[0]["role"] != "user":
        contents.insert(0, {"role": "user", "parts": [{"text": "Continue this conversation."}]})
    return contents


def threads_path(email):
    digest = hashlib.sha256(email.strip().lower().encode()).hexdigest()[:32]
    return desk.NOTES.parent / "conversations" / f"{digest}.json"


def load_threads(email):
    if not email:
        return {}
    path = threads_path(email)
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return {}
    threads = payload.get("threads") if isinstance(payload, dict) else None
    return threads if isinstance(threads, dict) else {}


def save_threads(email, threads):
    if not email:
        return
    path = threads_path(email)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({"threads": threads}, ensure_ascii=False))
        tmp.replace(path)
    except OSError:
        return


def clean_id(conversation):
    text = str(conversation or "").strip()
    return text if ID_RE.fullmatch(text) else ""


def stored_messages(thread):
    messages = thread.get("messages") if isinstance(thread, dict) else None
    if not isinstance(messages, list):
        return []
    clean = []
    for message in messages[-40:]:
        if not isinstance(message, dict):
            continue
        role = "assistant" if message.get("role") == "assistant" else "user"
        item = {"role": role, "text": str(message.get("text") or "")[:4000]}
        picks = message.get("picks") if isinstance(message.get("picks"), list) else []
        if picks:
            item["picks"] = picks[:PICKS]
        clean.append(item)
    return clean


def load_conversation(email, conversation):
    conversation = clean_id(conversation)
    threads = load_threads(email)
    thread = threads.get(conversation) if conversation else None
    return {"conversation": conversation, "messages": stored_messages(thread or {})}


def earlier_note(email, conversation):
    lines = []
    for key, thread in reversed(list(load_threads(email).items())):
        if key == conversation or not isinstance(thread, dict):
            continue
        messages = stored_messages(thread)
        user = next((message.get("text") for message in messages if message.get("role") == "user" and message.get("text")), "")
        assistant = next((message.get("text") for message in reversed(messages) if message.get("role") == "assistant" and message.get("text")), "")
        if not user:
            continue
        lines.append(f"- {user[:90]} → {assistant[:120]}")
        if len(lines) >= 6:
            break
    if not lines:
        return ""
    return "\n\nEarlier conversations with this broker:\n" + "\n".join(lines)


def remember(email, conversation, messages, reply, picks):
    conversation = clean_id(conversation) or uuid.uuid4().hex
    if not email:
        return conversation
    stored = []
    for message in list(messages or [])[-39:]:
        if not isinstance(message, dict):
            continue
        role = "assistant" if message.get("role") in ("assistant", "model") else "user"
        text = str(message.get("text") or "").strip()
        if not text:
            continue
        item = {"role": role, "text": text[:4000]}
        if isinstance(message.get("picks"), list) and message.get("picks"):
            item["picks"] = message["picks"][:PICKS]
        stored.append(item)
    if reply:
        stored.append({"role": "assistant", "text": reply[:4000], "picks": picks[:PICKS]})
    threads = load_threads(email)
    threads.pop(conversation, None)
    title = next((item["text"][:80] for item in stored if item["role"] == "user"), "Conversation")
    threads[conversation] = {"title": title, "messages": stored[-40:]}
    if len(threads) > 20:
        for old in list(threads)[:-20]:
            if old != conversation:
                threads.pop(old, None)
    save_threads(email, threads)
    return conversation


def known_regs():
    return {row.get("reg") for row in desk.load_inventory() if row.get("reg") and not row.get("duplicate")}


def clean_picks(picks, allowed):
    clean = []
    seen = set()
    for pick in picks or []:
        if not isinstance(pick, dict):
            continue
        reg = str(pick.get("reg") or "")
        if reg not in allowed or reg in seen:
            continue
        seen.add(reg)
        group = pick.get("group") if pick.get("group") in {"priced", "unpriced"} else "unpriced"
        clean.append({
            "reg": reg,
            "reason": str(pick.get("reason") or "")[:280],
            "group": group,
        })
        if len(clean) >= PICKS:
            break
    return clean


def run(messages, homes=None, email=None, conversation=None):
    key = desk.load_key()
    if not key:
        yield {"type": "error", "text": "The assistant is not available right now."}
        return
    conversation = clean_id(conversation) or uuid.uuid4().hex
    contents = transcript(messages, homes)
    if not contents or contents[-1]["role"] != "user":
        yield {"type": "error", "text": "Type the customer's requirement first."}
        return
    yield {"type": "status", "text": "Reading the conversation."}
    if needs_property_type(messages):
        yield {"type": "answer", "reply": ASK_TYPE, "picks": []}
        yield {"type": "done", "conversation": conversation}
        remember(email, conversation, messages, ASK_TYPE, [])
        return
    system = agent_note() + earlier_note(email, conversation)
    proposals = []
    reply = ""
    picks = []
    allowed = known_regs()
    for round_index in range(MAX_ROUNDS):
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": contents,
            "generationConfig": {"temperature": 0.2},
        }
        if round_index < MAX_ROUNDS - 1:
            body["tools"] = TOOLS
        try:
            payload = desk.gemini(key, body)
        except RuntimeError:
            yield {"type": "error", "text": "The assistant could not answer. Please try again."}
            return
        candidate = (payload.get("candidates") or [{}])[0]
        content = candidate.get("content") or {}
        parts = content.get("parts") or []
        if not parts:
            yield {"type": "error", "text": "The assistant could not answer. Please try again."}
            return
        contents.append({"role": "model", "parts": parts})
        calls = [part.get("functionCall") for part in parts if part.get("functionCall")]
        if not calls:
            text = "\n".join(part.get("text") or "" for part in parts)
            parsed = desk.parse_json_text(text)
            reply = str(parsed.get("reply") or text or "").strip()
            picks = parsed.get("picks") if isinstance(parsed.get("picks"), list) else []
            extra = parsed.get("proposals") if isinstance(parsed.get("proposals"), list) else []
            proposals.extend(extra)
            break
        responses = []
        for call in calls:
            name = call.get("name") or ""
            args = call.get("args") or {}
            result = call_tool(name, args, key)
            if name == "draft_note" and isinstance(result, dict) and result.get("proposal"):
                proposals.append(result["proposal"])
            spoken = tool_status(name, args, result)
            if spoken:
                yield {"type": "status", "text": spoken}
            responses.append({"functionResponse": {"name": name, "response": result}})
        contents.append({"role": "user", "parts": responses})
    else:
        reply = "I could not finish that. Please ask again."
    clean = clean_picks(picks, allowed)
    if not reply:
        reply = "Here is what I found."
    yield {"type": "answer", "reply": reply, "picks": clean}
    sent = set()
    for proposal in proposals[:4]:
        cleaned = desk.clean_proposal(proposal)
        if not cleaned:
            continue
        marker = (cleaned["kind"], cleaned["reg"], cleaned["text"], cleaned["amount"])
        if marker in sent:
            continue
        sent.add(marker)
        yield {"type": "proposal", "proposal": cleaned}
    remember(email, conversation, messages, reply, clean)
    yield {"type": "done", "conversation": conversation}
