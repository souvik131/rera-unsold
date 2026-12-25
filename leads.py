"""Customer lead qualification for the Parramato desk."""

import json
import re
import sqlite3
import threading
import uuid
from datetime import datetime, timezone

import desk
import listings

LEADS = desk.NOTES.parent / "leads.json"
LEADS_DB = desk.NOTES.parent / "leads.db"
LOCK = threading.Lock()
LANGUAGES = {
    "assamese": "Assamese",
    "bengali": "Bengali",
    "hindi": "Hindi",
    "english": "English",
}
USES = {
    "residential": "residential",
    "commercial": "commercial",
}
DEALS = {
    "buy": "buy",
    "rent": "rent",
}
QUESTIONS = {
    "language": "Which language is the customer comfortable with? Assamese, Bengali, Hindi, or English.",
    "use": "Is the customer looking for a residential or commercial property?",
    "deal": "Does the customer want to buy or rent?",
    "locality": "Which location does the customer prefer?",
    "size": "What area, size, or BHK does the customer want?",
    "budget": "What is the customer's preferred budget?",
    "phone": "What contact number should we use to reach the customer?",
}


def connect():
    LEADS_DB.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(LEADS_DB)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS leads (
            id TEXT PRIMARY KEY,
            phone TEXT,
            summary TEXT,
            at TEXT,
            payload TEXT NOT NULL
        )
        """
    )
    return conn


def json_leads():
    if not LEADS.exists():
        return []
    try:
        payload = json.loads(LEADS.read_text())
    except json.JSONDecodeError:
        return []
    rows = payload.get("leads") if isinstance(payload, dict) else None
    return rows if isinstance(rows, list) else []


def migrate_json(conn):
    count = conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
    if count:
        return
    for row in json_leads():
        if not isinstance(row, dict):
            continue
        lead_id = str(row.get("id") or uuid.uuid4().hex[:12])
        stored = dict(row)
        stored["id"] = lead_id
        conn.execute(
            "INSERT OR IGNORE INTO leads (id, phone, summary, at, payload) VALUES (?, ?, ?, ?, ?)",
            (
                lead_id,
                str(stored.get("phone") or ""),
                str(stored.get("summary") or ""),
                str(stored.get("at") or ""),
                json.dumps(stored, ensure_ascii=False),
            ),
        )
    conn.commit()


def row_lead(row):
    try:
        payload = json.loads(row["payload"])
    except (TypeError, json.JSONDecodeError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    payload["id"] = row["id"]
    if row["phone"] and not payload.get("phone"):
        payload["phone"] = row["phone"]
    if row["summary"] and not payload.get("summary"):
        payload["summary"] = row["summary"]
    if row["at"] and not payload.get("at"):
        payload["at"] = row["at"]
    payload["archived"] = bool(payload.get("archived"))
    payload["archived_at"] = payload.get("archived_at") or ""
    return payload


def load_leads():
    with LOCK:
        conn = connect()
        try:
            migrate_json(conn)
            rows = conn.execute("SELECT id, phone, summary, at, payload FROM leads ORDER BY at ASC, rowid ASC").fetchall()
        finally:
            conn.close()
    return [row_lead(row) for row in rows]


def save_leads(rows):
    with LOCK:
        conn = connect()
        try:
            conn.execute("DELETE FROM leads")
            for row in rows or []:
                if not isinstance(row, dict):
                    continue
                lead_id = str(row.get("id") or uuid.uuid4().hex[:12])
                stored = dict(row)
                stored["id"] = lead_id
                conn.execute(
                    "INSERT INTO leads (id, phone, summary, at, payload) VALUES (?, ?, ?, ?, ?)",
                    (
                        lead_id,
                        str(stored.get("phone") or ""),
                        str(stored.get("summary") or ""),
                        str(stored.get("at") or ""),
                        json.dumps(stored, ensure_ascii=False),
                    ),
                )
            conn.commit()
        finally:
            conn.close()


def blank_lead():
    return {
        "language": "",
        "use": "",
        "deal": "",
        "locality": "",
        "size": "",
        "bhk": "",
        "budget": "",
        "phone": "",
    }


def user_text(messages):
    return "\n".join(
        str((message or {}).get("text") or "")
        for message in messages or []
        if (message or {}).get("role") == "user"
    )


def latest_user(messages):
    for message in reversed(messages or []):
        if (message or {}).get("role") == "user":
            return str(message.get("text") or "").strip()
    return ""


def clean_choice(value, allowed, aliases):
    text = str(value or "").strip().lower().replace("-", " ")
    text = aliases.get(text, text)
    return text if text in allowed else ""


def clean_language(value):
    return clean_choice(value, LANGUAGES, {
        "asamiya": "assamese",
        "axomiya": "assamese",
        "bangla": "bengali",
        "bengali": "bengali",
        "hindi": "hindi",
        "english": "english",
    })


def clean_use(value):
    return clean_choice(value, USES, {
        "resi": "residential",
        "residence": "residential",
        "home": "residential",
        "flat": "residential",
        "house": "residential",
        "shop": "commercial",
        "office": "commercial",
    })


def clean_deal(value):
    return clean_choice(value, DEALS, {
        "purchase": "buy",
        "sale": "buy",
        "buying": "buy",
        "rental": "rent",
        "lease": "rent",
        "renting": "rent",
    })


def heuristic(messages):
    text = user_text(messages)
    lead = blank_lead()
    if re.search(r"\b(assamese|asamiya|axomiya)\b", text, re.I) or re.search(r"[\u0980-\u09FF]", text):
        lead["language"] = "assamese" if re.search(r"\b(assamese|asamiya|axomiya)\b", text, re.I) else lead["language"]
    if re.search(r"\b(bengali|bangla)\b", text, re.I):
        lead["language"] = "bengali"
    if re.search(r"\bhindi\b", text, re.I) or re.search(r"[\u0900-\u097F]", text):
        lead["language"] = lead["language"] or "hindi"
    if re.search(r"\benglish\b", text, re.I):
        lead["language"] = "english"
    if re.search(r"\b(commercial|shop|office)\b", text, re.I):
        lead["use"] = "commercial"
    elif re.search(r"\b(residential|resi|flat|apartment|home|house|bhk)\b", text, re.I):
        lead["use"] = "residential"
    if re.search(r"\b(rent|rental|lease)\b", text, re.I):
        lead["deal"] = "rent"
    elif re.search(r"\b(buy|purchase|sale|resale|new flat)\b", text, re.I):
        lead["deal"] = "buy"
    beds = re.search(r"\b([1-9])\s*(?:bhk|bedroom|bedrooms)\b", text, re.I)
    if beds:
        lead["bhk"] = beds.group(1)
        lead["size"] = f"{beds.group(1)} BHK"
        lead["use"] = lead["use"] or "residential"
    area = re.search(r"\b(\d+(?:\.\d+)?)\s*(sq\.?\s*ft|sqft|square feet|sft)\b", text, re.I)
    if area:
        lead["size"] = f"{area.group(1)} sq ft"
    budget = re.search(
        r"(?:under|below|upto|up to|budget(?:\s+of)?|within)?\s*(?:rs\.?|inr|₹)?\s*(\d+(?:\.\d+)?)\s*(lakh|lakhs|lac|lacs|crore|crores|cr|thousand|k)\b",
        text,
        re.I,
    )
    if budget:
        lead["budget"] = f"{budget.group(1)} {budget.group(2).lower()}"
    place = re.search(r"\b(?:near|around|in|at)\s+([A-Za-z][A-Za-z .]{2,40})", text)
    if place:
        lead["locality"] = place.group(1).strip(" .")
    phone = listings.clean_phone(text)
    if phone:
        lead["phone"] = phone
    return lead


def merge_lead(base, extra):
    lead = blank_lead()
    for key in lead:
        value = str((extra or {}).get(key) or (base or {}).get(key) or "").strip()
        if key == "language":
            value = clean_language(value)
        if key == "use":
            value = clean_use(value)
        if key == "deal":
            value = clean_deal(value)
        if key == "phone":
            value = listings.clean_phone(value)
        if key == "bhk":
            match = re.search(r"[1-9]", value)
            value = match.group(0) if match else ""
        if key == "locality":
            value = re.sub(r"^(near|around|in|at)\s+", "", value, flags=re.I).strip(" .")
        lead[key] = value[:80]
    if lead["bhk"] and not lead["size"]:
        lead["size"] = f"{lead['bhk']} BHK"
    if lead["size"] and not lead["bhk"]:
        match = re.search(r"\b([1-9])\s*bhk\b", lead["size"], re.I)
        if match:
            lead["bhk"] = match.group(1)
    return lead


def missing_fields(lead):
    order = ["language", "use", "deal", "locality"]
    if lead.get("use") == "residential":
        order.append("size")
    order.extend(["budget", "phone"])
    return [key for key in order if not lead.get(key)]


def model_extract(messages):
    key = desk.load_key()
    if not key:
        return {}
    transcript = []
    for message in messages or []:
        role = "Customer" if (message or {}).get("role") == "user" else "Desk"
        text = str((message or {}).get("text") or "").strip()
        if text:
            transcript.append(f"{role}: {text}")
    prompt = (
        "You qualify a customer lead for a broker in Guwahati.\n"
        "Read the conversation. Extract only what the customer has already said. Do not invent.\n"
        "language is assamese, bengali, hindi, english, or empty.\n"
        "use is residential, commercial, or empty.\n"
        "deal is buy, rent, or empty.\n"
        "size is the area, square feet, or BHK they asked for. bhk is the bedroom count if they named one.\n"
        "Ask the next missing question, one at a time, in the language the customer is comfortable with.\n"
        "Order: language, residential or commercial, buy or rent, preferred location, "
        "area or size or BHK if it is residential, budget, contact number.\n"
        "Reply with JSON only:\n"
        '{"reply":"","language":"","use":"","deal":"","locality":"","size":"","bhk":"","budget":"","phone":""}\n\n'
        + "\n".join(transcript[-24:])
    )
    try:
        payload = desk.gemini(key, {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.1},
        })
    except RuntimeError:
        return {}
    parts = (((payload.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
    text = "\n".join(part.get("text") or "" for part in parts)
    parsed = desk.parse_json_text(text)
    return parsed if isinstance(parsed, dict) else {}


def public_lead(lead):
    language = lead.get("language") or ""
    use = lead.get("use") or ""
    deal = lead.get("deal") or ""
    return {
        "language": language,
        "language_label": LANGUAGES.get(language, ""),
        "use": use,
        "use_label": USES.get(use, ""),
        "deal": deal,
        "deal_label": DEALS.get(deal, ""),
        "locality": lead.get("locality") or "",
        "size": lead.get("size") or "",
        "bhk": lead.get("bhk") or "",
        "budget": lead.get("budget") or "",
        "phone": lead.get("phone") or "",
    }


def summary_of(lead):
    bits = [
        LANGUAGES.get(lead.get("language") or "", ""),
        USES.get(lead.get("use") or "", ""),
        DEALS.get(lead.get("deal") or "", ""),
        lead.get("size") or "",
        lead.get("budget") or "",
        lead.get("locality") or "",
    ]
    return ", ".join(bit for bit in bits if bit)


def recent_same_lead(lead):
    phone = lead.get("phone") or ""
    summary = summary_of(lead)
    if not phone:
        return None
    for row in reversed(load_leads()[-8:]):
        if row.get("archived"):
            continue
        if row.get("phone") == phone and row.get("summary") == summary:
            return row
    return None


def save_lead(lead, email):
    existing = recent_same_lead(lead)
    if existing:
        return existing
    row = {
        "id": uuid.uuid4().hex[:12],
        **public_lead(lead),
        "summary": summary_of(lead),
        "by": email,
        "at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "archived": False,
        "archived_at": "",
    }
    with LOCK:
        conn = connect()
        try:
            migrate_json(conn)
            conn.execute(
                "INSERT INTO leads (id, phone, summary, at, payload) VALUES (?, ?, ?, ?, ?)",
                (
                    row["id"],
                    str(row.get("phone") or ""),
                    str(row.get("summary") or ""),
                    str(row.get("at") or ""),
                    json.dumps(row, ensure_ascii=False),
                ),
            )
            extra = conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0] - 400
            if extra > 0:
                conn.execute(
                    "DELETE FROM leads WHERE id IN (SELECT id FROM leads ORDER BY at ASC, rowid ASC LIMIT ?)",
                    (extra,),
                )
            conn.commit()
        finally:
            conn.close()
    return row


def write_lead(row):
    with LOCK:
        conn = connect()
        try:
            migrate_json(conn)
            conn.execute(
                "UPDATE leads SET phone = ?, summary = ?, at = ?, payload = ? WHERE id = ?",
                (
                    str(row.get("phone") or ""),
                    str(row.get("summary") or ""),
                    str(row.get("at") or ""),
                    json.dumps(row, ensure_ascii=False),
                    row["id"],
                ),
            )
            conn.commit()
        finally:
            conn.close()
    return row


def add_from_broker(data, email):
    lead = merge_lead(blank_lead(), data or {})
    missing = missing_fields(lead)
    if missing:
        raise ValueError(QUESTIONS[missing[0]])
    return save_lead(lead, email or "broker")


def set_archived(lead_id, archived):
    lead_id = str(lead_id or "").strip()
    if not lead_id:
        raise ValueError("Say which lead to archive.")
    for row in load_leads():
        if row.get("id") != lead_id:
            continue
        row["archived"] = bool(archived)
        row["archived_at"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat() if row["archived"] else ""
        return write_lead(row)
    raise ValueError("That lead is not on the desk.")


INBOUND_DID = "8064277174"


def clean_caller(value):
    digits = re.sub(r"\D", "", str(value or ""))
    if digits.startswith("91") and len(digits) >= 12:
        digits = digits[2:]
    if digits.startswith("0") and len(digits) == 11:
        digits = digits[1:]
    if len(digits) == 10:
        return digits
    return listings.clean_phone(value)


def caller_from_args(args):
    caller = clean_caller((args or {}).get("from_number"))
    if caller and caller != INBOUND_DID:
        return caller
    return ""


def save_from_voice(args, email):
    args = dict(args or {})
    caller = caller_from_args(args)
    lead = merge_lead(blank_lead(), args)
    if caller:
        lead["phone"] = caller
    elif not lead.get("phone"):
        spoken = clean_caller(args.get("phone"))
        if spoken:
            lead["phone"] = spoken
    missing = missing_fields(lead)
    if missing:
        return {"saved": False, "missing": missing, "ask": QUESTIONS[missing[0]]}
    saved = save_lead(lead, email or "voice")
    return {"saved": True, "lead": {"id": saved.get("id"), "summary": saved.get("summary")}}


def qualify(messages, email):
    if not latest_user(messages):
        return {
            "reply": QUESTIONS["language"],
            "lead": public_lead(blank_lead()),
            "saved": None,
            "missing": ["language"],
        }
    guessed = heuristic(messages)
    parsed = model_extract(messages)
    lead = merge_lead(guessed, parsed)
    missing = missing_fields(lead)
    if missing:
        reply = str(parsed.get("reply") or "").strip() or QUESTIONS[missing[0]]
        return {
            "reply": reply[:500],
            "lead": public_lead(lead),
            "saved": None,
            "missing": missing,
        }
    saved = save_lead(lead, email)
    reply = f"Lead saved. {saved.get('summary') or 'The requirement is complete.'} We can reach them on {saved.get('phone')}."
    return {
        "reply": reply,
        "lead": public_lead(lead),
        "saved": saved,
        "missing": [],
    }
