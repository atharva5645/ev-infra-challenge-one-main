"""Additive POI snapshot and candidate provenance migration."""
import asyncio
from datetime import datetime, timezone

from sqlalchemy import inspect, insert, select, text

from app.db import models  # noqa: F401
from app.db.session import Base, engine
from migrations.phase1_private_workspace import version_table

VERSION = "2026_12_phase31_candidate_reliability"
COLUMNS = {
    "snapshot_id": "INTEGER",
    "source_retrieved_at": "VARCHAR(40)",
    "source_last_seen_at": "VARCHAR(40)",
    "is_active": "BOOLEAN NOT NULL DEFAULT 1",
}


async def migrate() -> None:
    async with engine.begin() as connection:
        await connection.run_sync(lambda sync: version_table.create(sync, checkfirst=True))
        await connection.run_sync(lambda sync: Base.metadata.tables["project_gis_poi_snapshots"].create(sync, checkfirst=True))
        existing = await connection.run_sync(lambda sync: {col["name"] for col in inspect(sync).get_columns("project_gis_candidates")})
        for name, definition in COLUMNS.items():
            if name not in existing:
                if name == "is_active" and connection.dialect.name == "postgresql":
                    definition = "BOOLEAN NOT NULL DEFAULT TRUE"
                await connection.execute(text(f"ALTER TABLE project_gis_candidates ADD COLUMN {name} {definition}"))
        recorded = await connection.execute(select(version_table.c.version).where(version_table.c.version == VERSION))
        if recorded.scalar_one_or_none() is None:
            await connection.execute(insert(version_table).values(version=VERSION, applied_at=datetime.now(timezone.utc)))


if __name__ == "__main__":
    asyncio.run(migrate())
