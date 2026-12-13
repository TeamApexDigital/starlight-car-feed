# Starlight Motors – daily Facebook car list

Every morning GitHub rebuilds `starlight-vehicles.csv` from the in-stock cars on
[starlight-motors.com](https://www.starlight-motors.com) and publishes it here:

**Feed address for Facebook:** https://teamapexdigital.github.io/starlight-car-feed/starlight-vehicles.csv

- Built by `build_feed.py` (no extra software needed).
- `status.json` shows when it last ran, how many cars are in the list, and which cars were skipped (usually: sold).
- Facebook's Vehicles catalog fetches the feed address once a day, so new cars appear and sold cars drop off by themselves.
- Contains only what is already public on Starlight's website.

Maintained by Team Apex Digital.
