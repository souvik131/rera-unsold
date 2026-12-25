"""Customer lead qualification for the Parramato desk."""

import json
import os
import re
import uuid
from datetime import datetime, timezone

import desk
import listings

LEADS = desk.NOTES.parent / "leads.json"
TYPES = {
    "new_flat": "new flat",
    "resale_residential": "resale home",
    "resale_commercial": "resale commercial",
    "rent_residential": "home for rent",
    "rent_commercial": "commercial for rent",
    "land_sale": "land",
}
HOME_TYPES = {"new_flat", "resale_residential", "rent_residential"}
QUESTIONS = {
    "property_type": "What type of property is the customer interested in? A new flat, a resale home, resale commercial, a home for rent, commercial for rent, or land.",
    "bhk": "How many bedrooms does the customer want?",
    "budget": "What is the customer's budget?",
    "locality": "Which locality should I look in?",
    "move": "When does the customer want to move?",
    "finance": "Will the customer pay by loan or cash?",
    "site_visit": "Does the customer want a site visit?",
    "name": "What is the customer's name?",
    "phone": "What is the customer's phone number?",
}
TYPE_PATTERNS = (
    ("new_flat", re.compile(r"\b(new flats?|rera|under construction|handover|handing over)\b", re.I)),
    ("resale_commercial", re.compile(r"\b(resale commercial|commercial resale|resale (shop|office)|second[- ]hand (shop|office))\b", re.I)),
    ("rent_commercial", re.compile(r"\b((commercial|shop|office).{0,12}(rent|rental|lease)|(rent|rental|lease).{0,12}(commercial|shop|office))\b", re.I)),
    ("rent_residential", re.compile(r"\b((home|house|flat|apartment).{0,12}(rent|rental|lease)|(rent|rental|lease).{0,12}(home|house|flat|apartment)|for rent)\b", re.I)),
    ("resale_residential", re.compile(r"\b(resale|re-sale|second[- ]hand)\b", re.I)),
    ("land_sale", re.compile(r"\b(land|plot|katha|bigha)\b", re.I)),
    ("rent_residential", re.compile(r"\b(rent|rental|lease)\b", re.I)),
    ("resale_commercial", re.compile(r"\b(commercial|shop|office)\b", re.I)),
)


def load_leads():
    if not LEADS.exists():
        return []
    try:
        payload = json.loads(LEADS.read_text())
    except json.JSONDecodeError:
        return []
    rows = payload.get("leads") if isinstance(payload, dict) else None
    return rows if isinstance(rows, list) else []


def save_leads(rows):
    LEADS.parent.mkdir(parents=True, exist_ok=True)
    tmp = LEADS.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"leads": rows}, ensure_ascii=False, indent=2))
    os.replace(tmp, LEADS)


def blank_lead():
    return {
        "property_type": "",
        "bhk": "",
        "budget": "",
        "locality": "",
        "move": "",
        "finance": "",
        "site_visit": "",
        "name": "",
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


def clean_type(value):
    text = str(value or "").strip().lower().replace(" ", "_").replace("-", "_")
    aliases = {
        "new_flats": "new_flat",
        "rera": "new_flat",
        "new": "new_flat",
        "resale": "resale_residential",
        "resale_home": "resale_residential",
        "rent": "rent_residential",
        "rental": "rent_residential",
        "commercial": "resale_commercial",
        "land": "land_sale",
        "plot": "land_sale",
    }
    text = aliases.get(text, text)
    return text if text in TYPES else ""


def heuristic(messages):
    text = user_text(messages)
    lead = blank_lead()
    for kind, pattern in TYPE_PATTERNS:
        if pattern.search(text):
            lead["property_type"] = kind
            break
    beds = re.search(r"\b([1-9])\s*(?:bhk|bedroom|bedrooms)\b", text, re.I)
    if beds:
        lead["bhk"] = beds.group(1)
    budget = re.search(
        r"(?:under|below|upto|up to|budget(?:\s+of)?|within)?\s*(?:rs\.?|inr|₹)?\s*(\d+(?:\.\d+)?)\s*(lakh|lakhs|lac|lacs|crore|crores|cr)\b",
        text,
        re.I,
    )
    if budget:
        lead["budget"] = f"{budget.group(1)} {budget.group(2).lower()}"
    place = re.search(r"\b(?:near|around|in|at)\s+([A-Za-z][A-Za-z .]{2,40})", text)
    if place:
        lead["locality"] = place.group(1).strip(" .")
    if re.search(r"\b(loan|home loan|finance)\b", text, re.I):
        lead["finance"] = "loan"
    elif re.search(r"\bcash\b", text, re.I):
        lead["finance"] = "cash"
    if re.search(r"\b(site visit|visit the site|want to visit)\b", text, re.I):
        lead["site_visit"] = "yes"
    elif re.search(r"\b(no visit|not now|later)\b", text, re.I):
        lead["site_visit"] = "no"
    move = re.search(r"\b(?:move|moving|shift|ready)\s+(?:in|by|within)?\s*([A-Za-z0-9 ,]{3,40})", text, re.I)
    if move:
        lead["move"] = move.group(1).strip(" .")
    name = re.search(r"\b(?:my name is|i am|i'm|name is)\s+([A-Za-z][A-Za-z .]{1,40})", text, re.I)
    if name:
        lead["name"] = name.group(1).strip(" .")
    phone = listings.clean_phone(text)
    if phone:
        lead["phone"] = phone
    return lead


def merge_lead(base, extra):
    lead = blank_lead()
    for key in lead:
        value = str((extra or {}).get(key) or (base or {}).get(key) or "").strip()
        if key == "property_type":
            value = clean_type(value)
        if key == "phone":
            value = listings.clean_phone(value)
        if key == "bhk":
            match = re.search(r"[1-9]", value)
            value = match.group(0) if match else ""
        if key == "locality":
            value = re.sub(r"^(near|around|in|at)\s+", "", value, flags=re.I).strip(" .")
        lead[key] = value[:80]
    return lead


def missing_fields(lead):
    order = ["property_type"]
    if lead.get("property_type") in HOME_TYPES:
        order.append("bhk")
    order.extend(["budget", "locality", "move", "finance", "site_visit", "name", "phone"])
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
        "property_type must be one of: new_flat, resale_residential, resale_commercial, "
        "rent_residential, rent_commercial, land_sale, or empty.\n"
        "finance is loan, cash, or empty. site_visit is yes, no, or empty.\n"
        "Ask the next missing question, one at a time, in the language of the latest customer message.\n"
        "Order: property type, bedroom if it is a home, budget, locality, when they want to move, "
        "loan or cash, site visit, name, phone.\n"
        "Reply with JSON only:\n"
        '{"reply":"","property_type":"","bhk":"","budget":"","locality":"","move":"",'
        '"finance":"","site_visit":"","name":"","phone":""}\n\n'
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
    kind = lead.get("property_type") or ""
    return {
        "property_type": kind,
        "property_label": TYPES.get(kind, ""),
        "bhk": lead.get("bhk") or "",
        "budget": lead.get("budget") or "",
        "locality": lead.get("locality") or "",
        "move": lead.get("move") or "",
        "finance": lead.get("finance") or "",
        "site_visit": lead.get("site_visit") or "",
        "name": lead.get("name") or "",
        "phone": lead.get("phone") or "",
    }


def summary_of(lead):
    bits = [
        TYPES.get(lead.get("property_type") or "", ""),
        f"{lead['bhk']} BHK" if lead.get("bhk") else "",
        lead.get("budget") or "",
        lead.get("locality") or "",
        lead.get("move") or "",
        lead.get("finance") or "",
        "site visit" if lead.get("site_visit") == "yes" else "",
    ]
    return ", ".join(bit for bit in bits if bit)


def save_lead(lead, email):
    row = {
        "id": uuid.uuid4().hex[:12],
        **public_lead(lead),
        "summary": summary_of(lead),
        "by": email,
        "at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
    }
    rows = load_leads()
    rows.append(row)
    save_leads(rows[-400:])
    return row


def qualify(messages, email):
    if not latest_user(messages):
        return {
            "reply": QUESTIONS["property_type"],
            "lead": public_lead(blank_lead()),
            "saved": None,
            "missing": ["property_type"],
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
    name = saved.get("name") or "the customer"
    reply = f"Lead saved for {name}. {saved.get('summary') or 'The requirement is complete.'}"
    return {
        "reply": reply,
        "lead": public_lead(lead),
        "saved": saved,
        "missing": [],
    }
