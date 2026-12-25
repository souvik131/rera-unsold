"""Broker listings beside the RERA register.

Resale and rent homes live here. Contacts, photos, videos, and geotags can
also sit on a RERA project. The filing itself is not rewritten.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

import desk

ROOT = Path(__file__).parent
DATA = Path(os.environ.get("PARRAMATO_DATA", ROOT / "data"))
BOOK = Path(os.environ.get("PARRAMATO_LISTINGS", DATA / "listings.json"))
OVERLAYS = Path(os.environ.get("PARRAMATO_OVERLAYS", DATA / "overlays.json"))
MEDIA = Path(os.environ.get("PARRAMATO_MEDIA", DATA / "media"))

KINDS = {
    "resale_residential",
    "resale_commercial",
    "rent_residential",
    "rent_commercial",
}
ROLES = {"owner", "guard", "builder", "broker"}
MEDIA_TAGS = {
    "",
    "bedroom",
    "bathroom",
    "kitchen",
    "living",
    "balcony",
    "exterior",
    "floor",
    "parking",
    "other",
}
PHOTO_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/heic": ".heic"}
VIDEO_TYPES = {"video/mp4": ".mp4", "video/quicktime": ".mov", "video/webm": ".webm"}
PHONE_RE = re.compile(r"(?:\+91[\s-]*)?[6-9]\d{9}")
MAPS_RE = re.compile(
    r"https?://(?:maps\.app\.goo\.gl|goo\.gl/maps|maps\.google\.com|www\.google\.com/maps)[^\s]+",
    re.I,
)
COORD_RE = re.compile(r"(-?\d{1,2}\.\d+)\s*,\s*(-?\d{1,3}\.\d+)")


def now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def data_dir():
    DATA.mkdir(parents=True, exist_ok=True)
    MEDIA.mkdir(parents=True, exist_ok=True)
    return DATA


def read_json(path, fallback):
    if not path.exists():
        return fallback
    try:
        payload = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return fallback
    return payload if isinstance(payload, type(fallback)) else fallback


def write_json(path, payload):
    data_dir()
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
    os.replace(tmp, path)


def load_listings():
    payload = read_json(BOOK, {"listings": []})
    rows = payload.get("listings") if isinstance(payload, dict) else None
    return rows if isinstance(rows, list) else []


def save_listings(rows):
    write_json(BOOK, {"listings": rows})


def load_overlays():
    payload = read_json(OVERLAYS, {"overlays": {}})
    rows = payload.get("overlays") if isinstance(payload, dict) else None
    return rows if isinstance(rows, dict) else {}


def save_overlays(rows):
    write_json(OVERLAYS, {"overlays": rows})


def clean_phone(value):
    digits = re.sub(r"\D", "", str(value or ""))
    if digits.startswith("91") and len(digits) == 12:
        digits = digits[2:]
    if len(digits) == 10 and digits[0] in "6789":
        return digits
    return ""


def clean_role(value):
    role = str(value or "").strip().lower()
    if role in {"sales", "builder/sales", "promoter"}:
        return "builder"
    return role if role in ROLES else "owner"


def clean_kind(value):
    kind = str(value or "").strip().lower().replace(" ", "_").replace("-", "_")
    aliases = {
        "resale": "resale_residential",
        "sale": "resale_residential",
        "residential_sale": "resale_residential",
        "commercial_sale": "resale_commercial",
        "rent": "rent_residential",
        "residential_rent": "rent_residential",
        "commercial_rent": "rent_commercial",
        "shop_rent": "rent_commercial",
        "shop": "rent_commercial",
    }
    kind = aliases.get(kind, kind)
    return kind if kind in KINDS else ""


def clean_number(value):
    if value in (None, ""):
        return None
    try:
        number = float(str(value).replace(",", "").replace("₹", "").strip())
    except (TypeError, ValueError):
        return None
    if number < 0:
        return None
    if abs(number - round(number)) < 1e-6:
        return int(round(number))
    return round(number, 2)


def clean_text(value, limit=200):
    return " ".join(str(value or "").split())[:limit]


def clean_contacts(rows):
    found = []
    seen = set()
    for row in rows or []:
        if isinstance(row, str):
            phone = clean_phone(row)
            role = "owner"
            name = ""
        elif isinstance(row, dict):
            phone = clean_phone(row.get("phone") or row.get("number"))
            role = clean_role(row.get("role"))
            name = clean_text(row.get("name"), 80)
        else:
            continue
        if not phone or (phone, role) in seen:
            continue
        seen.add((phone, role))
        found.append({"role": role, "phone": phone, "name": name})
    return found[:8]


def clean_media_tag(value):
    tag = str(value or "").strip().lower()
    return tag if tag in MEDIA_TAGS else ""


def property_id(value):
    text = str(value or "").strip()
    if text.startswith("lst:") or text.startswith("rera:"):
        return text
    if text.startswith("lst_"):
        return "lst:" + text
    if text:
        return "rera:" + text
    return ""


def listing_key(value):
    text = property_id(value)
    return text[4:] if text.startswith("lst:") else ""


def rera_key(value):
    text = property_id(value)
    return text[5:] if text.startswith("rera:") else ""


def find_listing(listing_id):
    key = listing_key(listing_id) or str(listing_id or "")
    for row in load_listings():
        if row.get("id") == key:
            return row
    return None


def known_rera(reg):
    return any(row.get("reg") == reg for row in desk.load_inventory())


def empty_overlay():
    return {"contacts": [], "media": [], "lat": None, "lng": None, "maps_url": "", "place": ""}


def overlay_for(pid):
    pid = property_id(pid)
    if pid.startswith("lst:"):
        row = find_listing(pid)
        if not row:
            return None
        return {
            "contacts": row.get("contacts") or [],
            "media": row.get("media") or [],
            "lat": row.get("lat"),
            "lng": row.get("lng"),
            "maps_url": row.get("maps_url") or "",
            "place": row.get("place") or "",
        }
    overlays = load_overlays()
    found = overlays.get(pid) or overlays.get(rera_key(pid))
    if not isinstance(found, dict):
        return empty_overlay()
    base = empty_overlay()
    base.update({key: found.get(key, base[key]) for key in base})
    return base


def save_overlay(pid, overlay):
    pid = property_id(pid)
    if pid.startswith("lst:"):
        rows = load_listings()
        key = listing_key(pid)
        for index, row in enumerate(rows):
            if row.get("id") != key:
                continue
            row.update({
                "contacts": overlay.get("contacts") or [],
                "media": overlay.get("media") or [],
                "lat": overlay.get("lat"),
                "lng": overlay.get("lng"),
                "maps_url": overlay.get("maps_url") or "",
                "place": overlay.get("place") or row.get("place") or "",
                "updated_at": now(),
            })
            rows[index] = row
            save_listings(rows)
            return row
        raise ValueError("That listing is not on the desk.")
    reg = rera_key(pid)
    if not known_rera(reg):
        raise ValueError("That home is not in the inventory.")
    overlays = load_overlays()
    overlays[pid] = overlay
    save_overlays(overlays)
    return overlay


def public_listing(row):
    return {
        "id": "lst:" + row.get("id"),
        "kind": row.get("kind"),
        "title": row.get("title") or "",
        "place": row.get("place") or "",
        "landmark": row.get("landmark") or "",
        "building": row.get("building") or "",
        "bhk": row.get("bhk") or "",
        "carpet_sqft": row.get("carpet_sqft"),
        "super_sqft": row.get("super_sqft"),
        "floor": row.get("floor") or "",
        "floors_total": row.get("floors_total") or "",
        "year": row.get("year") or "",
        "price": row.get("price"),
        "price_note": row.get("price_note") or "",
        "rent_psf": row.get("rent_psf"),
        "deposit": row.get("deposit"),
        "negotiable": bool(row.get("negotiable")),
        "amenities": row.get("amenities") or [],
        "notes": row.get("notes") or "",
        "raw": row.get("raw") or "",
        "lat": row.get("lat"),
        "lng": row.get("lng"),
        "maps_url": row.get("maps_url") or "",
        "contacts": row.get("contacts") or [],
        "media": row.get("media") or [],
        "created_at": row.get("created_at") or "",
        "updated_at": row.get("updated_at") or "",
    }


def book_payload():
    listings = [public_listing(row) for row in load_listings()]
    overlays = {}
    for key, value in load_overlays().items():
        pid = property_id(key)
        overlays[pid] = overlay_for(pid)
    return {"listings": listings, "overlays": overlays}


def listing_from(data, existing=None):
    existing = existing or {}
    kind = clean_kind(data.get("kind") or existing.get("kind"))
    if not kind:
        raise ValueError("Say whether this is a resale or a rent, and whether it is a home or a commercial space.")
    title = clean_text(data.get("title") or existing.get("title") or data.get("building") or data.get("place"), 120)
    if not title:
        raise ValueError("Give the listing a name or a place.")
    amenities = data.get("amenities")
    if isinstance(amenities, str):
        amenities = [part.strip() for part in re.split(r"[,;\n]", amenities) if part.strip()]
    if not isinstance(amenities, list):
        amenities = existing.get("amenities") or []
    contacts = clean_contacts(data.get("contacts") if "contacts" in data else existing.get("contacts"))
    lat = data.get("lat") if "lat" in data else existing.get("lat")
    lng = data.get("lng") if "lng" in data else existing.get("lng")
    try:
        lat = float(lat) if lat not in (None, "") else None
        lng = float(lng) if lng not in (None, "") else None
    except (TypeError, ValueError):
        lat, lng = existing.get("lat"), existing.get("lng")
    row = {
        "id": existing.get("id") or ("lst_" + uuid.uuid4().hex[:10]),
        "kind": kind,
        "title": title,
        "place": clean_text(data.get("place") if "place" in data else existing.get("place"), 80),
        "landmark": clean_text(data.get("landmark") if "landmark" in data else existing.get("landmark"), 80),
        "building": clean_text(data.get("building") if "building" in data else existing.get("building"), 80),
        "bhk": desk.clean_bhk(data.get("bhk") if "bhk" in data else existing.get("bhk")),
        "carpet_sqft": clean_number(data.get("carpet_sqft") if "carpet_sqft" in data else existing.get("carpet_sqft")),
        "super_sqft": clean_number(data.get("super_sqft") if "super_sqft" in data else existing.get("super_sqft")),
        "floor": clean_text(data.get("floor") if "floor" in data else existing.get("floor"), 20),
        "floors_total": clean_text(data.get("floors_total") if "floors_total" in data else existing.get("floors_total"), 20),
        "year": clean_text(data.get("year") if "year" in data else existing.get("year"), 12),
        "price": clean_number(data.get("price") if "price" in data else existing.get("price")),
        "price_note": clean_text(data.get("price_note") if "price_note" in data else existing.get("price_note"), 80),
        "rent_psf": clean_number(data.get("rent_psf") if "rent_psf" in data else existing.get("rent_psf")),
        "deposit": clean_number(data.get("deposit") if "deposit" in data else existing.get("deposit")),
        "negotiable": bool(data.get("negotiable") if "negotiable" in data else existing.get("negotiable")),
        "amenities": [clean_text(item, 40) for item in amenities][:12],
        "notes": clean_text(data.get("notes") if "notes" in data else existing.get("notes"), 400),
        "raw": str(data.get("raw") if "raw" in data else existing.get("raw") or "")[:2000],
        "lat": lat,
        "lng": lng,
        "maps_url": clean_text(data.get("maps_url") if "maps_url" in data else existing.get("maps_url"), 300),
        "contacts": contacts,
        "media": existing.get("media") or [],
        "created_by": existing.get("created_by") or "",
        "created_at": existing.get("created_at") or now(),
        "updated_at": now(),
    }
    return row


def store_listing(data, email):
    listing_id = listing_key(data.get("id"))
    rows = load_listings()
    existing = None
    if listing_id:
        existing = next((row for row in rows if row.get("id") == listing_id), None)
        if not existing:
            raise ValueError("That listing is not on the desk.")
    row = listing_from(data, existing)
    if not existing:
        row["created_by"] = email
        rows.append(row)
    else:
        rows = [row if item.get("id") == row["id"] else item for item in rows]
    save_listings(rows)
    return public_listing(row)


def add_contact(pid, contact, email=""):
    overlay = overlay_for(pid)
    if overlay is None:
        raise ValueError("That property is not on the desk.")
    contacts = clean_contacts((overlay.get("contacts") or []) + [contact])
    overlay["contacts"] = contacts
    save_overlay(pid, overlay)
    return overlay


def set_geo(pid, lat=None, lng=None, maps_url="", place=""):
    overlay = overlay_for(pid)
    if overlay is None:
        raise ValueError("That property is not on the desk.")
    pin = resolve_pin(maps_url, lat, lng)
    if not pin:
        raise ValueError("That location could not be placed.")
    overlay["lat"] = pin["lat"]
    overlay["lng"] = pin["lng"]
    overlay["maps_url"] = pin.get("maps_url") or maps_url or overlay.get("maps_url") or ""
    if place:
        overlay["place"] = clean_text(place, 80)
    save_overlay(pid, overlay)
    return overlay


def media_meta(media_id):
    media_id = re.sub(r"[^a-zA-Z0-9]", "", str(media_id or ""))
    if not media_id:
        return None
    folder = MEDIA
    if not folder.exists():
        return None
    for path in folder.glob(media_id + ".*"):
        if path.is_file():
            return path
    return None


def attach_media(pid, filename, content_type, blob, tag="", email=""):
    overlay = overlay_for(pid)
    if overlay is None:
        raise ValueError("That property is not on the desk.")
    kind = (content_type or "").split(";", 1)[0].strip().lower()
    suffix = PHOTO_TYPES.get(kind) or VIDEO_TYPES.get(kind)
    if not suffix:
        name = (filename or "").lower()
        if name.endswith((".jpg", ".jpeg")):
            kind, suffix = "image/jpeg", ".jpg"
        elif name.endswith(".png"):
            kind, suffix = "image/png", ".png"
        elif name.endswith(".webp"):
            kind, suffix = "image/webp", ".webp"
        elif name.endswith(".mp4"):
            kind, suffix = "video/mp4", ".mp4"
        elif name.endswith(".mov"):
            kind, suffix = "video/quicktime", ".mov"
        elif name.endswith(".webm"):
            kind, suffix = "video/webm", ".webm"
    if not suffix:
        raise ValueError("Upload a photo or a video.")
    limit = 12_000_000 if kind.startswith("image/") else 45_000_000
    if not blob or len(blob) > limit:
        raise ValueError("That file is too large." if blob else "The file was empty.")
    data_dir()
    media_id = uuid.uuid4().hex[:16]
    path = MEDIA / (media_id + suffix)
    path.write_bytes(blob)
    item = {
        "id": media_id,
        "type": "video" if kind.startswith("video/") else "photo",
        "tag": clean_media_tag(tag),
        "name": clean_text(filename, 80),
        "content_type": kind,
        "by": email,
        "at": now(),
    }
    overlay["media"] = (overlay.get("media") or []) + [item]
    save_overlay(pid, overlay)
    return item


def parse_coords_from_url(url):
    text = str(url or "")
    match = COORD_RE.search(text)
    if match:
        return float(match.group(1)), float(match.group(2))
    parsed = urlparse(text)
    query = parse_qs(parsed.query)
    for key in ("q", "query", "ll"):
        if query.get(key):
            match = COORD_RE.search(query[key][0])
            if match:
                return float(match.group(1)), float(match.group(2))
    return None


def expand_maps_url(url):
    text = str(url or "").strip()
    if not text:
        return ""
    if "maps.app.goo.gl" not in text and "goo.gl/maps" not in text:
        return text
    try:
        req = Request(text, method="GET", headers={"User-Agent": "Parramato/1.0"})
        with urlopen(req, timeout=10) as res:
            return res.geturl() or text
    except OSError:
        return text


def resolve_pin(maps_url="", lat=None, lng=None):
    try:
        if lat not in (None, "") and lng not in (None, ""):
            lat_f, lng_f = float(lat), float(lng)
            if desk.in_guwahati(lat_f, lng_f) or (25.8 <= lat_f <= 26.5 and 91.3 <= lng_f <= 92.2):
                return {"lat": lat_f, "lng": lng_f, "maps_url": maps_url or ""}
    except (TypeError, ValueError):
        pass
    url = expand_maps_url(maps_url)
    coords = parse_coords_from_url(url) or parse_coords_from_url(maps_url)
    if coords:
        return {"lat": coords[0], "lng": coords[1], "maps_url": maps_url or url}
    if maps_url:
        placed = desk.google_place(maps_url)
        if placed:
            return {"lat": placed["lat"], "lng": placed["lng"], "maps_url": maps_url}
    return None


def extract_phones(text):
    found = []
    for match in PHONE_RE.findall(text or ""):
        phone = clean_phone(match)
        if phone and phone not in found:
            found.append(phone)
    return found


def heuristic_parse(text):
    raw = str(text or "").strip()
    lower = raw.lower()
    kind = ""
    commercial = bool(re.search(r"\b(shop|commercial|office|showroom|sqft\+|rs/sqft|/sqft)\b", lower) or (re.search(r"\bgf\b", lower) and not re.search(r"\bbhk\b", lower)))
    if commercial:
        kind = "rent_commercial" if re.search(r"\brent\b", lower) or "rs/sqft" in lower or "/sqft" in lower or re.search(r"\bsd\b", lower) else "resale_commercial"
    elif re.search(r"\bsale\b|\blakh\b|\bcrore\b", lower):
        kind = "resale_residential"
    elif re.search(r"\brent\b|\bbhk\b", lower):
        kind = "rent_residential"
    bhk = ""
    match = re.search(r"(\d)\s*bhk", lower)
    if match:
        bhk = match.group(1)
    carpet = None
    match = re.search(r"(\d+(?:\.\d+)?)\s*(?:sq\.?\s*ft|sqft)", lower)
    if match:
        carpet = clean_number(match.group(1))
    rent_psf = None
    match = re.search(r"(\d+(?:\.\d+)?)\s*(?:rs|₹)?\s*/\s*sq", lower)
    if match:
        rent_psf = clean_number(match.group(1))
    price = None
    match = re.search(r"(?:sale|rent)?\s*(\d+(?:\.\d+)?)\s*(lakh|lac|crore|k)\b", lower)
    if match:
        amount = float(match.group(1))
        unit = match.group(2)
        price = int(amount * (10_000_000 if unit == "crore" else 100_000 if unit in {"lakh", "lac"} else 1_000))
    elif re.search(r"rent\s*(\d+(?:\.\d+)?)\s*k", lower):
        price = int(float(re.search(r"rent\s*(\d+(?:\.\d+)?)\s*k", lower).group(1)) * 1000)
    if price is None and rent_psf and carpet:
        price = int(rent_psf * carpet)
    maps = ""
    found_maps = MAPS_RE.search(raw)
    if found_maps:
        maps = found_maps.group(0)
    contacts = []
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    for index, line in enumerate(lines):
        phones = extract_phones(line)
        if not phones:
            continue
        role_hit = re.search(r"\b(owner|guard|builder|broker|sales)\b", line, re.I)
        if not role_hit and index + 1 < len(lines):
            role_hit = re.search(r"\b(owner|guard|builder|broker|sales)\b", lines[index + 1], re.I)
        if not role_hit and index > 0:
            role_hit = re.search(r"\b(owner|guard|builder|broker|sales)\b", lines[index - 1], re.I)
        role = clean_role(role_hit.group(1)) if role_hit else "owner"
        for phone in phones:
            contacts.append({"role": role, "phone": phone, "name": ""})
    place = ""
    for line in lines:
        if extract_phones(line) or MAPS_RE.search(line):
            continue
        if re.search(r"bhk|sqft|floor|rent|sale|lakh|lift|security", line, re.I):
            continue
        if 2 < len(line) < 40:
            place = line
            break
    title = place or (f"{bhk} BHK" if bhk else "Listing")
    return {
        "kind": kind or "rent_residential",
        "title": title,
        "place": place,
        "bhk": bhk,
        "carpet_sqft": carpet,
        "price": price,
        "rent_psf": rent_psf,
        "maps_url": maps,
        "contacts": contacts,
        "raw": raw,
        "negotiable": "negotiable" in lower,
    }


def parse_listing(text):
    raw = str(text or "").strip()
    if len(raw) < 8:
        raise ValueError("Paste the listing text first.")
    draft = heuristic_parse(raw)
    key = desk.load_key()
    if not key:
        pin = resolve_pin(draft.get("maps_url"))
        if pin:
            draft["lat"], draft["lng"] = pin["lat"], pin["lng"]
        return draft
    prompt = (
        "Turn this Guwahati broker listing into JSON. Use only facts in the text. "
        "kind is resale_residential, resale_commercial, rent_residential, or rent_commercial. "
        "price is rupees: monthly rent, or sale price. "
        "contacts is a list of {role, phone, name}. role is owner, guard, builder, or broker. "
        "If a maps link or coordinates are present, copy maps_url. "
        "Leave a field empty or null when the text does not say it.\n\n"
        + raw[:2000]
        + '\n\nReply JSON only: {"kind":"","title":"","place":"","landmark":"","building":"",'
        '"bhk":"","carpet_sqft":null,"super_sqft":null,"floor":"","floors_total":"","year":"",'
        '"price":null,"price_note":"","rent_psf":null,"deposit":null,"negotiable":false,'
        '"amenities":[],"notes":"","maps_url":"","contacts":[]}'
    )
    try:
        payload = desk.gemini(key, {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0},
        })
        parts = ((payload.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
        parsed = desk.parse_json_text("\n".join(part.get("text") or "" for part in parts))
        if isinstance(parsed, dict) and parsed.get("kind"):
            draft.update({key: parsed.get(key, draft.get(key)) for key in parsed})
    except RuntimeError:
        pass
    draft["kind"] = clean_kind(draft.get("kind")) or draft.get("kind")
    draft["contacts"] = clean_contacts(draft.get("contacts"))
    draft["raw"] = raw
    pin = resolve_pin(draft.get("maps_url"), draft.get("lat"), draft.get("lng"))
    if pin:
        draft["lat"], draft["lng"] = pin["lat"], pin["lng"]
        draft["maps_url"] = pin.get("maps_url") or draft.get("maps_url") or ""
    return draft


def search_listings(args=None):
    args = args or {}
    kind = clean_kind(args.get("kind"))
    bhk = desk.clean_bhk(args.get("bhk"))
    area = clean_text(args.get("area"), 40).lower()
    query = clean_text(args.get("query"), 80).lower()
    budget = clean_number(args.get("budget_max"))
    found = []
    for row in load_listings():
        if kind and row.get("kind") != kind:
            continue
        if bhk and str(row.get("bhk") or "") != bhk:
            continue
        blob = " ".join([
            row.get("title") or "",
            row.get("place") or "",
            row.get("landmark") or "",
            row.get("building") or "",
            row.get("notes") or "",
        ]).lower()
        if area and area not in blob:
            continue
        if query and query not in blob:
            continue
        price = row.get("price")
        if budget is not None and price is not None and price > budget:
            continue
        found.append(public_listing(row))
    return {"matched": len(found), "listings": found[:8]}
