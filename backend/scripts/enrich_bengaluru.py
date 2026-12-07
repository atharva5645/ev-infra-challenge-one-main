"""
Enrich bee_snapshot.json with the complete set of charging stations for
Bengaluru Urban and Bengaluru Rural from the BEE API.
Then re-seed the SQLite database with the full dataset.
"""
import asyncio
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

# Add backend directory to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db.ingest import ingest_snapshot

SNAPSHOT_PATH = Path(__file__).resolve().parent.parent / "app" / "data" / "bee_snapshot.json"


def fetch_district_stations(district_name: str, max_pages: int = 50) -> list[dict]:
    stations = []
    seen = set()
    encoded_district = urllib.parse.quote(district_name)
    print(f"Fetching stations for {district_name}...")
    for page in range(1, max_pages + 1):
        url = f"https://ev-charging-stations-api.vercel.app/v1/stations?district={encoded_district}&page={page}&limit=100"
        try:
            req = urllib.request.urlopen(url, timeout=12)
            data = json.loads(req.read())
            batch = data.get("data", [])
            if not batch:
                break
            for s in batch:
                sid = s.get("id")
                if sid and sid not in seen:
                    seen.add(sid)
                    stations.append(s)
            if page % 10 == 0 or page == 1 or len(batch) < 100:
                print(f"  Page {page}: {len(stations)} accumulated")
            if len(batch) < 100:
                break
        except Exception as e:
            print(f"  Warning on page {page}: {e}")
            break
        time.sleep(0.05)
    return stations


async def main():
    if not SNAPSHOT_PATH.exists():
        print("Snapshot file does not exist!")
        return

    with open(SNAPSHOT_PATH, "r", encoding="utf-8") as f:
        snapshot = json.load(f)

    existing_stations = snapshot.get("stations", [])
    station_map = {s["id"]: s for s in existing_stations if "id" in s}
    initial_count = len(station_map)
    print(f"Initial station count in snapshot: {initial_count}")

    # Fetch Bengaluru Urban & Rural
    urban_stations = fetch_district_stations("Bengaluru Urban", max_pages=50)
    rural_stations = fetch_district_stations("Bengaluru Rural", max_pages=5)

    added = 0
    for s in urban_stations + rural_stations:
        sid = s.get("id")
        if sid and sid not in station_map:
            station_map[sid] = s
            added += 1
        elif sid:
            # Update with fresh attributes
            station_map[sid].update(s)

    merged_stations = list(station_map.values())
    snapshot["stations"] = merged_stations
    print(f"Added {added} new stations. Total stations now in snapshot: {len(merged_stations)}")

    with open(SNAPSHOT_PATH, "w", encoding="utf-8") as f:
        json.dump(snapshot, f, ensure_ascii=False, indent=2)
    print("Updated bee_snapshot.json saved successfully.")

    # Re-seed database
    print("Re-seeding SQLite database...")
    await ingest_snapshot(drop_tables=True)
    print("Database re-seeded successfully!")


if __name__ == "__main__":
    import urllib.parse
    asyncio.run(main())
