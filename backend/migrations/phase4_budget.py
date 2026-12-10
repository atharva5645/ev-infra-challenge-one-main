"""Add project budget tables without rewriting existing project or GIS data."""
import asyncio
from datetime import datetime, timezone

from sqlalchemy import insert, select

from app.db.models import BudgetScenario, CostAssumption, SiteBudgetPlan
from app.db.session import engine
from migrations.phase1_private_workspace import version_table

VERSION = "2026_12_phase4_budget"


async def migrate() -> None:
    async with engine.begin() as connection:
        await connection.run_sync(lambda sync: version_table.create(sync, checkfirst=True))
        for table in (CostAssumption.__table__, SiteBudgetPlan.__table__, BudgetScenario.__table__):
            await connection.run_sync(lambda sync, table=table: table.create(sync, checkfirst=True))
        recorded = await connection.execute(select(version_table.c.version).where(version_table.c.version == VERSION))
        if recorded.scalar_one_or_none() is None:
            await connection.execute(insert(version_table).values(version=VERSION, applied_at=datetime.now(timezone.utc)))


if __name__ == "__main__":
    asyncio.run(migrate())
