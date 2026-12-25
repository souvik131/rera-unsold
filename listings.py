"""Broker listings beside the RERA register.

Resale, rent, and land sit here. Contacts, photos, videos, and geotags can
also sit on a RERA project. The filing itself is not rewritten.
"""

from __future__ import annotations

import html
import json
import os
import re
import tempfile
import uuid
import zipfile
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
    "land_sale",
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
        "land": "land_sale",
        "plot": "land_sale",
        "land_sale": "land_sale",
        "plot_sale": "land_sale",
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
        "plot_area": row.get("plot_area"),
        "plot_unit": row.get("plot_unit") or "",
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
        "omitted_media": row.get("omitted_media") or [],
        "archived": bool(row.get("archived")),
        "archived_at": row.get("archived_at") or "",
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
        raise ValueError("Say whether this is a resale, a rent, or land for sale.")
    title = clean_text(data.get("title") or existing.get("title") or data.get("building") or data.get("place"), 120)
    if not title and kind == "land_sale":
        title = "Land for sale"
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
        "plot_area": clean_number(data.get("plot_area") if "plot_area" in data else existing.get("plot_area")),
        "plot_unit": clean_text(data.get("plot_unit") if "plot_unit" in data else existing.get("plot_unit"), 16) or ("katha" if kind == "land_sale" else ""),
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
        "omitted_media": existing.get("omitted_media") or [],
        "archived": bool(existing.get("archived")),
        "archived_at": existing.get("archived_at") or "",
        "created_by": existing.get("created_by") or "",
        "created_at": existing.get("created_at") or now(),
        "updated_at": now(),
    }
    if "omitted_media" in data and isinstance(data.get("omitted_media"), list):
        row["omitted_media"] = [clean_text(item, 40) for item in data.get("omitted_media") if clean_text(item, 40)]
    return row


def store_listing(data, email, require_contact=True):
    listing_id = listing_key(data.get("id"))
    rows = load_listings()
    existing = None
    if listing_id:
        existing = next((row for row in rows if row.get("id") == listing_id), None)
        if not existing:
            raise ValueError("That listing is not on the desk.")
    row = listing_from(data, existing)
    if require_contact and not row.get("contacts"):
        raise ValueError("A contact number is required.")
    if not existing:
        row["created_by"] = email
        rows.append(row)
    else:
        rows = [row if item.get("id") == row["id"] else item for item in rows]
    save_listings(rows)
    return public_listing(row)


def set_archived(pid, archived):
    key = listing_key(pid) or str(pid or "")
    rows = load_listings()
    for index, row in enumerate(rows):
        if row.get("id") != key:
            continue
        row["archived"] = bool(archived)
        row["archived_at"] = now() if row["archived"] else ""
        row["updated_at"] = now()
        rows[index] = row
        save_listings(rows)
        return public_listing(row)
    raise ValueError("That listing is not on the desk.")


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
    existing_media = overlay.get("media") or []
    source_name = Path(filename or "").name
    if source_name:
        found = next((item for item in existing_media if Path(item.get("name") or "").name == source_name), None)
        if found:
            return found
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
    overlay["media"] = existing_media + [item]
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
    land = bool(re.search(r"\b(land|plot|katha|bigha|decimal)\b", lower) and not re.search(r"\bbhk\b", lower))
    commercial = bool(re.search(r"\b(shop|commercial|office|showroom|sqft\+|rs/sqft|/sqft)\b", lower) or (re.search(r"\bgf\b", lower) and not re.search(r"\bbhk\b", lower)))
    if land:
        kind = "land_sale"
    elif commercial:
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
    match = re.search(r"(?:sale|rent)?\s*(\d+(?:\.\d+)?)\s*(lakhs?|lacs?|crores?|k)\b", lower)
    if match:
        amount = float(match.group(1))
        unit = match.group(2)
        price = int(amount * (10_000_000 if unit.startswith("crore") else 100_000 if unit.startswith(("lakh", "lac")) else 1_000))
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
    plot_area = None
    plot_unit = ""
    match = re.search(r"(\d+(?:\.\d+)?)\s*(katha|bigha|decimal|sq\.?\s*ft|sqft)", lower)
    if match and kind == "land_sale":
        plot_area = clean_number(match.group(1))
        unit = match.group(2)
        plot_unit = "sqft" if "sq" in unit else unit
    title = place or (f"{bhk} BHK" if bhk else ("Land" if kind == "land_sale" else "Listing"))
    return {
        "kind": kind or "rent_residential",
        "title": title,
        "place": place,
        "bhk": bhk,
        "carpet_sqft": carpet,
        "plot_area": plot_area,
        "plot_unit": plot_unit,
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
        "kind is resale_residential, resale_commercial, rent_residential, rent_commercial, or land_sale. "
        "price is rupees: monthly rent, or sale price. "
        "For land, fill plot_area and plot_unit (katha, bigha, decimal, or sqft). "
        "contacts is a list of {role, phone, name}. role is owner, guard, builder, or broker. "
        "If a maps link or coordinates are present, copy maps_url. "
        "Leave a field empty or null when the text does not say it.\n\n"
        + raw[:2000]
        + '\n\nReply JSON only: {"kind":"","title":"","place":"","landmark":"","building":"",'
        '"bhk":"","carpet_sqft":null,"super_sqft":null,"plot_area":null,"plot_unit":"","floor":"","floors_total":"","year":"",'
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
            for key, value in parsed.items():
                if value in (None, "", [], {}):
                    continue
                draft[key] = value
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
        if row.get("archived"):
            continue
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


CHAT_LINE = re.compile(r"^\[(\d{1,2}/\d{1,2}/\d{2,4}), ([^\]]+)\] ([^:]+): ?(.*)$")
ATTACH_RE = re.compile(r"<attached:\s*([^>]+)>", re.I)
LOCATION_RE = re.compile(r"Location:\s*(https?://\S+)", re.I)
SKIP_TEXT = re.compile(
    r"^(example of\b|video omitted|image omitted|audio omitted|this message was deleted|"
    r"messages and calls are end-to-end encrypted)",
    re.I,
)
OMITTED_RE = re.compile(r"^(video|image|audio) omitted$", re.I)
LISTING_HINT = re.compile(
    r"\b(bhk|sq\.?\s*ft|sqft|rent|sale|lakh|lac|crore|katha|bigha|plot|land|shop|floor|deposit|\bsd\b)\b",
    re.I,
)


def chat_messages(text):
    messages = []
    current = None
    for line in str(text or "").splitlines():
        clean = line.replace("\u200e", "").replace("\u202f", " ").replace("\u00a0", " ")
        match = CHAT_LINE.match(clean)
        if match:
            if current:
                messages.append(current)
            current = {"sender": match.group(3).strip(), "text": match.group(4)}
        elif current:
            current["text"] += "\n" + clean
    if current:
        messages.append(current)
    return messages


def listing_text(text):
    cleaned = ATTACH_RE.sub("", text or "")
    cleaned = LOCATION_RE.sub("", cleaned)
    cleaned = cleaned.replace("\u200e", "").strip()
    return cleaned


def looks_like_listing(text):
    body = listing_text(text)
    if len(body) < 8 or SKIP_TEXT.search(body):
        return False
    strong = re.search(r"(\d\s*bhk|\d+(?:\.\d+)?\s*(?:sq\.?\s*ft|sqft|katha|bigha)|lakhs?|lacs?|crores?|\d+(?:\.\d+)?\s*k)\b", body, re.I)
    phones = extract_phones(body)
    lines = [line for line in body.splitlines() if line.strip()]
    if strong and (phones or len(lines) >= 2 or re.search(r"\b(land|plot|sale|rent|owner)\b", body, re.I)):
        return True
    return bool(phones and LISTING_HINT.search(body) and len(body.splitlines()) >= 2)


def group_whatsapp(text):
    groups = []
    current = None
    last = None
    pending_media = []
    pending_maps = ""
    pending_note = []
    idle = 0

    def close_current():
        nonlocal current, last, idle
        if current:
            groups.append(current)
            last = current
            current = None
        idle = 0
    for message in chat_messages(text):
        raw = (message.get("text") or "").replace("\u200e", "")
        files = [Path(name.strip()).name for name in ATTACH_RE.findall(raw)]
        maps = ""
        found_loc = LOCATION_RE.search(raw)
        if found_loc:
            maps = found_loc.group(1)
        elif MAPS_RE.search(raw):
            maps = MAPS_RE.search(raw).group(0)
        body = listing_text(raw)
        if maps:
            body = MAPS_RE.sub("", body).strip()
        if looks_like_listing(raw):
            close_current()
            bits = pending_note + [body]
            current = {
                "text": "\n".join(bit for bit in bits if bit),
                "maps_url": maps or pending_maps,
                "media": pending_media + files,
                "omitted_media": [],
            }
            pending_media = []
            pending_maps = ""
            pending_note = []
            idle = 0
            continue
        if files or maps or (body and extract_phones(body) and not LISTING_HINT.search(body)):
            idle = 0
        if files:
            if current:
                current["media"].extend(files)
            else:
                pending_media.extend(files)
        if maps:
            if current:
                current["maps_url"] = current.get("maps_url") or maps
            else:
                pending_maps = maps
        if body and extract_phones(body) and not LISTING_HINT.search(body):
            if current:
                current["text"] += "\n" + body
            else:
                pending_note.append(body)
        elif body and not files and not maps and body not in {".", "..", "..."}:
            if re.search(r"^example of\b", body, re.I) and current:
                close_current()
                continue
            omitted = OMITTED_RE.search(body.strip())
            if omitted:
                target = current or last
                if target:
                    target.setdefault("omitted_media", []).append(omitted.group(1).lower())
                continue
            if SKIP_TEXT.search(body):
                continue
            idle += 1
            if not current:
                pending_media = []
                pending_maps = ""
                pending_note = []
            elif idle >= 3:
                close_current()
    close_current()
    return groups


def find_imported(raw):
    needle = " ".join(str(raw or "").split()).lower()
    if not needle:
        return None
    for row in load_listings():
        existing = " ".join(str(row.get("raw") or "").split()).lower()
        if existing and (existing == needle or existing in needle or needle in existing):
            return row
    return None


def already_imported(raw):
    return find_imported(raw) is not None


def attach_group_media(listing_id, group, files, archive, email=""):
    attached = 0
    before = len((find_listing(listing_id) or {}).get("media") or [])
    for filename in group.get("media") or []:
        member = files.get(Path(filename).name)
        kind = media_type_for(filename)
        if not member or not kind:
            continue
        try:
            attach_media(listing_id, Path(filename).name, kind, archive.read(member), "", email or "import")
        except ValueError:
            continue
    after = len((find_listing(listing_id) or {}).get("media") or [])
    attached = max(0, after - before)
    return attached


def media_type_for(name):
    lower = str(name or "").lower()
    if lower.endswith((".jpg", ".jpeg")):
        return "image/jpeg"
    if lower.endswith(".png"):
        return "image/png"
    if lower.endswith(".webp"):
        return "image/webp"
    if lower.endswith(".mp4"):
        return "video/mp4"
    if lower.endswith(".mov"):
        return "video/quicktime"
    if lower.endswith(".webm"):
        return "video/webm"
    return ""


def import_whatsapp_zip(blob, email=""):
    if not blob:
        raise ValueError("Send the WhatsApp zip.")
    if len(blob) > 62_000_000:
        raise ValueError("That zip is too large.")
    imported = []
    skipped = []
    with tempfile.TemporaryDirectory() as folder:
        zip_path = Path(folder) / "chat.zip"
        zip_path.write_bytes(blob)
        try:
            archive = zipfile.ZipFile(zip_path)
        except zipfile.BadZipFile as exc:
            raise ValueError("That file is not a WhatsApp zip.") from exc
        names = archive.namelist()
        chat_name = next((name for name in names if name.endswith("_chat.txt") or name.endswith("chat.txt")), "")
        if not chat_name:
            raise ValueError("The zip has no WhatsApp chat text.")
        chat = archive.read(chat_name).decode("utf-8", errors="replace")
        files = {}
        for name in names:
            base = Path(name).name
            if base and not name.endswith("/"):
                files[base] = name
        for group in group_whatsapp(chat):
            raw = group.get("text") or ""
            existing = find_imported(raw)
            if existing:
                listing = public_listing(existing)
                attached = attach_group_media(listing["id"], group, files, archive, email)
                if group.get("omitted_media"):
                    rows = load_listings()
                    for row in rows:
                        if row.get("id") == existing.get("id"):
                            row["omitted_media"] = group.get("omitted_media") or []
                    save_listings(rows)
                skipped.append({
                    "title": listing.get("title") or raw.splitlines()[0][:80],
                    "reason": "Already on the desk.",
                    "media": attached,
                })
                continue
            try:
                draft = parse_listing(raw)
            except ValueError as exc:
                skipped.append({"title": raw.splitlines()[0][:80], "reason": str(exc)})
                continue
            if group.get("maps_url") and not draft.get("maps_url"):
                draft["maps_url"] = group["maps_url"]
                pin = resolve_pin(draft["maps_url"])
                if pin:
                    draft["lat"], draft["lng"] = pin["lat"], pin["lng"]
            draft["raw"] = raw
            draft["omitted_media"] = group.get("omitted_media") or []
            try:
                listing = store_listing(draft, email, require_contact=False)
            except ValueError as exc:
                skipped.append({"title": draft.get("title") or raw.splitlines()[0][:80], "reason": str(exc)})
                continue
            attached = attach_group_media(listing["id"], group, files, archive, email)
            listing = public_listing(find_listing(listing["id"]))
            imported.append({
                "id": listing["id"],
                "title": listing.get("title") or "",
                "kind": listing.get("kind") or "",
                "media": attached,
                "missing_contact": not listing.get("contacts"),
            })
    return {"imported": imported, "skipped": skipped, "count": len(imported)}


def fetch_html(url):
    req = Request(url, headers={"User-Agent": "Parramato/1.0"})
    with urlopen(req, timeout=20) as res:
        return res.read().decode("utf-8", errors="replace")


def rera_builder_from_html(page):
    text = html.unescape(re.sub(r"<[^>]+>", " ", page or ""))
    text = re.sub(r"\s+", " ", text)
    if re.search(r"\b(broker|channel partner|real estate agent)\b", text, re.I) and not re.search(r"Shared by Promoter", text, re.I):
        return None
    site = re.search(
        r"site office of the project:.*?Phone\s*\(Mobile\)\s*([6-9]\d{9})",
        text,
        re.I,
    )
    promoter = re.search(
        r"Phone\s*\(Mobile\)\s*([6-9]\d{9})\s*\(Number Shared by Promoter in Public\)",
        text,
        re.I,
    )
    phone = clean_phone((site or promoter).group(1) if (site or promoter) else "")
    if not phone:
        return None
    name = ""
    person = re.search(r"Contact person at the site office:\s*Name\s*([^:]{3,60}?)\s*Designation", text, re.I)
    if person:
        name = clean_text(person.group(1), 80)
    return {"role": "builder", "phone": phone, "name": name, "source": "Assam RERA filing"}


def find_rera_home(reg):
    for row in desk.load_inventory():
        if row.get("reg") == reg:
            return row
    return None


def fetch_builder_contact(pid):
    pid = property_id(pid)
    if not pid.startswith("rera:"):
        raise ValueError("A number can be fetched only for a new flat.")
    reg = rera_key(pid)
    home = find_rera_home(reg)
    if not home:
        raise ValueError("That home is not in the inventory.")
    found = None
    form_url = home.get("form_url") or ""
    if form_url:
        try:
            found = rera_builder_from_html(fetch_html(form_url))
        except OSError:
            found = None
    if not found:
        key = desk.load_key()
        if key:
            query = (
                f"Official builder or promoter mobile number for {home.get('name')} by "
                f"{home.get('promoter')} in Guwahati Assam. Give the builder or promoter number only. "
                "Do not give a broker, agent, or channel partner number."
            )
            try:
                payload = desk.gemini(key, {
                    "contents": [{"role": "user", "parts": [{"text": query}]}],
                    "tools": [{"google_search": {}}],
                    "generationConfig": {"temperature": 0},
                })
                parts = ((payload.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
                text = "\n".join(part.get("text") or "" for part in parts)
                if re.search(r"\b(broker|agent|channel partner)\b", text, re.I) and not re.search(r"\b(builder|promoter)\b", text, re.I):
                    text = ""
                phones = extract_phones(text)
                if phones:
                    found = {"role": "builder", "phone": phones[0], "name": home.get("promoter") or "", "source": "Web lookup"}
            except RuntimeError:
                found = None
    if not found:
        raise ValueError("The builder number could not be fetched.")
    found["id"] = pid
    found["project"] = home.get("name") or ""
    found["promoter"] = home.get("promoter") or ""
    return found
