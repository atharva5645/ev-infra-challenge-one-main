"""Add immutable, project-scoped planning report snapshots and PDFs."""
import asyncio
from datetime import datetime, timezone

from sqlalchemy import insert, select

from app.db.models import PlanningReport
from app.db.session import engine
from migrations.phase1_private_workspace import version_table

VERSION = "2026_12_phase5_reports"


async def migrate() -> None:
    async with engine.begin() as connection:
        await connection.run_sync(lambda sync: version_table.create(sync, checkfirst=True))
        await connection.run_sync(lambda sync: PlanningReport.__table__.create(sync, checkfirst=True))
        recorded = await connection.execute(select(version_table.c.version).where(version_table.c.version == VERSION))
        if recorded.scalar_one_or_none() is None:
            await connection.execute(insert(version_table).values(version=VERSION, applied_at=datetime.now(timezone.utc)))


if __name__ == "__main__":
    asyncio.run(migrate())
