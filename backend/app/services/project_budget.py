"""Project site costing and deterministic portfolio selection.

Default numbers are editable planning assumptions, not supplier or government prices.
Public and project optimization live in the existing budget_optimizer module.
"""
from decimal import Decimal, ROUND_HALF_UP

DEFAULT_ITEMS = [
    ("AC_7_4KW", "equipment", "AC 7.4 kW charger", "charger", 60000000),
    ("AC_22KW", "equipment", "AC 22 kW charger", "charger", 120000000),
    ("DC_30KW", "equipment", "DC 30 kW charger", "charger", 450000000),
    ("DC_60KW", "equipment", "DC 60 kW charger", "charger", 800000000),
    ("DC_120KW", "equipment", "DC 120 kW charger", "charger", 1500000000),
    ("CONTROL", "equipment", "Control equipment", "site", 10000000),
    ("ELECTRICAL", "electrical", "Connection, cabling, protection and panel allowance", "charger", 60000000),
    ("CIVIL", "civil", "Bay, foundation, canopy and signage allowance", "charger", 30000000),
    ("INSTALLATION", "installation", "Transport, installation, testing and commissioning", "charger", 20000000),
    ("SOFTWARE", "software", "Payment and software setup", "site", 10000000),
    ("OPEX_MAINTENANCE", "opex", "Annual maintenance allowance", "charger/year", 12000000),
    ("OPEX_CONNECTIVITY", "opex", "Annual software and connectivity allowance", "site/year", 6000000),
]


def estimate_site(chargers: list[dict], prices: dict[str, int], contingency_percent: Decimal,
                  land_cost_paise: int | None = None) -> dict:
    if not chargers or len(chargers) > 20:
        raise ValueError("Enter at least one charger configuration.")
    if not 0 <= contingency_percent <= 50:
        raise ValueError("Contingency must be between 0 and 50 percent.")
    count = 0
    equipment = 0
    lines = []
    for charger in chargers:
        code, quantity = charger["type"], charger["quantity"]
        if code not in prices or not code.startswith(("AC_", "DC_")) or not 1 <= quantity <= 100:
            raise ValueError("Unsupported charger type or quantity.")
        count += quantity
        equipment += prices[code] * quantity
        lines.append({"item_code": code, "category": "equipment", "quantity": quantity, "unit_cost_paise": prices[code],
                      "subtotal_paise": prices[code] * quantity})
    if count > 100:
        raise ValueError("A site may contain at most 100 chargers.")
    equipment += prices["CONTROL"]
    electrical = prices["ELECTRICAL"] * count
    civil = prices["CIVIL"] * count
    installation = prices["INSTALLATION"] * count
    software = prices["SOFTWARE"]
    for code, category, quantity in (("CONTROL", "equipment", 1), ("ELECTRICAL", "electrical", count),
                                     ("CIVIL", "civil", count), ("INSTALLATION", "installation", count),
                                     ("SOFTWARE", "software", 1)):
        lines.append({"item_code": code, "category": category, "quantity": quantity,
                      "unit_cost_paise": prices[code], "subtotal_paise": prices[code] * quantity})
    base = equipment + electrical + civil + installation + software + (land_cost_paise or 0)
    if base <= 0:
        raise ValueError("Site CAPEX must be positive; review the cost assumptions.")
    contingency = int((Decimal(base) * contingency_percent / 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return {
        "lines": lines, "charger_count": count, "equipment_cost_paise": equipment,
        "electrical_cost_paise": electrical, "civil_cost_paise": civil,
        "installation_cost_paise": installation, "software_cost_paise": software,
        "land_cost_paise": land_cost_paise, "land_included": land_cost_paise is not None,
        "contingency_percent": float(contingency_percent), "contingency_cost_paise": contingency,
        "total_capex_paise": base + contingency,
        "annual_opex_paise": prices["OPEX_MAINTENANCE"] * count + prices["OPEX_CONNECTIVITY"],
        "planning_confidence": "preliminary", "pending_verification": ["Grid feasibility", "Land availability", "Site survey"],
    }


def benefit(candidate: dict, weights: dict[str, float]) -> float:
    metrics = {"suitability": candidate["suitability_score"], "gap": candidate["coverage_gap_score"],
               "demand": candidate["demand_score"], "road": candidate["road_access_score"]}
    return round(sum(metrics[key] * weight for key, weight in weights.items()) / sum(weights.values()), 4)
