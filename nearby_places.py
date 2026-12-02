"""Nearest everyday places for the Guwahati map.

Places come from OpenStreetMap, not from the RERA form. The city centre is
the OpenStreetMap point for Guwahati itself. Straight-line distances are
measured in the browser from each project's pin.
"""

import json
import math
import re
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parent
OUT = ROOT / "site" / "places.json"
BOX = (25.95, 91.35, 26.40, 92.10)
QUERY = """
[out:json][timeout:90];
(
  node["place"="city"]["name"="Guwahati"](25.95,91.35,26.40,92.10);
  nwr["amenity"="hospital"](25.95,91.35,26.40,92.10);
  nwr["amenity"="school"](25.95,91.35,26.40,92.10);
  nwr["shop"="supermarket"](25.95,91.35,26.40,92.10);
  nwr["leisure"="fitness_centre"](25.95,91.35,26.40,92.10);
  nwr["railway"="station"](25.95,91.35,26.40,92.10);
  nwr["aeroway"="aerodrome"](25.95,91.35,26.40,92.10);
);
out tags center;
"""


def point(element):
    lat = element.get("lat")
    lng = element.get("lon")
    if lat is None:
        center = element.get("center") or {}
        lat, lng = center.get("lat"), center.get("lon")
    if lat is None or lng is None:
        return None
    if not (BOX[0] <= lat <= BOX[2] and BOX[1] <= lng <= BOX[3]):
        return None
    return float(lat), float(lng)


def km(a, b):
    radius = 6371.0
    lat1, lng1 = math.radians(a[0]), math.radians(a[1])
    lat2, lng2 = math.radians(b[0]), math.radians(b[1])
    dlat, dlng = lat2 - lat1, lng2 - lng1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlng / 2) ** 2
    return 2 * radius * math.asin(min(1, math.sqrt(h)))


def category(tags):
    if tags.get("place") == "city" and tags.get("name") == "Guwahati":
        return "center"
    if tags.get("amenity") == "hospital":
        return "hospital"
    if tags.get("amenity") == "school":
        return "school"
    if tags.get("shop") == "supermarket":
        return "supermarket"
    if tags.get("leisure") == "fitness_centre":
        return "gym"
    if tags.get("railway") == "station":
        if tags.get("station") in {"proposed", "disused", "abandoned"}:
            return None
        if tags.get("disused") == "yes" or tags.get("abandoned") == "yes":
            return None
        return "station"
    if tags.get("aeroway") == "aerodrome":
        name = (tags.get("name") or "").lower()
        if tags.get("iata") == "GAU" or "airport" in name or "gopinath" in name:
            return "airport"
        return None
    return None


def useful(kind, name):
    if kind == "gym" and re.search(r"\byoga\b|\bmeditation\b", name, re.I) and not re.search(r"gym|fitness", name, re.I):
        return False
    if kind == "hospital" and re.search(r"postmortem|mortuary|dental college", name, re.I):
        return False
    return True


def dedupe(items):
    kept = []
    for item in items:
        here = (item["lat"], item["lng"])
        twin = next((other for other in kept if km(here, (other["lat"], other["lng"])) < 0.05), None)
        if not twin:
            kept.append(item)
            continue
        if item["name"] and not twin["name"]:
            twin["name"] = item["name"]
    return kept


def main():
    body = None
    errors = []
    for url in (
        "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
        "https://overpass-api.de/api/interpreter",
    ):
        request = urllib.request.Request(
            url,
            data=QUERY.encode(),
            headers={"User-Agent": "guwahati-rera-map/1.0 (personal research of public Assam RERA filings)"},
        )
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                body = json.loads(response.read().decode())
            break
        except Exception as exc:
            errors.append(type(exc).__name__)
    if body is None:
        raise SystemExit("place download failed: " + ",".join(errors))
    grouped = {key: [] for key in ("hospital", "school", "supermarket", "gym", "station", "airport")}
    center = None
    for element in body.get("elements") or []:
        tags = element.get("tags") or {}
        kind = category(tags)
        located = point(element)
        if not kind or not located:
            continue
        if kind == "center":
            center = {"name": "Guwahati", "lat": round(located[0], 6), "lng": round(located[1], 6)}
            continue
        name = " ".join((tags.get("name") or "").split())
        if not useful(kind, name):
            continue
        grouped[kind].append({
            "name": name,
            "lat": round(located[0], 6),
            "lng": round(located[1], 6),
        })
    if not center:
        raise SystemExit("OpenStreetMap has no city point for Guwahati")
    for key in grouped:
        grouped[key] = dedupe(grouped[key])
    payload = {
        "center": center,
        "places": grouped,
        "attribution": "OpenStreetMap contributors",
    }
    OUT.write_text(json.dumps(payload, separators=(",", ":")))
    counts = {key: len(value) for key, value in grouped.items()}
    print("center", center["lat"], center["lng"])
    print("counts", counts)
    print("stations", ", ".join(sorted(item["name"] or "?" for item in grouped["station"])))
    print("airports", ", ".join(item["name"] or "?" for item in grouped["airport"]))


if __name__ == "__main__":
    main()
