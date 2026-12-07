"""Additive, versioned Phase 1 migration. Run: python -m migrations.phase1_private_workspace."""
import asyncio
from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, MetaData, String, Table, insert, select

from app.db import models  # noqa: F401 - registers models on Base.metadata
from app.db.session import Base, engine

version_table = Table(
    "schema_migrations", MetaData(),
    Column("version", String(80), primary_key=True),
    Column("applied_at", DateTime(timezone=True), nullable=False),
)
VERSION = "2026_12_phase1_private_workspace"
NEW_TABLES = ("officers", "projects", "project_members", "audit_events")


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
