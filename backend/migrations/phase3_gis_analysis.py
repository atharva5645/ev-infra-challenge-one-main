"""Additive Phase 3 GIS analysis tables."""
import asyncio
from datetime import datetime, timezone

from sqlalchemy import insert, select

from app.db import models  # noqa: F401
from app.db.session import Base, engine
from migrations.phase1_private_workspace import version_table

VERSION = "2026_12_phase3_gis_analysis"
NEW_TABLES = ("project_gis_analyses", "project_gis_cells", "project_gis_candidates")


async def migrate() -> None:
    async with engine.begin() as connection:
        await connection.run_sync(lambda sync: version_table.create(sync, checkfirst=True))
        for name in NEW_TABLES:
            await connection.run_sync(lambda sync, table=Base.metadata.tables[name]: table.create(sync, checkfirst=True))
        recorded = await connection.execute(select(version_table.c.version).where(version_table.c.version == VERSION))
        if recorded.scalar_one_or_none() is None:
            await connection.execute(insert(version_table).values(version=VERSION, applied_at=datetime.now(timezone.utc)))


if __name__ == "__main__":
    asyncio.run(migrate())
