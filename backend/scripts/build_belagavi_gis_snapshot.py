"""Clip downloaded OSM Overpass responses to the geoBoundaries Belagavi polygon.

Inputs are temporary Overpass JSON files; output retains source IDs, tags and
retrieval metadata. This script does not generate or alter coordinates.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

from shapely.geometry import Point, LineString, mapping, shape

DATA = Path(__file__).resolve().parent.parent / "app" / "data"
BOUNDARY = DATA / "belagavi_boundary.geojson"
POIS = DATA / "belagavi_pois.tmp.json"
ROADS = DATA / "belagavi_roads.tmp.json"
OUTPUT = DATA / "belagavi_osm_snapshot.json"


def main() -> None:
    boundary_file = json.loads(BOUNDARY.read_text(encoding="utf-8"))
    boundary = shape(boundary_file["features"][0]["geometry"])
    poi_response = json.loads(POIS.read_text(encoding="utf-8"))
    road_response = json.loads(ROADS.read_text(encoding="utf-8"))
    pois = []
    for item in poi_response["elements"]:
        center = item.get("center", item)
        lat, lon = center.get("lat"), center.get("lon")
        if lat is None or lon is None or not boundary.covers(Point(lon, lat)):
            continue
        tags = item.get("tags", {})
        pois.append({
            "osm_id": f"{item['type']}/{item['id']}", "latitude": lat, "longitude": lon,
            "name": tags.get("name"), "amenity": tags.get("amenity"),
            "shop": tags.get("shop"), "railway": tags.get("railway"),
            "highway": tags.get("highway"), "ref": tags.get("ref"),
        })
    roads = []
    for item in road_response["elements"]:
        points = [(point["lon"], point["lat"]) for point in item.get("geometry", [])]
        if len(points) < 2:
            continue
        clipped = LineString(points).intersection(boundary)
        if clipped.is_empty or clipped.length == 0:
            continue
        clipped = clipped.simplify(0.00015, preserve_topology=True)
        if clipped.is_empty or clipped.length == 0:
            continue
        tags = item.get("tags", {})
        roads.append({"osm_id": f"{item['type']}/{item['id']}", "highway": tags.get("highway"),
                      "name": tags.get("name"), "ref": tags.get("ref"), "geometry": mapping(clipped)})
    snapshot = {
        "metadata": {
            "source": "OpenStreetMap via Overpass API", "license": "ODbL",
            "api_url": "https://overpass-api.de/api/interpreter",
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "osm_data_timestamp": poi_response.get("osm3s", {}).get("timestamp_osm_base"),
            "road_osm_data_timestamp": road_response.get("osm3s", {}).get("timestamp_osm_base"),
            "query_bbox": [15.36799, 74.09015, 16.9572, 75.4673],
            "boundary_shape_id": boundary_file["metadata"]["shape_id"],
            "poi_coverage": "Selected transport, parking, fuel, retail, hospital and marketplace tags; clipped to district polygon.",
            "poi_coordinate_method": "OSM node coordinates or Overpass way/relation bounding-box centers; exact parcel and access require field verification.",
            "road_coverage": "OSM trunk and primary roads clipped to district polygon; secondary and local roads not included.",
            "poi_count": len(pois), "road_segment_count": len(roads),
        },
        "pois": pois, "roads": roads,
    }
    OUTPUT.write_text(json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Saved {len(pois)} POIs and {len(roads)} road segments to {OUTPUT}")


if __name__ == "__main__":
    main()
