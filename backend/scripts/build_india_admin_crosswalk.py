"""Map geoBoundaries India ADM2 features to ADM1 states by polygon overlap.

The source ADM2 GeoJSON has no parent state field, so keep the assignment and
overlap ratio as a separately reviewable, reproducible data artifact.
"""
import json
from pathlib import Path

from shapely.geometry import shape
from shapely.strtree import STRtree

DATA = Path(__file__).resolve().parents[1] / "app" / "data"
ADM1 = DATA / "india_adm1_simplified.geojson"
ADM2 = DATA / "india_adm2_simplified.geojson"
OUTPUT = DATA / "india_admin_crosswalk.json"


def main() -> None:
    states = json.loads(ADM1.read_text(encoding="utf-8"))["features"]
    districts = json.loads(ADM2.read_text(encoding="utf-8"))["features"]
    state_shapes = [shape(item["geometry"]) for item in states]
    tree = STRtree(state_shapes)
    assignments = []
    for feature in districts:
        district = shape(feature["geometry"])
        choices = tree.query(district)
        scored = sorted(((district.intersection(state_shapes[int(index)]).area, int(index))
                         for index in choices), reverse=True)
        if not scored or scored[0][0] <= 0:
            raise ValueError(f"No state polygon overlaps {feature['properties']['shapeName']}")
        overlap, state_index = scored[0]
        override = feature["properties"]["shapeName"] == "Yanam"
        if override:
            # The two source vintages disagree at this Puducherry enclave.
            state_index = next(i for i, item in enumerate(states)
                               if item["properties"]["shapeName"] == "Puducherry")
            overlap = district.intersection(state_shapes[state_index]).area
        assignments.append({
            "shape_id": feature["properties"]["shapeID"],
            "district": feature["properties"]["shapeName"],
            "state": states[state_index]["properties"]["shapeName"],
            "state_shape_id": states[state_index]["properties"]["shapeID"],
            "overlap_ratio": round(overlap / district.area, 4),
            "state_assignment_override": "Yanam is a Puducherry enclave" if override else None,
        })
    data = {
        "metadata": {
            "method": "Maximum polygon-overlap area between geoBoundaries IND ADM2 and ADM1 simplified features",
            "adm1_source": "https://www.geoboundaries.org/api/current/gbOpen/IND/ADM1/",
            "adm1_boundary_id": "IND-ADM1-93758946",
            "adm1_source_year": 2011,
            "adm1_license": "CC BY 2.5 IN",
            "adm2_source": "https://www.geoboundaries.org/api/current/gbOpen/IND/ADM2/",
            "adm2_boundary_id": "IND-ADM2-76128533",
            "adm2_source_year": 2021,
            "adm2_license": "ODbL 1.0",
            "feature_count": len(assignments),
        },
        "assignments": assignments,
    }
    OUTPUT.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    low = [item for item in assignments if item["overlap_ratio"] < .9]
    print(f"Wrote {len(assignments)} district-state assignments; {len(low)} have <90% overlap")
    for item in low[:20]:
        print(item["state"], item["district"], item["overlap_ratio"])


if __name__ == "__main__":
    main()
