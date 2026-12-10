"""Store officer-defined city, corridor and custom planning polygons."""
import asyncio
from datetime import datetime, timezone

from sqlalchemy import inspect, insert, select, text

from app.db.session import engine
from migrations.phase1_private_workspace import version_table

VERSION = "2026_12_phase32_planning_boundaries"


async def migrate() -> None:
    async with engine.begin() as connection:
        await connection.run_sync(lambda sync: version_table.create(sync, checkfirst=True))
        columns = await connection.run_sync(lambda sync: {item["name"] for item in inspect(sync).get_columns("projects")})
        if "planning_boundary_geojson" not in columns:
            await connection.execute(text("ALTER TABLE projects ADD COLUMN planning_boundary_geojson JSON"))
        recorded = await connection.execute(select(version_table.c.version).where(version_table.c.version == VERSION))
        if recorded.scalar_one_or_none() is None:
            await connection.execute(insert(version_table).values(version=VERSION, applied_at=datetime.now(timezone.utc)))


if __name__ == "__main__":
    asyncio.run(migrate())
