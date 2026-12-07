"""Source-traceable Indian state and district geometry for planning projects."""
import json
import re
from functools import lru_cache
from pathlib import Path

import h3
from shapely.geometry import MultiPolygon, Point, Polygon, shape
from shapely.geometry.base import BaseGeometry

from app.db.models import Project

DATA = Path(__file__).resolve().parent.parent / "data"
BOUNDARY_FILE = DATA / "belagavi_boundary.geojson"
OSM_FILE = DATA / "belagavi_osm_snapshot.json"
ADM1_FILE = DATA / "india_adm1_simplified.geojson"
ADM2_FILE = DATA / "india_adm2_simplified.geojson"
CROSSWALK_FILE = DATA / "india_admin_crosswalk.json"
STATE_ALIASES = {"andamanandnicobarislands": "andamanandnicobar",
                 "andamanandnicobar": "andamanandnicobar"}
DISTRICT_ALIASES = {
    ("karnataka", "belagavi"): "belgaum",
    ("karnataka", "bengaluru"): "bangalore",
    ("karnataka", "bengaluruurban"): "bangalore",
    ("karnataka", "banglore"): "bangalore",
    ("karnataka", "bengalururural"): "bangalorerural",
}


def _key(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.casefold().replace("&", "and"))


def _state_key(value: str) -> str:
    key = _key(value)
    return STATE_ALIASES.get(key, key)


@lru_cache(maxsize=1)
def _national_data() -> tuple[dict, dict, dict]:
    states = json.loads(ADM1_FILE.read_text(encoding="utf-8"))
    districts = json.loads(ADM2_FILE.read_text(encoding="utf-8"))
    crosswalk = json.loads(CROSSWALK_FILE.read_text(encoding="utf-8"))
    if len(crosswalk["assignments"]) != len(districts["features"]):
        raise ValueError("District-state crosswalk does not match the source polygons.")
    return states, districts, crosswalk


def available_geographies() -> list[dict]:
    states, _, crosswalk = _national_data()
    by_state: dict[str, list[str]] = {item["properties"]["shapeName"]: [] for item in states["features"]}
    for item in crosswalk["assignments"]:
        if item["district"] != "DATA NOT AVAILABLE":
            by_state[item["state"]].append(item["district"])
    return [{"name": name, "districts": sorted(districts)} for name, districts in sorted(by_state.items())]


def resolve_project_boundary(project: Project) -> tuple[dict, BaseGeometry]:
    states, districts, crosswalk = _national_data()
    state = next((item for item in states["features"]
                  if _state_key(item["properties"]["shapeName"]) == _state_key(project.state.strip())), None)
    if state is None:
        raise ValueError(f"No validated state polygon matches '{project.state}'. Choose a state from the GIS geography list.")
    if project.geography_type == "state":
        feature, level, year, license_name = state, "ADM1", 2011, "CC BY 2.5 IN"
    elif project.geography_type == "district":
        state_name = state["properties"]["shapeName"]
        wanted = DISTRICT_ALIASES.get((_state_key(state_name), _key(project.district or "")), _key(project.district or ""))
        assignment = next((item for item in crosswalk["assignments"]
                           if _state_key(item["state"]) == _state_key(state_name)
                           and _key(item["district"]) == wanted
                           and item["district"] != "DATA NOT AVAILABLE"), None)
        if assignment is None:
            raise ValueError(f"No validated district polygon matches '{project.district}' in {state_name}. Choose a district from the GIS geography list; newer districts may not exist in the 2021 source.")
        feature = next(item for item in districts["features"]
                       if item["properties"]["shapeID"] == assignment["shape_id"])
        level, year, license_name = "ADM2", 2021, "ODbL 1.0"
    else:
        raise ValueError("GIS boundary analysis supports state and district projects. City, corridor and custom polygons require a validated source.")
    geometry = shape(feature["geometry"])
    if geometry.is_empty or not geometry.is_valid or geometry.area <= 0:
        raise ValueError("Selected geoBoundaries geometry is invalid.")
    metadata = {
        "source": f"geoBoundaries gbOpen India {level}",
        "source_url": f"https://www.geoboundaries.org/api/current/gbOpen/IND/{level}/",
        "source_version": "gb80", "shape_id": feature["properties"]["shapeID"],
        "source_boundary_name": feature["properties"]["shapeName"],
        "boundary_year": str(year), "license": license_name,
        "geography_type": project.geography_type,
        "state": state["properties"]["shapeName"],
        "district": feature["properties"]["shapeName"] if level == "ADM2" else None,
        "status": "source_verified_geometry_not_field_surveyed",
    }
    return {"type": "FeatureCollection", "metadata": metadata, "features": [feature]}, geometry


def supported_project(project: Project) -> bool:
    try:
        resolve_project_boundary(project)
        return True
    except (ValueError, FileNotFoundError, KeyError):
        return False


@lru_cache(maxsize=1)
def load_boundary() -> tuple[dict, Polygon]:
    data = json.loads(BOUNDARY_FILE.read_text(encoding="utf-8"))
    feature = data["features"][0]
    geometry = shape(feature["geometry"])
    if not geometry.is_valid or geometry.is_empty or geometry.area <= 0:
        raise ValueError("Belagavi boundary geometry is invalid.")
    if feature["properties"].get("shapeID") != data["metadata"].get("shape_id"):
        raise ValueError("Belagavi boundary identity does not match its metadata.")
    return data, geometry


@lru_cache(maxsize=1)
def load_osm_snapshot() -> dict:
    data = json.loads(OSM_FILE.read_text(encoding="utf-8"))
    boundary, _ = load_boundary()
    if data["metadata"].get("boundary_shape_id") != boundary["metadata"]["shape_id"]:
        raise ValueError("OSM snapshot does not match the configured district boundary.")
    return data


def contains_point(boundary: BaseGeometry, latitude: float, longitude: float) -> bool:
    return boundary.covers(Point(longitude, latitude))


def clipped_h3_cells(boundary: BaseGeometry, resolution: int = 6) -> list[tuple[str, float, float, dict]]:
    """Polyfill by cell centre and clip each displayed hex to the real polygon."""
    from shapely.geometry import mapping

    cells = []
    cell_ids = set(h3.geo_to_cells(mapping(boundary), resolution))
    # Centre-based polyfill misses small districts and some island components
    # at the default resolution. Keep at least one clipped cell per component.
    parts = boundary.geoms if isinstance(boundary, MultiPolygon) else (boundary,)
    centers = [Point(lon, lat) for lat, lon in (h3.cell_to_latlng(cell_id) for cell_id in cell_ids)]
    for part in parts:
        if not any(part.covers(center) for center in centers):
            point = part.representative_point()
            cell_ids.add(h3.latlng_to_cell(point.y, point.x, resolution))
    if len(cell_ids) > 5000:
        raise ValueError("The selected resolution would create over 5,000 cells. Use a lower H3 resolution.")
    for cell_id in sorted(cell_ids):
        lat, lon = h3.cell_to_latlng(cell_id)
        ring = [(lng, latitude) for latitude, lng in h3.cell_to_boundary(cell_id)]
        clipped = Polygon(ring).intersection(boundary)
        if not clipped.is_empty and clipped.area > 0:
            if not contains_point(boundary, lat, lon):
                center = clipped.representative_point()
                lat, lon = center.y, center.x
            cells.append((cell_id, lat, lon, mapping(clipped)))
    return cells
