"""Additive Phase 2 aggregate-registration tables; no existing data is changed."""
import asyncio
from datetime import datetime, timezone

from sqlalchemy import insert, select

from app.db import models  # noqa: F401 - registers tables
from app.db.session import Base, engine
from migrations.phase1_private_workspace import version_table

VERSION = "2026_12_phase2_vahan_data"
NEW_TABLES = ("vahan_datasets", "vahan_registration_rows", "project_vahan_selections")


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
