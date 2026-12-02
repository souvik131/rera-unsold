"""Group Guwahati RERA projects by the locality named in the filing, and place
each locality on a map. Coordinates come from the locality name (OpenStreetMap),
not from a surveyed pin. Assam RERA does not print a latitude on the project
page; the uploaded locational maps are scanned drawings.

The register wraps every cell at 29 characters with a <br>, often in the middle
of a word, so addresses are unwrapped before the locality is read.
"""

import json
import re
import time
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).parent
HTML = ROOT / "cache" / "registered_projects.html"
INV = ROOT / "site" / "inventory.js"
JSON_OUT = ROOT / "guwahati_unsold.json"
CACHE = ROOT / "cache" / "geo.json"
UA = "guwahati-rera-map/1.0 (personal research of public Assam RERA filings)"
BOX = (25.95, 26.40, 91.35, 92.10)  # lat min, lat max, lon min, lon max

# Longer aliases are preferred when they end at the same place in the address.
AREAS = [
    ("Six Mile", ["SIX MILES", "SIX MILE", "SIXMILE", "6TH MILE"]),
    ("North Guwahati", ["NORTH GUWAHATI"]),
    ("Christian Basti", ["CHRISTIAN BASTI", "CHRISTIANBASTI"]),
    ("Khanapara", ["KHANAPARA"]),
    ("Koinadhara", ["KOINADHARA", "KOINADHORA", "KOINA DHARA"]),
    ("Beltola", ["BELTOLA"]),
    ("Kahilipara", ["KAHILIPARA", "KAHILI PARA"]),
    ("Jalukbari", ["JALUKBARI", "JALUK BARI"]),
    ("Ulubari", ["ULUBARI", "ULLUBARI", "ULU BARI"]),
    ("Lokhra", ["LOKHRA", "LOKRA"]),
    ("Dharapur", ["DHARAPUR"]),
    ("Noonmati", ["NOONMATI", "NOON MATI", "NUNMATI"]),
    ("Azara", ["AZARA"]),
    ("Panjabari", ["PANJABARI", "PANJA BARI"]),
    ("Satgaon", ["SATGAON", "SATGAON", "SATGOAN", "SAT GAON"]),
    ("Hengrabari", ["HENGRABARI", "HENGRA BARI"]),
    ("Dispur", ["DISPUR"]),
    ("Gorchuk", ["GORCHUK"]),
    ("Garchuk", ["GARCHUK"]),
    ("Nalapara", ["NALAPARA"]),
    ("Borsajai", ["BORSAAJAI", "BORSAJAI", "BARSAJAI"]),
    ("Bamunimaidam", ["BAMUNIMAIDAM", "BAMUNIMAIDAN"]),
    ("Rukminigaon", ["RUKMINIGAON", "RUKMINI GAON", "RUKMINI NAGAR"]),
    ("Hatigaon", ["HATIGAON", "HATI GAON"]),
    ("Maligaon", ["MALIGAON"]),
    ("Gotanagar", ["GOTANAGAR", "GOTA NAGAR"]),
    ("Betkuchi", ["BETKUCHI", "BEDKUCHI"]),
    ("Ganeshguri", ["GANESHGURI", "GANESH GURI"]),
    ("Kumarpara", ["KUMARPARA"]),
    ("Birubari", ["BIRUBARI", "BIRU BARI"]),
    ("Bhetapara", ["BHETAPARA"]),
    ("Odalbakra", ["ODALBAKRA", "ODAL BAKRA"]),
    ("Chandmari", ["CHANDMARI"]),
    ("Silpukhuri", ["SILPUKHURI"]),
    ("Uzan Bazar", ["UZAN BAZAR", "UZANBAZAR"]),
    ("Paltan Bazar", ["PALTAN BAZAR", "PALTANBAZAR"]),
    ("Fancy Bazar", ["FANCY BAZAR", "FANCYBAZAR"]),
    ("Athgaon", ["ATHGAON"]),
    ("Machkhowa", ["MACHKHOWA"]),
    ("Bharalumukh", ["BHARALUMUKH"]),
    ("Kamakhya", ["KAMAKHYA"]),
    ("Adabari", ["ADABARI"]),
    ("Basistha", ["BASISTHA CHARIALI", "BASISTHA"]),
    ("Narengi", ["NARENGI", "NARANGI"]),
    ("Geetanagar", ["GEETANAGAR", "GEETA NAGAR"]),
    ("Chandrapur", ["CHANDRAPUR"]),
    ("Amingaon", ["AMINGAON"]),
    ("Changsari", ["CHANGSARI"]),
    ("Sawkuchi", ["SAWKUCHI", "SAUKUCHI"]),
    ("Kahikuchi", ["KAHIKUCHI"]),
    ("Garigaon", ["GARIGAON"]),
    ("Fatasil Ambari", ["FATASIL AMBARI", "FATASIL"]),
    ("Ambari", ["AMBARI"]),
    ("Lachit Nagar", ["LACHIT NAGAR", "LACHITNAGAR"]),
    ("Rajgarh", ["RAJGARH"]),
    ("Bhangagarh", ["BHANGAGARH"]),
    ("Jatia", ["JATIA"]),
    ("Lalmati", ["LALMATI"]),
    ("Pamohi", ["PAMOHI"]),
    ("Boragaon", ["PASCHIM BORAGAON", "BORAGAON"]),
    ("Tetelia", ["TETELIA"]),
    ("Birkuchi", ["BIRKUCHI"]),
    ("Japorigog", ["JAPORIGOG"]),
    ("Anil Nagar", ["ANIL NAGAR"]),
    ("Tarun Nagar", ["TARUN NAGAR"]),
    ("Nabin Nagar", ["NABIN NAGAR"]),
    ("Wireless", ["WIRELESS"]),
    ("Bhaskar Nagar", ["BHASKAR NAGAR"]),
    ("Rehabari", ["REHABARI"]),
    ("Tokobari", ["TOKOBARI"]),
    ("Panbazar", ["PAN BAZAR", "PANBAZAR"]),
    ("Kharghuli", ["KHARGHULI", "KHARGULI"]),
    ("Navagraha", ["NAVAGRAHA", "NABAGRAHA"]),
    ("Chitrachal", ["CHITRACHAL"]),
    ("Chenikuthi", ["CHENIKUTHI", "CENIKUTHI"]),
    ("Jyotinagar", ["PUB JYOTINAGAR", "JYOTINAGAR"]),
    ("Bonda", ["BONDA"]),
    ("Panikhaiti", ["PANIKHAITI"]),
    ("Baghorbori", ["BAGHORBORI", "BAGHARBORI"]),
    ("Bagarbari", ["BAGARBARI"]),
    ("Sijubari", ["SIJUBARI"]),
    ("Zoo Road", ["ZOO TINIALI", "ZOO ROAD"]),
    ("GS Road", ["G S ROAD", "GS ROAD"]),
    ("RG Baruah Road", ["R G BARUAH", "RG BARUAH"]),
    ("MRD Road", ["M R D ROAD", "MRD ROAD"]),
    ("AK Azad Road", ["A K AZAD", "AK AZAD"]),
    ("Kalapahar", ["KALAPAHAR"]),
    ("Supermarket", ["SUPER MARKET", "SUPERMARKET"]),
    ("Last Gate", ["LAST GATE"]),
    ("Downtown", ["DOWN TOWN", "DOWNTOWN"]),
    ("Sarania", ["PUB SARANIA", "SARANIA"]),
    ("New Guwahati", ["NEW GUWAHATI"]),
    ("Palasbari", ["PALASBARI", "PALASHBARI"]),
    ("Katahbari", ["KATAHBARI", "KATABARI"]),
    ("Jayanagar", ["JAYA NAGAR", "JAYANAGAR"]),
    ("Chachal", ["CHACHAL"]),
    ("Biharbari", ["BIHARBARI", "BIHAR BARI"]),
    ("Radhanagar", ["RADHA NAGAR", "RADHANAGAR"]),
    ("Latakata", ["LATAKATA"]),
    ("Maidamgaon", ["MAIDAMGAON", "MAIDAM GAON"]),
    ("Patorkuchi", ["PATORKUCHI"]),
    ("VIP Road", ["V I P ROAD", "VIP ROAD"]),
    ("Mother Teresa Road", ["MOTHER TERESA ROAD"]),
    ("Moinakhurung", ["MOINAKHURUNG"]),
    ("Dakhingaon", ["DAKHINGAON"]),
    ("Sarusajai", ["SARUSAJAI"]),
    ("Barsapara", ["BARSAPARA"]),
    ("Pandu", ["PANDU"]),
    ("Santipur", ["SANTIPUR"]),
    ("Bhutnath", ["BHUTNATH"]),
    ("Garal", ["GARAL"]),
    ("Mikirpara", ["MIKIRPARA"]),
    ("Ramcharani", ["RAMCHARANI"]),
    ("Airport", ["LGBI", "BORJHAR"]),
    ("Sila", ["SILA GRANT", "SILA"]),
    ("Abhoypur", ["ABHOYPUR"]),
    ("Mathgharia", ["MATHGHARIA"]),
    ("Pathar Quarry", ["PATHAR QUARRY", "PATHARQUARRY"]),
    ("Nanda Nagar", ["NANDA NAGAR"]),
    ("Deepor", ["DEEPOR"]),
    ("Kahikuchi", ["KAHIKUCHI"]),
    ("Gauripur", ["GAURIPUR"]),
]


def unwrap_cell(cell):
    parts = re.split(r"<br\s*/?>", cell, flags=re.I)
    cleaned = [re.sub(r"<[^>]+>", "", p) for p in parts]
    text = cleaned[0] if cleaned else ""
    for prev, part in zip(cleaned, cleaned[1:]):
        text += ("" if len(prev) == 29 else " ") + part
    return re.sub(r"\s+", " ", text).strip()


def register():
    html = HTML.read_text(errors="ignore")
    start = html.find('id="compliant_hearing"')
    end = html.find("</table>", start)
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", html[start:end], re.S)[1:]
    out = {}
    for row in rows:
        tds = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        if len(tds) < 8:
            continue
        out[unwrap_cell(tds[1])] = {
            "name": unwrap_cell(tds[4]),
            "promoter": unwrap_cell(tds[5]),
            "location": unwrap_cell(tds[6]),
        }
    return out


def norm(s):
    s = (s or "").upper().replace("&", " AND ")
    s = re.sub(r"[^A-Z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


ALIASES = []
for canonical, names in AREAS:
    for name in names:
        ALIASES.append((norm(name), canonical))
ALIASES.sort(key=lambda item: len(item[0]), reverse=True)


def named_area(addr):
    text = norm(addr)
    best = None
    for alias, canonical in ALIASES:
        for match in re.finditer(r"(?:^| )" + re.escape(alias) + r"(?: |$)", text):
            score = (match.end(), len(alias))
            if best is None or score > best[0]:
                best = (score, canonical)
    return best[1] if best else None


def fallback_area(addr):
    a = re.sub(r"\s+", " ", addr or "")
    a = re.sub(r"\b\d{6}\b", " ", a)
    a = re.sub(r"\bGUWAHATI\s*[-–]\s*\d+\b", " ", a, flags=re.I)
    parts = [p.strip(" .") for p in re.split(r"[,;]", a) if p.strip()]
    if len(parts) <= 1:
        chunk = re.sub(r"\b(ASSAM|KAMRUP(\s*\(M\)|\s*METRO)?|GUWAHATI|GHY)\b", " ", a, flags=re.I)
        parts = [re.sub(r"\s+", " ", chunk).strip(" .,-")]
    cleaned = []
    for part in parts:
        part = re.sub(r"\b(ASSAM|KAMRUP(\s*\(M\)|\s*METRO)?|GUWAHATI|GHY|DISTRICT|DIST)\b\.?", " ", part, flags=re.I)
        part = re.sub(r"\b(PIN|P\.?\s*O|P\.?\s*S)\b\.?", " ", part, flags=re.I)
        part = re.sub(r"\b(WARD|HOUSE|H\s*/?\s*NO|HN|PLOT|DAG|PATTA)\b\.?\s*(NO\.?)?\s*[-./]?\s*\d+[A-Z]?", " ", part, flags=re.I)
        part = re.sub(r"\b(VILLAGE|VILL|MOUZA|TEHSIL)\b\.?", " ", part, flags=re.I)
        part = re.sub(r"\b(NEAR|OPP\.?|OPPOSITE|BEHIND|BESIDE|BACKSIDE|ADJACENT)\b.*", " ", part, flags=re.I)
        part = re.sub(r"\b(NH|SH)\s*[-]?\s*\d+\b", " ", part, flags=re.I)
        part = re.sub(r"[^A-Za-z0-9 .&'-]", " ", part)
        part = re.sub(r"\s+", " ", part).strip(" .,-")
        if len(re.sub(r"[^A-Za-z]", "", part)) < 4:
            continue
        cleaned.append(part)
    if not cleaned:
        return None
    choice = cleaned[-1]
    road = re.compile(r"\b(PATH|ROAD|LANE|BYE\s*LANE|BYELANE|STREET|GALI|AVENUE)\b", re.I)
    if road.search(choice) and len(cleaned) >= 2 and not road.search(cleaned[-2]):
        choice = cleaned[-2]
    words = choice.split()
    if len(words) > 3:
        choice = " ".join(words[-3:])
    return " ".join(w.capitalize() if w.isalpha() else w for w in choice.split())


def inside(lat, lon):
    return BOX[0] <= lat <= BOX[1] and BOX[2] <= lon <= BOX[3]


GENERIC = {"ROAD", "PATH", "LANE", "NAGAR", "GAON", "BARI", "BAZAR", "BAZAAR"}


def token_ok(query, hit):
    blob = (hit.get("display_name") or "").upper()
    if hit.get("type") == "city":
        return False
    words = [w for w in norm(query).split() if len(w) >= 2 and w not in GENERIC]
    if not words:
        words = [w for w in norm(query).split() if len(w) >= 2]
    if not words:
        return False
    def seen(word):
        return (word if len(word) <= 3 else word[:4]) in blob
    if not any(seen(word) for word in words):
        return False
    return all(seen(word) for word in words if len(word) <= 3)


def nominatim(query):
    url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode({
        "q": query,
        "format": "jsonv2",
        "limit": 3,
        "countrycodes": "in",
        "viewbox": "91.35,26.40,92.10,25.95",
        "bounded": 0,
        "addressdetails": 1,
    })
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.loads(response.read().decode())


def geocode(name, cache):
    if name in cache:
        return cache[name]
    hit = None
    for query in (f"{name}, Guwahati, Assam", f"{name}, Kamrup, Assam"):
        try:
            results = nominatim(query)
        except Exception as exc:
            print("geocode error", name, exc, flush=True)
            time.sleep(2)
            continue
        for result in results:
            lat, lon = float(result["lat"]), float(result["lon"])
            if inside(lat, lon) and token_ok(name, result):
                hit = {
                    "lat": round(lat, 5),
                    "lng": round(lon, 5),
                    "matched": result.get("display_name", "")[:140],
                    "kind": result.get("type") or "",
                }
                break
        time.sleep(1.1)
        if hit:
            break
    cache[name] = hit
    return hit


def main():
    listed = register()
    text = INV.read_text()
    inventory = json.loads(text.split("=", 1)[1].strip().rstrip(";"))
    repaired = 0
    for row in inventory:
        row.pop("price", None)
        src = listed.get(row["reg"])
        if not src:
            continue
        if src["location"] and src["location"] != row["location"]:
            row["location"] = src["location"]
            repaired += 1
        if src["name"]:
            row["name"] = src["name"]
        if src["promoter"]:
            row["promoter"] = src["promoter"]
        area = named_area(row["location"])
        row["area"] = area
        row["area_source"] = "locality" if area else ""
    # Streets and one-off names fill in where no known locality was written.
    counts = Counter(row.get("area") or fallback_area(row["location"]) for row in inventory)
    for row in inventory:
        if row.get("area"):
            continue
        area = fallback_area(row["location"])
        if area and counts[area] >= 2:
            row["area"] = area
            row["area_source"] = "address"
        else:
            row["area"] = ""
            row["area_source"] = ""

    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    wanted = sorted({row["area"] for row in inventory if row.get("area")})
    print(f"repaired addresses {repaired}; localities to place {len(wanted)}", flush=True)
    placed = 0
    for i, name in enumerate(wanted, 1):
        hit = geocode(name, cache)
        if i % 10 == 0 or i == len(wanted):
            CACHE.write_text(json.dumps(cache))
            print(f"geocoded {i}/{len(wanted)}", flush=True)
        if hit:
            placed += 1
    CACHE.write_text(json.dumps(cache, indent=1))
    for row in inventory:
        hit = cache.get(row.get("area") or "")
        row["lat"] = hit["lat"] if hit else None
        row["lng"] = hit["lng"] if hit else None
    INV.write_text("window.INVENTORY = " + json.dumps(inventory, ensure_ascii=False) + ";\n")
    if JSON_OUT.exists():
        raw = json.loads(JSON_OUT.read_text())
        by_reg = {row["reg"]: row for row in inventory}
        for rec in raw:
            src = by_reg.get(rec.get("reg"))
            if not src:
                continue
            rec["location"] = src["location"]
            rec["name"] = src["name"]
            rec["promoter"] = src["promoter"]
            rec["area"] = src["area"]
            rec["lat"] = src["lat"]
            rec["lng"] = src["lng"]
        JSON_OUT.write_text(json.dumps(raw, indent=1))
    on_map = sum(1 for row in inventory if row.get("lat"))
    print(f"placed localities {placed}/{len(wanted)}; projects on the map {on_map}/{len(inventory)}", flush=True)
    missed = [name for name in wanted if not cache.get(name)]
    print("not placed:", ", ".join(missed[:40]), flush=True)


if __name__ == "__main__":
    main()
