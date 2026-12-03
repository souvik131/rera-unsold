"""Broker assistant for homes handing over in the next three months.

The model may only recommend projects this module returns. Notes sit beside
the filing and never change it.
"""

import calendar
import json
import math
import os
import re
import socket
import threading
import urllib.error
import urllib.parse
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
Read what the customer wants and answer that. Bedroom, budget, place, handover, size, and anything else they said come first.
Recommend only projects returned by search_inventory. Those projects hand over within the next 3 months.
Never invent a project, a price, a floor, or a facing.
Pass need as their requirement in a short phrase. Pass bhk, budget_max, and area when they stated them.
Whenever they name a place, pass that place as area. The search puts it on Google Maps and returns the homes closest to that pin. Keep that order, and say how far each home is.
Location, popularity, and risk are extra judgement, not the answer. Mention one only when the customer asked about the neighbourhood, how popular a home is, or how safe the project is. Higher location and higher popularity are better. Lower risk is better.
Do not prefer a home because the land is free or there is no case, and do not mention land or cases.
The search result is a few homes for a site visit. Recommend all of them. For each one, say how it fits what the customer asked, including when it is nearby rather than in the place they named.
When a budget is given, put projects with an asking price inside that budget in group "priced". Put projects that fit but have no price in group "unpriced". Leave out projects whose known price is entirely above the budget. Do not treat a missing price as cheap.
Use calculate when the broker asks for an EMI or a price per square foot, and put the result in the reply.
When the broker states a fact to remember, add a proposal. Do not say it has been saved.
Write for a broker, in plain words. Do not mention tools, groups, filings, or registration numbers.
Reply with JSON only:
{"reply":"short answer to what the customer asked","picks":[{"reg":"","reason":"how this home fits what they asked","group":"priced"}],"proposals":[{"tag":"project","reg":"","builder":"","kind":"price","text":"","url":"","amount":null,"bhk":"","floor":"","facing":""}]}
kind is one of price, brochure, geo, site, floor, vastu, video, photo.
tag is project, flat, or builder. A floor, facing, vastu, or a price for one home uses tag flat.
If homes were already suggested, a follow-up is about those homes. Answer the question they just asked and return the same registrations. Do not search again unless the requirement changed.
"""


def read_env():
    found = {}
    candidates = [
        Path(os.environ.get("PARRAMATO_DESK_ENV", "/etc/parramato/desk.env")),
        ROOT / ".env",
    ]
    for path in candidates:
        if not path.exists():
            continue
        try:
            lines = path.read_text().splitlines()
        except OSError:
            continue
        for line in lines:
            if not line.strip() or line.strip().startswith("#") or "=" not in line:
                continue
            name, value = line.split("=", 1)
            found.setdefault(name.strip(), value.strip().strip('"').strip("'"))
    return found


def load_key():
    return read_env().get("GOOGLE_API_KEY", "")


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
    pin = pin_for(row)
    return {
        "reg": row.get("reg"),
        "name": row.get("name"),
        "builder": row.get("promoter"),
        "area": row.get("area") or "",
        "place": row.get("location") or "",
        "handover": row.get("handover"),
        "unsold": row.get("unsold"),
        "built": row.get("completion"),
        "popularity": row.get("popularity"),
        "location": location_score(pin),
        "risk": project_risk(row),
        "money": money.get("level") or "",
        "units": units[:8],
        "prices": prices_of(row.get("reg"), asking) + note_prices(notes, row.get("reg")),
        "notes": related[:8],
        "lat": None if not pin else pin[0],
        "lng": None if not pin else pin[1],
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


VISIT = 4
PLACES = ROOT / "site" / "places.json"
GEOCODES = ROOT / "site" / "geocodes.json"
PLACE_CAPS = {"hospital": 6, "school": 4, "supermarket": 3, "gym": 4, "station": 12, "airport": 40, "center": 15}
_places = None
_geocodes = None


def load_places():
    global _places
    if _places is None:
        _places = json.loads(PLACES.read_text()) if PLACES.exists() else {}
    return _places


def load_geocodes():
    global _geocodes
    if _geocodes is None:
        _geocodes = json.loads(GEOCODES.read_text()) if GEOCODES.exists() else {}
    return _geocodes


def in_guwahati(lat, lng):
    return lat is not None and lng is not None and 25.95 <= lat <= 26.4 and 91.35 <= lng <= 92.1


def pin_for(row):
    hit = load_geocodes().get(row.get("reg")) or {}
    lat, lng = hit.get("lat"), hit.get("lng")
    if in_guwahati(lat, lng):
        return lat, lng
    lat, lng = row.get("lat"), row.get("lng")
    if in_guwahati(lat, lng):
        return lat, lng
    return None


def js_round(value):
    return int(math.floor(value + 0.5))


def location_score(pin):
    places = load_places()
    if not pin or not places.get("center"):
        return None
    scores = []
    for key in ("hospital", "school", "supermarket", "gym", "station", "airport"):
        best = None
        for place in places.get("places", {}).get(key) or []:
            km = haversine(pin[0], pin[1], place.get("lat"), place.get("lng"))
            if km is None:
                continue
            if best is None or km < best:
                best = km
        cap = PLACE_CAPS[key]
        scores.append(js_round(100 * (1 - min(best, cap) / cap)) if best is not None else 0)
    centre = places["center"]
    km = haversine(pin[0], pin[1], centre.get("lat"), centre.get("lng"))
    cap = PLACE_CAPS["center"]
    scores.append(0 if km is None else js_round(100 * (1 - min(km, cap) / cap)))
    return js_round(sum(scores) / len(scores))


def project_risk(row):
    land = row.get("land")
    cases = row.get("cases")
    if land not in ("free", "charged") or cases not in ("none", "pending"):
        return None
    score = 0
    if land == "charged":
        score += 70
    if cases == "pending":
        score += 70
    money = row.get("money") or None
    missing_money = not money
    if money and money.get("level") == "red":
        score += 35
    elif money and money.get("level") == "yellow":
        score += 15
    elif money and (money.get("collected") or 0) < 1 and (money.get("spent") or 0) < 1:
        score += 8
    built = row.get("completion")
    when = handover_date(row)
    months = None if when is None else (when - date(2026, 12, 1)).days / 30.4375
    if months is not None and months < 0 and built is not None and built < 40:
        score += 35
    elif months is not None and months < 0 and built is not None and built < 75:
        score += 15
    elif months is not None and months <= 12 and built is not None and built < 40:
        score += 15
    elif months is not None and months < 0 and built is None:
        score += 15
    elif built is None:
        score += 8
    if missing_money and built is None:
        score += 20
    elif missing_money:
        score += 8
    fire = next((item for item in (row.get("nocs") or []) if item.get("name") == "Fire"), None)
    if fire and fire.get("status") == "No":
        score += 10
    if (row.get("builder_n") or 0) >= 3 and not (row.get("builder_oc") or 0) > 0:
        score += 5
    return min(100, score)


def parse_focus(focus, area=None):
    text = str(focus or "").lower()
    found = []
    for key, words in (
        ("location", ("location", "neighbourhood", "neighborhood")),
        ("popularity", ("popular", "demand", "selling")),
        ("risk", ("risk", "safe", "safer")),
    ):
        spots = [text.find(word) for word in words if word in text]
        if spots:
            found.append((min(spots), key))
    return [key for _, key in sorted(found)]


def focus_weights(named):
    weights = {"location": 1, "popularity": 1, "risk": 1}
    if not named:
        return weights
    weights[named[0]] = 3
    for key in named[1:]:
        weights[key] = 2
    return weights


PLACE_PINS = NOTES.parent / "place_pins.json"
_place_pins = None
_place_misses = set()
_maps_lock = threading.Lock()
_SKIP_PLACE = {"near", "around", "beside", "behind", "opposite", "from", "the", "and", "guwahati", "assam", "india", "kamrup"}


def load_place_pins():
    global _place_pins
    if _place_pins is not None:
        return _place_pins
    _place_pins = {}
    if PLACE_PINS.exists():
        try:
            saved = json.loads(PLACE_PINS.read_text())
        except (OSError, json.JSONDecodeError):
            saved = {}
        if isinstance(saved, dict):
            _place_pins = saved
    return _place_pins


def save_place_pins():
    try:
        PLACE_PINS.parent.mkdir(parents=True, exist_ok=True)
        tmp = PLACE_PINS.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(load_place_pins(), ensure_ascii=False))
        os.replace(tmp, PLACE_PINS)
    except OSError:
        return


def place_words(area):
    return [word for word in re.findall(r"[a-z0-9]+", str(area or "").lower()) if len(word) >= 3 and word not in _SKIP_PLACE]


def place_matches(area, result):
    words = place_words(area)
    if not words:
        return False
    blob = (result.get("formatted_address") or "").lower()
    for component in result.get("address_components") or []:
        blob += " " + str(component.get("long_name") or "").lower()
        blob += " " + str(component.get("short_name") or "").lower()
    return all(word[:4] in blob for word in words)


def city_only(result):
    formatted = " ".join((result.get("formatted_address") or "").lower().replace(",", " ").split())
    return formatted in {"guwahati assam india", "guwahati assam", "guwahati"}


def google_place(area):
    key = read_env().get("GOOGLE_MAPS_GEOCODE_KEY", "")
    if not key:
        return None
    params = urllib.parse.urlencode({
        "address": f"{area}, Guwahati, Assam, India",
        "components": "country:IN",
        "bounds": "25.95,91.35|26.40,92.10",
        "region": "in",
        "key": key,
    })
    previous = socket.getaddrinfo

    def ipv4_only(host, port, family=0, socktype=0, proto=0, flags=0):
        return previous(host, port, socket.AF_INET, socktype, proto, flags)

    with _maps_lock:
        socket.getaddrinfo = ipv4_only
        try:
            with urllib.request.urlopen("https://maps.googleapis.com/maps/api/geocode/json?" + params, timeout=12) as res:
                body = json.loads(res.read().decode())
        except (OSError, ValueError, json.JSONDecodeError):
            return None
        finally:
            socket.getaddrinfo = previous
    if body.get("status") != "OK":
        return None
    fallback = None
    for result in body.get("results") or []:
        loc = (result.get("geometry") or {}).get("location") or {}
        lat, lng = loc.get("lat"), loc.get("lng")
        try:
            lat, lng = float(lat), float(lng)
        except (TypeError, ValueError):
            continue
        if not in_guwahati(lat, lng):
            continue
        label = ""
        for component in result.get("address_components") or []:
            if set(component.get("types") or []) & {"neighborhood", "sublocality", "sublocality_level_1", "locality", "point_of_interest", "establishment", "route"}:
                label = component.get("long_name") or ""
                if label and label.lower() != "guwahati":
                    break
                label = ""
        pin = {"lat": round(lat, 6), "lng": round(lng, 6), "label": label or area}
        if place_matches(area, result):
            return pin
        if fallback is None and not city_only(result):
            fallback = pin
    return fallback


def maps_place(area):
    name = " ".join(str(area or "").split())
    if len(place_words(name)) == 0:
        return None
    key = name.lower()
    if key in _place_misses:
        return None
    saved = load_place_pins()
    hit = saved.get(key)
    if isinstance(hit, dict) and in_guwahati(hit.get("lat"), hit.get("lng")):
        return hit
    found = google_place(name)
    if not found:
        _place_misses.add(key)
        return None
    saved[key] = found
    save_place_pins()
    return found


def place_title(area):
    text = " ".join(str(area or "").split())
    if not text:
        return ""
    if text.isupper():
        return text
    return text.title() if text.islower() else text


def km_words(dist):
    if dist is None:
        return "an unknown distance"
    if dist < 10:
        text = f"{dist:.1f}".rstrip("0").rstrip(".")
        return f"{text} km"
    return f"{dist:.0f} km"


def fit_score(row, weights, lat, lng):
    location = row.get("location") if row.get("location") is not None else 50
    popularity = row.get("popularity") if row.get("popularity") is not None else 50
    risk = 100 - row["risk"] if row.get("risk") is not None else 50
    score = weights["location"] * location + weights["popularity"] * popularity + weights["risk"] * risk
    if lat is not None:
        dist = haversine(lat, lng, row.get("lat"), row.get("lng"))
        per_km = 8 if "location" in weights and weights["location"] >= 3 else 6
        score -= (dist if dist is not None else 25) * per_km
    return score


def haversine(lat1, lon1, lat2, lon2):
    if None in (lat1, lon1, lat2, lon2):
        return None
    lat1, lon1, lat2, lon2 = (math.radians(float(value)) for value in (lat1, lon1, lat2, lon2))
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    half = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(half))


def fits_home(row, bhk, budget):
    if bhk:
        beds = [unit["bhk"] for unit in row["units"]]
        if bhk == "5":
            if not any(bed.isdigit() and int(bed) >= 5 for bed in beds):
                return False
        elif bhk not in beds:
            return False
    return overlaps_budget(row["prices"], budget)


def in_area(row, area):
    return bool(area) and area in f"{row['area']} {row['place']}".lower()


def score_line(row, key):
    value = row.get(key)
    if value is None:
        return None
    return f"{key} {value} out of 100"


def visit_why(row, named):
    bits = [row.get("where") or (f"In {row['area']}" if row.get("area") else "In Guwahati")]
    beds = sorted({unit["bhk"] for unit in row.get("units") or [] if unit.get("bhk")}, key=lambda bed: int(bed) if str(bed).isdigit() else 99)
    if beds:
        bits.append(", ".join(f"{bed} BHK" for bed in beds))
    if row.get("handover"):
        bits.append(f"handover {row['handover']}")
    if row.get("built") is not None:
        bits.append(f"about {row['built']}% built")
    prices = [price for price in row.get("prices") or [] if price.get("min") is not None]
    if prices:
        low = min(price["min"] for price in prices)
        bits.append(f"asking price from {money_words(low)}")
    else:
        bits.append("the asking price is not published")
    for key in named:
        line = score_line(row, key)
        if line:
            bits.append(line)
    return ". ".join(bits) + "."


def search_inventory(args):
    bhk = str(args.get("bhk") or "").strip()
    asked = " ".join(str(args.get("area") or "").split())
    area = asked.lower()
    budget = args.get("budget_max")
    try:
        budget = float(budget) if budget not in (None, "") else None
    except (TypeError, ValueError):
        budget = None
    pool = []
    for row in window_rows():
        if not fits_home(row, bhk, budget):
            continue
        item = dict(row)
        if item["prices"] and budget is not None and any(price["min"] <= budget for price in item["prices"]):
            item["group"] = "priced"
        elif item["prices"] and budget is None:
            item["group"] = "priced"
        else:
            item["group"] = "unpriced"
        pool.append(item)
    named = parse_focus(args.get("focus"), area)
    weights = focus_weights(named)
    placed = maps_place(area) if area else None
    if placed:
        lat, lng = placed["lat"], placed["lng"]

        def distance(row):
            dist = haversine(lat, lng, row.get("lat"), row.get("lng"))
            return dist if dist is not None else 10000

        chosen = sorted(pool, key=distance)[:VISIT]
    else:
        anchors = [row for row in pool if in_area(row, area)]
        coords = [(row["lat"], row["lng"]) for row in anchors if row.get("lat") is not None and row.get("lng") is not None]
        lat = sum(point[0] for point in coords) / len(coords) if coords else None
        lng = sum(point[1] for point in coords) / len(coords) if coords else None
        ranked = pool
        if lat is not None:
            def near_enough(row):
                if in_area(row, area):
                    return True
                dist = haversine(lat, lng, row.get("lat"), row.get("lng"))
                return dist is not None and dist <= 6
            nearby_pool = [row for row in pool if near_enough(row)]
            if len(nearby_pool) >= 2:
                ranked = nearby_pool
        chosen = sorted(ranked, key=lambda row: fit_score(row, weights, lat, lng), reverse=True)[:VISIT]
    place = place_title(asked)
    for row in chosen:
        dist = haversine(lat, lng, row.get("lat"), row.get("lng")) if lat is not None else None
        row["km"] = None if dist is None else round(dist, 1)
        if placed and dist is not None:
            away = km_words(dist)
            if row.get("area") and in_area(row, area):
                row["where"] = f"In {row['area']}, {away} from {place}"
            elif row.get("area"):
                row["where"] = f"{away} from {place}, in {row['area']}"
            else:
                row["where"] = f"{away} from {place}"
            row["near"] = dist > 2
        elif area and in_area(row, area):
            row["where"] = f"In {row['area'] or place}"
            row["near"] = False
        elif area and lat is not None:
            km = f"about {dist:.0f} km from {place}" if dist is not None else f"near {place}"
            row["where"] = f"Nearby, {km}, in {row['area'] or 'Guwahati'}"
            row["near"] = True
        else:
            row["where"] = f"In {row['area']}" if row.get("area") else "In Guwahati"
            row["near"] = False
        row["why"] = visit_why(row, named)
        row["focus"] = named
        row.pop("lat", None)
        row.pop("lng", None)
    return {"count": len(pool), "placed": bool(placed), "projects": chosen}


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
            "description": "Homes handing over in the next 3 months that fit what the customer asked, for a site visit. When area is set, that place is put on Google Maps and the homes returned are the closest to it, closest first. Recommend every home returned, in that order, and say the distance.",
            "parameters": {
                "type": "object",
                "properties": {
                    "bhk": {"type": "string", "description": "1, 2, 3, 4, or 5 for five or more. Empty for any."},
                    "budget_max": {"type": "number", "description": "Maximum asking price in rupees."},
                    "need": {"type": "string", "description": "The customer's requirement in their own terms, such as 2 BHK under 70 lakh near Beltola."},
                    "area": {"type": "string", "description": "The place the customer named, such as Beltola, Six Mile, or GMCH. Required whenever they named a place. It is placed on Google Maps."},
                    "focus": {"type": "string", "description": "Only if the customer specifically asked about the neighbourhood, popularity, or risk. Use location, popularity, or risk. Leave empty otherwise. A named place is the area, not a request for the location score."},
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
    projects = result.get("projects") or []
    count = len(projects)
    homes = "home" if count == 1 else "homes"
    area = str(args.get("area") or "").strip()
    need = str(args.get("need") or "").strip().rstrip(".")
    if not need:
        parts = []
        bhk = str(args.get("bhk") or "").strip()
        if bhk:
            parts.append(f"a {bhk} BHK")
        if args.get("budget_max") not in (None, ""):
            parts.append(f"under {money_words(args.get('budget_max'))}")
        if area:
            parts.append(f"around {area.title()}")
        need = " ".join(parts)
    if result.get("placed") and area:
        distances = [project.get("km") for project in projects if isinstance(project.get("km"), (int, float))]
        listed = ", ".join(km_words(dist) for dist in distances[:VISIT])
        mapped = f" Placed {place_title(area)} on Google Maps."
        if listed:
            mapped += f" Closest are {listed} away."
        if need:
            return f"{count} {homes} to visit for {need}.{mapped}"
        return f"{count} {homes} to visit.{mapped}"
    nearby = sum(1 for project in projects if project.get("near"))
    place = ""
    if area and nearby:
        here = count - nearby
        if here:
            place = f" {here} in {area.title()}, and {nearby} nearby."
        else:
            place = f" None are in {area.title()} itself, so these are nearby."
    if need:
        return f"{count} {homes} to visit for {need}.{place}"
    return f"{count} {homes} to visit.{place}"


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


def prior_homes(homes):
    lines = []
    kept = []
    for home in (homes or [])[:VISIT]:
        if not isinstance(home, dict):
            continue
        reg = str(home.get("reg") or "")[:80]
        if not reg:
            continue
        item = {
            "reg": reg,
            "name": str(home.get("name") or "Home")[:80],
            "area": str(home.get("area") or "")[:40],
            "reason": str(home.get("reason") or "")[:180],
        }
        kept.append(item)
        lines.append(f"{item['name']} in {item['area']}. Registration {item['reg']}. {item['reason']}")
    note = ""
    if lines:
        note = (
            "\nHomes already suggested in this conversation:\n"
            + "\n".join(lines)
            + "\nA question about the property, or how it is, refers to these homes. Return these same registrations. Search again only if the bedroom, budget, or place changed.\n"
        )
    return kept, note


def wants_new_shortlist(text):
    return bool(re.search(r"\b(bhk|lakh|crore|budget|under|near|around|another|others|different)\b", text or "", re.I))


def answer_events(messages, homes=None):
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
    remembered, remembered_note = prior_homes(homes)
    follow_up = bool(remembered) and not wants_new_shortlist(contents[-1]["parts"][0]["text"])
    allowed = {row["reg"] for row in window_rows()}
    names = {row.get("reg"): spoken_name(row.get("name")) for row in load_inventory()}
    if follow_up:
        yield {"type": "status", "text": "Looking back at the homes already suggested."}
    else:
        yield {"type": "status", "text": "Looking through homes handing over in the next 3 months."}
    picks = []
    reply = ""
    proposals = []
    visit = []
    for round_index in range(4):
        payload = gemini(key, {
            "systemInstruction": {"parts": [{"text": SYSTEM + remembered_note}]},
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
            if name == "search_inventory":
                visit = result.get("projects") or []
            spoken = tool_status(name, args, result)
            if spoken and not (follow_up and name == "search_inventory"):
                yield {"type": "status", "text": spoken}
            responses.append({"functionResponse": {"name": name, "response": result}})
        contents.append({"role": "user", "parts": responses})
        if round_index < 3 and not follow_up:
            yield {"type": "status", "text": "Lining up a few homes for a site visit."}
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
    clean_picks = clean_picks[:VISIT]
    have = {pick["reg"] for pick in clean_picks}
    added = 0
    for row in visit:
        if len(clean_picks) >= min(VISIT, len(visit)):
            break
        if row.get("reg") in have:
            continue
        clean_picks.append({
            "reg": row["reg"],
            "reason": str(row.get("why") or "")[:280],
            "group": row.get("group") if row.get("group") in {"priced", "unpriced"} else "unpriced",
        })
        have.add(row["reg"])
        added += 1
    if follow_up and remembered:
        by_reg = {pick["reg"]: pick for pick in clean_picks}
        clean_picks = []
        for home in remembered:
            if home["reg"] not in allowed:
                continue
            kept = by_reg.get(home["reg"])
            clean_picks.append(kept or {
                "reg": home["reg"],
                "reason": home["reason"] or "Already suggested for this customer.",
                "group": "unpriced",
            })
        added = 0
    if added and reply and not follow_up:
        reply = reply.rstrip() + " A few nearby homes are included, so there is a choice for the site visit."
    elif not reply:
        reply = "Here are a few homes to visit. They hand over in the next 3 months."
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
    for pick in [] if follow_up else clean_picks:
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
