#!/usr/bin/env python3
"""Builds Starlight Motors' daily Facebook car list (Meta vehicle catalog feed).

Finds every in-stock car on starlight-motors.com (Carsforsale siteFLEX website),
copies the details Facebook needs from each car page's built-in car data
(schema.org "Car" block), and writes starlight-vehicles.csv. Uses only Python's
built-in tools, so it runs on GitHub's computers with nothing to install.

vehicle_id = the car's ID in its web address: /Inventory/Details/<id>.
The website tracking code (Meta pixel ViewContent) must send the same ID.

Carsforsale's server sometimes answers "500 Internal Server Error" for a minute
or two. So the car list is read from two places (either one is enough), a short
outage is waited out, a car whose page hiccups keeps its last good details, and
a run only counts as failed when the Facebook list is going stale.
"""
import csv, html, json, re, sys, time, urllib.error, urllib.parse, urllib.request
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

LIST_WAITS = (0, 30, 60, 90, 120)  # seconds between tries at the car lists (about 5 minutes in all)
CAR_RETRY_WAIT = 60                # pause before a second try at car pages that hiccuped
STALE_HOURS = 12                   # only fail (and send GitHub's email) once the list is this old
TIME_BUDGET = 11 * 60              # stop reading the website after 11 minutes (GitHub stops the job at 20)
START = time.monotonic()

def temporary(e):
    """True for a hiccup worth retrying (server error, timeout, dropped
    connection). False for a real answer like 404 Not Found."""
    if isinstance(e, urllib.error.HTTPError):
        return e.code >= 500 or e.code in (408, 425, 429)
    return True

def fetch(url, data=None, tries=3):
    for n in range(tries):
        try:
            req = urllib.request.Request(url, data=data, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.read().decode("utf-8", "ignore")
        except Exception as e:
            if n == tries - 1 or not temporary(e):
                raise
            time.sleep(3 * (n + 1))

def try_fetch(url):
    try:
        return fetch(url, tries=2)
    except Exception as e:
        print("Could not read", url, "-", e, file=sys.stderr)
        return None

def clean(t):
    t = re.sub(r"<br\s*/?>", "\n", t or "", flags=re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    t = html.unescape(t)
    t = re.sub(r"[ \t\r\f\v]+", " ", t)
    t = re.sub(r"\s*\n\s*", "\n", t)
    t = re.sub(r"\n{2,}", "\n", t)
    return t.strip()

def car_ids():
    """Every in-stock car is listed in two places: the main inventory page
    (/cars-for-sale, all cars on one page) and the website's page list
    (sitemap). Either one alone is enough. The brand and body-style pages named
    in the sitemap are read too, as an extra check. If neither list answers,
    keep trying for about 5 minutes. Returns None if the website stays down."""
    inventory = sitemap = None
    for wait in LIST_WAITS:
        if wait and time.monotonic() - START + wait > TIME_BUDGET:
            break
        if wait:
            print(f"Website car lists not answering; trying again in {wait} seconds", file=sys.stderr)
            time.sleep(wait)
        inventory = try_fetch(SITE + "/cars-for-sale")
        sitemap = try_fetch(SITE + "/sitemap.xml")
        if inventory or sitemap:
            break
    if not (inventory or sitemap):
        return None
    ids, pages = [], []
    if inventory:
        ids += re.findall(ID_RE, inventory)
    if sitemap:
        ids += re.findall(ID_RE, sitemap)
        pages = [html.unescape(u) for u in re.findall(r"<loc>\s*([^<]+?-for-sale)\s*</loc>", sitemap)]
    for p in pages:
        if p.rstrip("/") == SITE + "/cars-for-sale":
            continue
        page = try_fetch(p)
        if page:
            ids += re.findall(ID_RE, page)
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

def previous_rows():
    """Last good list, by car ID, so a car whose page hiccups keeps its details."""
    try:
        with open(OUT_CSV, newline="", encoding="utf-8") as f:
            return {r["vehicle_id"].lower(): r for r in csv.DictReader(f) if r.get("vehicle_id")}
    except Exception:
        return {}

def kept_last_time():
    """Cars that were already carried over by the previous run."""
    try:
        with open(OUT_STATUS, encoding="utf-8") as f:
            return {i.lower() for u in json.load(f).get("kept_from_last_list", []) for i in re.findall(ID_RE, u)}
    except Exception:
        return set()

def list_age_hours():
    try:
        with open(OUT_STATUS, encoding="utf-8") as f:
            built = datetime.strptime(json.load(f)["built_at_utc"], "%Y-%m-%d %H:%M")
        return (datetime.now(timezone.utc) - built.replace(tzinfo=timezone.utc)).total_seconds() / 3600
    except Exception:
        return None

def website_trouble(why):
    """Leave the current list online. Only fail the run (GitHub then sends its
    failure email) once the list has gone STALE_HOURS without a refresh."""
    age = list_age_hours()
    if age is not None and age < STALE_HOURS:
        print(f"::warning::{why} Kept the car list from {age:.1f} hours ago; the next run will try again.")
        sys.exit(0)
    shown = "an unknown time" if age is None else f"{age:.0f} hours"
    print(f"::error::{why} The Facebook car list has not been refreshed for {shown}.")
    sys.exit(1)

def check_car(cid):
    """Returns (car, None, None) if usable, or (None, reason, error) if not.
    reason "hiccup" means a server error or timeout: worth another try."""
    if time.monotonic() - START > TIME_BUDGET:
        return None, "hiccup", TimeoutError("run time limit reached; website too slow")
    try:
        car = parse_car(cid, fetch(f"{SITE}/Inventory/Details/{cid}"))
    except Exception as e:
        return None, ("hiccup" if temporary(e) else "page error"), e
    if not car: return None, "no car data on page", None
    if not car["in_stock"]: return None, "sold / not in stock", None
    if not car["photos"]: return None, "no photos", None
    if not car["price"] or float(car["price"] or 0) <= 0: return None, "no price", None
    if not (car["year"] and car["make"] and car["model"]): return None, "missing year/make/model", None
    return car, None, None

def main():
    ids = car_ids()
    if ids is None:
        website_trouble("starlight-motors.com did not answer for about 5 minutes (Carsforsale server error).")
    print(f"Car pages found on the website: {len(ids)}")
    old, kept_before = previous_rows(), kept_last_time()
    cars, skipped, kept, hiccups = [], [], [], []
    for cid in ids:
        car, reason, err = check_car(cid)
        if car: cars.append(car)
        elif reason == "hiccup": hiccups.append(cid)
        else: skipped.append((f"{SITE}/Inventory/Details/{cid}", f"{reason}: {err}" if err else reason))
        time.sleep(0.4)  # be gentle with the website
    if hiccups:
        print(f"{len(hiccups)} car page(s) had a server hiccup; trying them again in {CAR_RETRY_WAIT} seconds",
              file=sys.stderr)
        time.sleep(CAR_RETRY_WAIT)
        for cid in hiccups:
            url = f"{SITE}/Inventory/Details/{cid}"
            car, reason, err = check_car(cid)
            if car: cars.append(car)
            elif reason == "hiccup" and cid in old and cid not in kept_before:
                kept.append(old[cid])  # at most one run in a row
            elif reason == "hiccup": skipped.append((url, f"page error: {err}"))
            else: skipped.append((url, f"{reason}: {err}" if err else reason))
            time.sleep(0.4)
    print(f"Cars usable: {len(cars)} · kept from last list: {len(kept)} · skipped: {len(skipped)}")
    # Safety net: if the website looked broken, stop before touching the files,
    # so the last good list stays online.
    if len(cars) < 5:
        website_trouble(f"Only {len(cars)} car pages could be read.")
    vin_info = decode_vins([c["vin"] for c in cars])

    cols = ["vehicle_id", "vin", "title", "description", "url", "make", "model", "year", "trim",
            "mileage.value", "mileage.unit", "body_style", "price", "exterior_color", "interior_color",
            "state_of_vehicle", "transmission", "drivetrain", "fuel_type", "availability"] \
           + list(DEALER.keys()) + [f"image[{i}].url" for i in range(MAX_IMAGES)]
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, quoting=csv.QUOTE_MINIMAL, restval="", extrasaction="ignore")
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
        for row in kept:  # page hiccuped twice: last good details, unchanged
            w.writerow(row)

    status = {
        "built_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
        "car_pages_found": len(ids), "cars_in_feed": len(cars) + len(kept),
        "kept_from_last_list": [f"{SITE}/Inventory/Details/{r['vehicle_id']}" for r in kept],
        "skipped": [{"url": u, "reason": why} for u, why in skipped],
    }
    with open(OUT_STATUS, "w", encoding="utf-8") as f:
        json.dump(status, f, indent=2)
    print(f"Wrote {OUT_CSV} with {len(cars) + len(kept)} cars")

if __name__ == "__main__":
    main()
