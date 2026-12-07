import asyncio
import httpx
import json
import sqlite3
from pathlib import Path

SNAPSHOT_PATH = Path("backend/app/data/bee_snapshot.json")
DB_PATH = Path("backend/ev_infra.db")

async def enrich():
    print("Fetching Mumbai stations from upstream API...")
    async with httpx.AsyncClient(timeout=15.0) as client:
        r1 = await client.get(
            "https://ev-charging-stations-api.vercel.app/v1/stations",
            params={"state": "Maharashtra", "district": "Mumbai", "limit": 100, "page": 1, "location_quality": "ok"}
        )
        d1 = r1.json()
        total_pages = d1["meta"]["total_pages"]
        stations = list(d1["data"])
        print(f"Page 1 fetched {len(stations)} stations. Total pages: {total_pages}")

        tasks = [
            client.get(
                "https://ev-charging-stations-api.vercel.app/v1/stations",
                params={"state": "Maharashtra", "district": "Mumbai", "limit": 100, "page": p, "location_quality": "ok"}
            )
            for p in range(2, total_pages + 1)
        ]
        results = await asyncio.gather(*tasks)
        for r in results:
            if r.status_code == 200:
                stations.extend(r.json().get("data", []))
        print(f"Total Mumbai stations fetched: {len(stations)}")

        # Also fetch Mumbai Suburban if any
        r_sub = await client.get(
            "https://ev-charging-stations-api.vercel.app/v1/stations",
            params={"state": "Maharashtra", "district": "Mumbai Suburban", "limit": 100, "page": 1, "location_quality": "ok"}
        )
        if r_sub.status_code == 200:
            stations.extend(r_sub.json().get("data", []))

        with open(SNAPSHOT_PATH, "r", encoding="utf-8") as f:
            snap = json.load(f)

        existing_ids = {s["id"] for s in snap.get("stations", [])}
        new_stations = [s for s in stations if s["id"] not in existing_ids]
        snap["stations"].extend(new_stations)

        # Update cities_by_state for Maharashtra
        r_cities = await client.get("https://ev-charging-stations-api.vercel.app/v1/cities?state=Maharashtra")
        if r_cities.status_code == 200:
            snap.setdefault("cities_by_state", {})["Maharashtra"] = r_cities.json().get("data", [])

        # Update states list in snapshot
        for st_entry in snap.get("states", []):
            if st_entry.get("name") == "Maharashtra":
                st_entry["stations"] = sum(1 for s in snap["stations"] if s.get("state") == "Maharashtra")

        with open(SNAPSHOT_PATH, "w", encoding="utf-8") as f:
            json.dump(snap, f, indent=2, ensure_ascii=False)
        print(f"Added {len(new_stations)} stations to {SNAPSHOT_PATH}. Total snapshot stations: {len(snap['stations'])}")

    # Re-seed DB
    print("Re-seeding SQLite database...")
    from app.db.ingest import seed_database_if_empty
    # We can run the ingest script directly
    import subprocess
    subprocess.run(["backend/.venv/Scripts/python", "backend/scripts/init_db.py"], check=True)
    print("Done re-seeding!")

if __name__ == "__main__":
    asyncio.run(enrich())
