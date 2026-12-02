"""Place each filing's street address with the Google Geocoding API.

Results are cached for 25 days and shown on the Google map. A rooftop or
street hit becomes a pin. A city-level hit is kept in the cache and the map
stays on the locality circle. The key must be allowed from this machine
(an IP restriction). A browser key limited to parramato.com will not work here.
"""

import json
import socket
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parent
CACHE = ROOT / "cache" / "address_geo.json"
OUT = ROOT / "site" / "geocodes.json"
BOX = (25.95, 26.40, 91.35, 92.10)
MAX_AGE = 25 * 24 * 60 * 60
PIN_TYPES = {"ROOFTOP", "RANGE_INTERPOLATED"}
STREET = {"street_address", "premise", "subpremise", "route", "intersection"}


def inside(lat, lng):
    return BOX[0] <= lat <= BOX[1] and BOX[2] <= lng <= BOX[3]


def query_for(location):
    text = " ".join((location or "").split())
    if not text:
        return ""
    return f"{text}, Guwahati, Assam, India"


def kind_of(result):
    loc_type = (result.get("geometry") or {}).get("location_type") or ""
    types = set(result.get("types") or [])
    if loc_type in PIN_TYPES:
        return "pin"
    if loc_type == "GEOMETRIC_CENTER" and types & STREET:
        return "pin"
    return "vague"


def lookup(query, key):
    params = urllib.parse.urlencode({
        "address": query,
        "components": "country:IN",
        "bounds": "25.95,91.35|26.40,92.10",
        "region": "in",
        "key": key,
    })
    url = "https://maps.googleapis.com/maps/api/geocode/json?" + params
    # The key is limited to IPv4 addresses. A dual-stack machine would
    # otherwise present an IPv6 address Google has not been given.
    previous = socket.getaddrinfo

    def ipv4_only(host, port, family=0, socktype=0, proto=0, flags=0):
        return previous(host, port, socket.AF_INET, socktype, proto, flags)

    socket.getaddrinfo = ipv4_only
    try:
        with urllib.request.urlopen(url, timeout=20) as res:
            body = json.loads(res.read().decode())
    finally:
        socket.getaddrinfo = previous
    status = body.get("status") or ""
    if status == "ZERO_RESULTS":
        return {"kind": "miss", "location_type": ""}
    if status != "OK":
        raise RuntimeError(status)
    chosen = None
    for result in body.get("results") or []:
        loc = (result.get("geometry") or {}).get("location") or {}
        lat, lng = loc.get("lat"), loc.get("lng")
        if lat is None or lng is None or not inside(float(lat), float(lng)):
            continue
        chosen = result
        if kind_of(result) == "pin":
            break
    if not chosen:
        return {"kind": "miss", "location_type": ""}
    loc = chosen["geometry"]["location"]
    return {
        "kind": kind_of(chosen),
        "lat": round(float(loc["lat"]), 6),
        "lng": round(float(loc["lng"]), 6),
        "location_type": chosen["geometry"].get("location_type") or "",
    }


def refresh(rows):
    from buyer_facts import load_env

    key = load_env().get("GOOGLE_MAPS_GEOCODE_KEY", "")
    if not key:
        print("address geocode skipped, no server key", flush=True)
        return 0
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    now = time.time()
    placed = 0
    for row in rows:
        reg = row.get("reg") or ""
        query = query_for(row.get("location") or "")
        if not reg or not query:
            continue
        hit = cache.get(reg) or {}
        if hit.get("query") == query and now - float(hit.get("at") or 0) < MAX_AGE:
            continue
        try:
            found = lookup(query, key)
        except RuntimeError as exc:
            print(f"address geocode stopped ({exc})", flush=True)
            break
        except Exception:
            print("address geocode stopped", flush=True)
            break
        found["query"] = query
        found["at"] = now
        cache[reg] = found
        CACHE.write_text(json.dumps(cache))
        placed += 1
        time.sleep(0.12)
    pins = {
        reg: {"lat": hit["lat"], "lng": hit["lng"]}
        for reg, hit in cache.items()
        if hit.get("kind") == "pin" and "lat" in hit and "lng" in hit
    }
    OUT.write_text(json.dumps(pins, separators=(",", ":")))
    print(f"address pins {len(pins)}", flush=True)
    return placed


if __name__ == "__main__":
    from buyer_facts import load_inventory

    refresh(load_inventory())
