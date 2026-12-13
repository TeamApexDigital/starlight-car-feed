#!/usr/bin/env python3
"""Builds Starlight Motors' daily Facebook car list (Meta vehicle catalog feed).

Finds every in-stock car on starlight-motors.com (Carsforsale siteFLEX website),
copies the details Facebook needs from each car page's built-in car data
(schema.org "Car" block), and writes starlight-vehicles.csv. Uses only Python's
built-in tools, so it runs on GitHub's computers with nothing to install.

vehicle_id = the car's ID in its web address: /Inventory/Details/<id>.
The website tracking code (Meta pixel ViewContent) must send the same ID.
"""
import csv, html, json, re, sys, time, urllib.parse, urllib.request
from datetime import datetime, timezone

SITE = "https://www.starlight-motors.com"
OUT_CSV = "starlight-vehicles.csv"
OUT_STATUS = "status.json"
UA = "Mozilla/5.0 (compatible; StarlightCarFeed/1.0; +https://teamapexdigital.github.io/starlight-car-feed/)"
ID_RE = r"/Inventory/Details/([0-9a-fA-F-]{36})"

DEALER = {
    "dealer_name": "Starlight Motors",
    "dealer_phone": "+1 8153559141",
    "address.addr1": "4719 W Elm St",
    "address.city": "McHenry",
    "address.region": "IL",
    "address.postal_code": "60050",
    "address.country": "US",
    "latitude": "42.348300",   # US Census geocoder, 4719 W Elm St, McHenry IL
    "longitude": "-88.290017",
}
MAX_IMAGES = 20

def fetch(url, data=None, tries=3):
    for n in range(tries):
        try:
            req = urllib.request.Request(url, data=data, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.read().decode("utf-8", "ignore")
        except Exception:
            if n == tries - 1:
                raise
            time.sleep(3 * (n + 1))

def clean(t):
    t = re.sub(r"<br\s*/?>", "\n", t or "", flags=re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    t = html.unescape(t)
    t = re.sub(r"[ \t\r\f\v]+", " ", t)
    t = re.sub(r"\s*\n\s*", "\n", t)
    t = re.sub(r"\n{2,}", "\n", t)
    return t.strip()

def car_ids():
    """The website's page list (sitemap) has every in-stock car. The brand and
    body-style pages and the main inventory page are read too, as a backup."""
    ids, pages = [], []
    sm = fetch(SITE + "/sitemap.xml")
    ids += re.findall(ID_RE, sm)
    pages = [html.unescape(u) for u in re.findall(r"<loc>\s*([^<]+?-for-sale)\s*</loc>", sm)]
    pages.append(SITE + "/cars-for-sale")
    for p in pages:
        try:
            ids += re.findall(ID_RE, fetch(p))
        except Exception as e:
            print("Could not read", p, e, file=sys.stderr)
        time.sleep(0.3)
    seen, out = set(), []
    for i in ids:
        i = i.lower()
        if i not in seen:
            seen.add(i); out.append(i)
    return out

def ld_blocks(s):
    out = []
    for b in re.findall(r'<script type="application/ld\+json">\s*(.*?)\s*</script>', s, re.S):
        try:
            out.append(json.loads(b))
        except Exception:
            pass
    return out

def parse_car(cid, s):
    blocks = ld_blocks(s)
    car = next((b for b in blocks if b.get("@type") == "Car"), None)
    if not car:
        return None
    gallery = next((b for b in blocks if b.get("@type") == "ImageGallery"), {})
    photos = []
    for im in gallery.get("Image", []):
        u = im.get("url") or im.get("image")
        if u and u not in photos:
            photos.append(u)
    main = car.get("image")
    if isinstance(main, str) and main not in photos:
        photos.insert(0, main)
    offers = car.get("offers") or {}
    miles = (car.get("mileageFromOdometer") or {}).get("value")
    return {
        "id": cid,
        "url": car.get("url") or f"{SITE}/Inventory/Details/{cid}",
        "name": clean(car.get("name", "")),
        "year": str(car.get("modelDate", "")).strip(),
        "make": ((car.get("brand") or {}).get("name") or "").strip(),
        "model": str(car.get("model", "")).strip(),
        "trim": clean(str(car.get("vehicleConfiguration", ""))),
        "vin": str(car.get("vehicleIdentificationNumber", "")).strip().upper(),
        "miles": str(int(float(miles))) if miles not in (None, "") else "",
        "price": str(offers.get("price", "")).strip(),
        "in_stock": "instock" in str(offers.get("availability", "")).lower(),
        "condition": str(car.get("itemCondition", "")),
        "body": str(car.get("bodyType", "")),
        "drive": str(car.get("driveWheelConfiguration", "")),
        "fuel": str(car.get("fuelType", "")),
        "transmission": str(car.get("vehicleTransmission", "")),
        "exterior": str(car.get("color", "")),
        "interior": str(car.get("vehicleInteriorColor", "")),
        "photos": photos,
        "description": clean(car.get("description", "")),
    }

def decode_vins(vins):
    """Free US government (NHTSA vPIC) VIN decoder: backup for body style and fuel."""
    out = {}
    vins = [v for v in vins if len(v) == 17]
    for i in range(0, len(vins), 50):
        batch = vins[i:i + 50]
        data = urllib.parse.urlencode({"format": "json", "data": ";".join(batch)}).encode()
        try:
            res = json.loads(fetch("https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVINValuesBatch/", data))
            for r in res.get("Results", []):
                out[r.get("VIN", "")] = r
        except Exception as e:
            print("VIN decoder unavailable for a batch:", e, file=sys.stderr)
    return out

def body_style(site_body, vin_body):
    for b in ((site_body or "").lower(), (vin_body or "").lower()):
        if not b: continue
        if "pickup" in b or "truck" in b: return "TRUCK"
        if "minivan" in b: return "MINIVAN"
        if "crossover" in b: return "CROSSOVER"
        if "sport utility" in b or "suv" in b: return "SUV"
        if "convertible" in b or "cabriolet" in b: return "CONVERTIBLE"
        if "coupe" in b: return "COUPE"
        if "hatchback" in b or "liftback" in b: return "HATCHBACK"
        if "wagon" in b: return "WAGON"
        if "van" in b: return "VAN"
        if "sedan" in b or "saloon" in b: return "SEDAN"
    return "OTHER"

def fuel_type(site_fuel, r):
    f = (site_fuel or r.get("FuelTypePrimary") or "").lower()
    e = (r.get("ElectrificationLevel") or "").lower()
    if "hybrid" in f or "hev" in e or "hybrid" in e: return "HYBRID"
    if "electric" in f and not f.startswith("gas"): return "ELECTRIC"
    if "flex" in f: return "FLEX"
    if "diesel" in f: return "DIESEL"
    if "gas" in f: return "GASOLINE"
    return ""

def drivetrain(site_value, r):
    d = (site_value or "").lower()
    if "allwheel" in d: return "AWD"
    if "fourwheel" in d: return "4X4"
    if "frontwheel" in d: return "FWD"
    if "rearwheel" in d: return "RWD"
    d = (r.get("DriveType") or "").upper()
    if "AWD" in d or "ALL" in d: return "AWD"
    if "4WD" in d or "4X4" in d or "4-WHEEL" in d or "FOUR" in d: return "4X4"
    if "FWD" in d or "FRONT" in d: return "FWD"
    if "RWD" in d or "REAR" in d: return "RWD"
    return ""

def tidy_color(c):
    c = (c or "").strip()
    return c.title() if c.isupper() else c

def transmission(t):
    t = (t or "").lower()
    if "manual" in t: return "Manual"
    if any(k in t for k in ("auto", "cvt", "clutch", "dsg", "dct", "shiftable")): return "Automatic"
    return ""

def main():
    ids = car_ids()
    print(f"Car pages found on the website: {len(ids)}")
    cars, skipped = [], []
    for cid in ids:
        url = f"{SITE}/Inventory/Details/{cid}"
        try:
            car = parse_car(cid, fetch(url))
        except Exception as e:
            skipped.append((url, f"page error: {e}")); continue
        reason = None
        if not car: reason = "no car data on page"
        elif not car["in_stock"]: reason = "sold / not in stock"
        elif not car["photos"]: reason = "no photos"
        elif not car["price"] or float(car["price"] or 0) <= 0: reason = "no price"
        elif not (car["year"] and car["make"] and car["model"]): reason = "missing year/make/model"
        if reason:
            skipped.append((url, reason)); continue
        cars.append(car)
        time.sleep(0.4)  # be gentle with the website
    print(f"Cars usable: {len(cars)} · skipped: {len(skipped)}")
    # Safety net: if the website looked broken, stop before touching the files,
    # so yesterday's good list stays online.
    if len(cars) < 5:
        print("Too few cars found; leaving the existing feed alone.", file=sys.stderr)
        sys.exit(1)
    vin_info = decode_vins([c["vin"] for c in cars])

    cols = ["vehicle_id", "vin", "title", "description", "url", "make", "model", "year", "trim",
            "mileage.value", "mileage.unit", "body_style", "price", "exterior_color", "interior_color",
            "state_of_vehicle", "transmission", "drivetrain", "fuel_type", "availability"] \
           + list(DEALER.keys()) + [f"image[{i}].url" for i in range(MAX_IMAGES)]
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, quoting=csv.QUOTE_MINIMAL)
        w.writeheader()
        for c in cars:
            r = vin_info.get(c["vin"], {})
            title = " ".join(x for x in [c["year"], c["make"], c["model"], c["trim"]] if x)
            desc = c["description"] or f"Used {title} for sale at Starlight Motors in McHenry, IL."
            row = {
                "vehicle_id": c["id"], "vin": c["vin"], "title": title[:500], "description": desc[:5000],
                "url": c["url"], "make": c["make"], "model": c["model"], "year": c["year"], "trim": c["trim"][:50],
                "mileage.value": c["miles"] or "0", "mileage.unit": "MI",
                "body_style": body_style(c["body"], r.get("BodyClass")),
                "price": f"{round(float(c['price']))} USD",
                "exterior_color": tidy_color(c["exterior"]) or "Other",
                "interior_color": tidy_color(c["interior"]),
                "state_of_vehicle": "New" if "newcondition" in c["condition"].lower() else "Used",
                "transmission": transmission(c["transmission"]), "drivetrain": drivetrain(c["drive"], r),
                "fuel_type": fuel_type(c["fuel"], r), "availability": "available",
            }
            row.update(DEALER)
            for i, p in enumerate(c["photos"][:MAX_IMAGES]):
                row[f"image[{i}].url"] = p
            w.writerow(row)

    status = {
        "built_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
        "car_pages_found": len(ids), "cars_in_feed": len(cars),
        "skipped": [{"url": u, "reason": why} for u, why in skipped],
    }
    with open(OUT_STATUS, "w", encoding="utf-8") as f:
        json.dump(status, f, indent=2)
    print(f"Wrote {OUT_CSV} with {len(cars)} cars")

if __name__ == "__main__":
    main()
