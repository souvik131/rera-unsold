#!/usr/bin/env python3
"""Load the 22 December WhatsApp listings onto the desk if the book is empty."""

import argparse
from pathlib import Path

import listings

SEED = [
    {
        "id": "lst_comm_floor",
        "kind": "rent_commercial",
        "title": "1st floor commercial space",
        "place": "",
        "floor": "1",
        "carpet_sqft": 4000,
        "rent_psf": 90,
        "price": 360000,
        "amenities": ["2 lifts", "Security", "No power backup", "Zaika water"],
        "notes": "4000 sq ft plus. 90 rs per sq ft.",
        "raw": "1st floor\n4000sqft+\n90rs/sqft\n2 Lifts\nSecurity\nNo power backup\nZaika water\n9864501706",
        "contacts": [{"role": "owner", "phone": "9864501706"}],
        "media": [
            ("00000105-PHOTO-2026-12-22-19-58-29.jpg", "floor"),
            ("00000106-PHOTO-2026-12-22-19-58-29.jpg", "floor"),
            ("00000107-PHOTO-2026-12-22-19-58-30.jpg", "floor"),
            ("00000108-PHOTO-2026-12-22-19-58-30.jpg", "floor"),
            ("00000109-PHOTO-2026-12-22-19-58-30.jpg", "floor"),
            ("00000110-PHOTO-2026-12-22-19-58-31.jpg", "floor"),
            ("00000111-PHOTO-2026-12-22-19-58-31.jpg", "floor"),
            ("00000112-VIDEO-2026-12-22-19-58-31.mp4", "floor"),
            ("00000113-PHOTO-2026-12-22-19-58-32.jpg", "exterior"),
            ("00000114-PHOTO-2026-12-22-19-58-32.jpg", "exterior"),
            ("00000115-PHOTO-2026-12-22-19-58-32.jpg", "exterior"),
            ("00000116-PHOTO-2026-12-22-19-58-33.jpg", "exterior"),
            ("00000117-PHOTO-2026-12-22-19-58-34.jpg", "exterior"),
            ("00000118-PHOTO-2026-12-22-19-58-34.jpg", "exterior"),
            ("00000119-PHOTO-2026-12-22-19-58-34.jpg", "exterior"),
            ("00000120-PHOTO-2026-12-22-19-58-35.jpg", "exterior"),
            ("00000122-PHOTO-2026-12-22-19-58-36.jpg", "exterior"),
        ],
    },
    {
        "id": "lst_uzan_3bhk",
        "kind": "rent_residential",
        "title": "Ishwar Apartment 3 BHK",
        "place": "Uzan Bazar",
        "building": "Ishwar Apartment",
        "bhk": "3",
        "carpet_sqft": 1370,
        "floors_total": "G+5",
        "floor": "5",
        "price": 37000,
        "price_note": "Last 35k",
        "raw": "3bhk 1370sqft carpet\nUzan Bazar\nG + 5\n5th floor\nRent 37k (35k last)\nIshwar Apartment\n8369157240",
        "contacts": [{"role": "owner", "phone": "8369157240"}],
        "media": [("00000131-VIDEO-2026-12-22-20-00-29.mp4", "")],
    },
    {
        "id": "lst_hengrabari_2bhk",
        "kind": "rent_residential",
        "title": "Hengrabari 2 BHK apartment",
        "place": "Hengrabari",
        "bhk": "2",
        "price": 20000,
        "price_note": "Including maintenance",
        "maps_url": "https://maps.app.goo.gl/GHk3fNgRFbaGwcWh7",
        "raw": "2bhk Apartment\nHengrabari\n20k including maintenance",
        "contacts": [{"role": "owner", "phone": "9854051242"}],
        "media": [
            ("00000141-PHOTO-2026-12-22-20-01-39.jpg", "balcony"),
            ("00000142-PHOTO-2026-12-22-20-01-40.jpg", ""),
            ("00000143-PHOTO-2026-12-22-20-01-40.jpg", ""),
            ("00000144-PHOTO-2026-12-22-20-01-40.jpg", ""),
            ("00000145-PHOTO-2026-12-22-20-01-41.jpg", ""),
            ("00000146-PHOTO-2026-12-22-20-01-41.jpg", ""),
        ],
    },
    {
        "id": "lst_rehabari_3bhk",
        "kind": "resale_residential",
        "title": "Rehabari 3 BHK",
        "place": "Rehabari",
        "bhk": "3",
        "super_sqft": 1100,
        "carpet_sqft": 930,
        "floors_total": "G+6",
        "floor": "5",
        "year": "2019",
        "price": 6500000,
        "negotiable": True,
        "amenities": ["Guard"],
        "raw": "Rehabari\n3bhk\nSuperbuiltup 1100sqft\nCarpet area 930sqft\nG + 6\n5th floor\n2019 (8yrs)\nSALE 65LAKH (negotiable)\n9707155471 Guard\n7604040811 Owner",
        "contacts": [
            {"role": "guard", "phone": "9707155471"},
            {"role": "owner", "phone": "7604040811"},
        ],
        "media": [],
    },
    {
        "id": "lst_bhetapara_shop",
        "kind": "rent_commercial",
        "title": "Bhetapara ground floor shop",
        "place": "Bhetapara",
        "landmark": "Near Baskin Robbins",
        "floor": "GF",
        "carpet_sqft": 700,
        "price": 20000,
        "deposit": 650000,
        "lat": 26.114019,
        "lng": 91.787636,
        "maps_url": "https://maps.google.com/?q=26.114019,91.787636",
        "raw": "Bhetapara near Baskin Robins\nGF 700sqft\n20k rent\n6.5L SD\n9954767308",
        "contacts": [{"role": "owner", "phone": "9954767308"}],
        "media": [
            ("00000161-PHOTO-2026-12-22-20-04-31.jpg", "floor"),
            ("00000162-PHOTO-2026-12-22-20-04-31.jpg", "floor"),
            ("00000163-PHOTO-2026-12-22-20-04-32.jpg", "floor"),
            ("00000164-PHOTO-2026-12-22-20-04-33.jpg", "floor"),
            ("00000165-PHOTO-2026-12-22-20-04-34.jpg", "floor"),
            ("00000166-PHOTO-2026-12-22-20-04-35.jpg", "floor"),
            ("00000167-VIDEO-2026-12-22-20-04-37.mp4", "floor"),
            ("00000168-VIDEO-2026-12-22-20-04-37.mp4", "floor"),
            ("00000169-VIDEO-2026-12-22-20-04-46.mp4", "floor"),
        ],
    },
    {
        "id": "lst_silpukhuri_1bhk",
        "kind": "rent_residential",
        "title": "Silpukhuri 1 BHK with balcony",
        "place": "Silpukhuri",
        "bhk": "1",
        "floor": "2",
        "price": 13500,
        "amenities": ["Balcony", "Bike parking"],
        "raw": "Silpukhuri\n1bhk with balcony\n13.5k\n2nd floor\nBike parking\n9435733752",
        "contacts": [{"role": "owner", "phone": "9435733752"}],
        "media": [("00000174-VIDEO-2026-12-22-20-06-04.mp4", "")],
    },
]


def attach_seed_media(row, media_dir):
    if not media_dir:
        return
    folder = Path(media_dir)
    pid = "lst:" + row["id"]
    for name, tag in row.get("media") or []:
        path = folder / name
        if not path.exists():
            continue
        suffix = path.suffix.lower()
        types = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".mp4": "video/mp4", ".mov": "video/quicktime"}
        listings.attach_media(pid, path.name, types.get(suffix, ""), path.read_bytes(), tag, "seed")


def seed(media_dir=None, force=False):
    existing = listings.load_listings()
    if existing and not force:
        print(f"book already has {len(existing)} listings")
        return existing
    rows = []
    for item in SEED:
        data = dict(item)
        media = data.pop("media", [])
        stored = listings.listing_from(data, {"id": item["id"], "media": []})
        stored["id"] = item["id"]
        stored["created_by"] = "seed"
        if stored.get("maps_url") and stored.get("lat") is None:
            pin = listings.resolve_pin(stored.get("maps_url"))
            if pin:
                stored["lat"], stored["lng"] = pin["lat"], pin["lng"]
        rows.append(stored)
    listings.save_listings(rows)
    if media_dir:
        for item in SEED:
            attach_seed_media(item, media_dir)
    print(f"seeded {len(rows)} listings")
    return listings.load_listings()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--media", default="")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    seed(args.media or None, args.force)


if __name__ == "__main__":
    main()
