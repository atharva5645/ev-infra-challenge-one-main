from datetime import datetime, timezone
from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.types import JSON
from app.db.session import Base


class State(Base):
    __tablename__ = "states"

    state_code = Column(String(16), primary_key=True)
    state_name = Column(String(100), nullable=False, unique=True)
    stations_count = Column(Integer, default=0)
    chargers_count = Column(Integer, default=0)
    dc_stations_count = Column(Integer, default=0)


class District(Base):
    __tablename__ = "districts"

    district_code = Column(String(32), primary_key=True)
    state_code = Column(String(16), ForeignKey("states.state_code"), nullable=False)
    district_name = Column(String(120), nullable=False)
    station_count = Column(Integer, default=0)
    city_count = Column(Integer, default=0)

    __table_args__ = (UniqueConstraint("state_code", "district_name", name="uq_state_district"),)


class ChargerSourceRecord(Base):
    __tablename__ = "charger_source_records"

    source_record_id = Column(Integer, primary_key=True, autoincrement=True)
    source_name = Column(String(120), nullable=False)
    source_record_key = Column(String(160), nullable=False)
    station_name = Column(String(200), nullable=False)
    district_code = Column(String(32), ForeignKey("districts.district_code"), nullable=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    charger_type = Column(String(40), nullable=True)
    recorded_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    raw_attributes = Column(JSON, default=dict)

    __table_args__ = (UniqueConstraint("source_name", "source_record_key", name="uq_source_key"),)


class ChargerUnified(Base):
    __tablename__ = "chargers_unified"

    charger_id = Column(Integer, primary_key=True, autoincrement=True)
    source_id = Column(String(64), unique=True, nullable=True)  # e.g. evs_xxxx
    station_name = Column(String(200), nullable=False)
    district_code = Column(String(32), ForeignKey("districts.district_code"), nullable=True)
    state_name = Column(String(100), nullable=True)
    district_name = Column(String(120), nullable=True)
    city_name = Column(String(120), nullable=True)
    operator = Column(String(120), nullable=True)
    address = Column(Text, nullable=True)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    charger_type = Column(String(40), nullable=False)
    standards = Column(JSON, default=list)
    power_kw = Column(Float, nullable=True)
    total_chargers = Column(Integer, default=1)
    total_connectors = Column(Integer, default=1)
    vehicle_classes = Column(JSON, default=list)
    supported_vehicle_classes = Column(JSON, default=list)
    source_name = Column(String(120), nullable=False)
    source_record_id = Column(Integer, ForeignKey("charger_source_records.source_record_id"), nullable=True)
    confidence_score = Column(Float, nullable=False, default=0.90)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class EvRegistration(Base):
    __tablename__ = "ev_registrations"

    registration_id = Column(Integer, primary_key=True, autoincrement=True)
    state_code = Column(String(16), ForeignKey("states.state_code"), nullable=True)
    district_code = Column(String(32), ForeignKey("districts.district_code"), nullable=False)
    vehicle_class = Column(String(60), nullable=False)  # 'Two-wheeler', 'Three-wheeler', 'Four-wheeler', 'Bus'
    reporting_period = Column(Date, nullable=False)
    ev_count = Column(Integer, nullable=False)
    source_name = Column(String(120), nullable=False)

    __table_args__ = (UniqueConstraint("district_code", "vehicle_class", "reporting_period", name="uq_district_class_period"),)


class HexMetric(Base):
    __tablename__ = "hex_metrics"

    hex_metric_id = Column(Integer, primary_key=True, autoincrement=True)
    cell_id = Column(String(32), nullable=False)
    resolution = Column(Integer, default=7)
    state_name = Column(String(100), nullable=True)
    district_name = Column(String(120), nullable=True)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    reporting_period = Column(Date, nullable=False)
    ev_demand = Column(Integer, nullable=False, default=0)
    charger_count = Column(Integer, nullable=False, default=0)
    distance_to_nearest_charger_km = Column(Float, nullable=True)
    coverage = Column(Float, nullable=False, default=0.0)
    gap_score = Column(Float, nullable=False, default=0.0)

    __table_args__ = (UniqueConstraint("cell_id", "reporting_period", name="uq_cell_period"),)


class CandidateSite(Base):
    __tablename__ = "candidate_sites"

    candidate_site_id = Column(Integer, primary_key=True, autoincrement=True)
    site_name = Column(String(200), nullable=False)
    state_name = Column(String(100), nullable=True)
    district_code = Column(String(32), ForeignKey("districts.district_code"), nullable=True)
    district_name = Column(String(120), nullable=True)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    estimated_cost_inr = Column(Numeric(14, 2), nullable=False)
    suitability_score = Column(Float, nullable=False)
    origin_type = Column(String(60), default="planner")  # 'trip_dead_zone', 'spatial_hex_gap', 'planner'
    notes = Column(Text, nullable=True)


class Assumption(Base):
    __tablename__ = "assumptions"

    assumption_id = Column(Integer, primary_key=True, autoincrement=True)
    parameter_name = Column(String(120), nullable=False, unique=True)
    parameter_value = Column(Float, nullable=False)
    units = Column(String(60), nullable=False)
    description = Column(Text, nullable=False)
    source = Column(String(240), nullable=False)
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class OptimizerRun(Base):
    __tablename__ = "optimizer_runs"

    optimizer_run_id = Column(Integer, primary_key=True, autoincrement=True)
    run_name = Column(String(160), nullable=False)
    budget_inr = Column(Numeric(16, 2), nullable=False)
    objective = Column(String(240), nullable=False)
    recommended_sites = Column(JSON, default=list)
    estimated_new_chargers = Column(Integer, nullable=False)
    estimated_coverage_gain = Column(Float, nullable=False)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


# Private planning tables. Added by the additive Phase 1 migration.
class Officer(Base):
    __tablename__ = "officers"
    id = Column(Integer, primary_key=True, autoincrement=True)
    firebase_uid = Column(String(128), nullable=False, unique=True, index=True)
    email = Column(String(320), nullable=False)
    name = Column(String(200), nullable=False)
    organization = Column(String(200), nullable=True)
    designation = Column(String(200), nullable=True)
    role = Column(String(32), nullable=False, default="planning_officer")
    approval_status = Column(String(32), nullable=False, default="pending")
    is_active = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    approved_by = Column(Integer, ForeignKey("officers.id"), nullable=True)
    approved_at = Column(DateTime(timezone=True), nullable=True)


class Project(Base):
    __tablename__ = "projects"
    id = Column(Integer, primary_key=True, autoincrement=True)
    project_code = Column(String(40), nullable=False, unique=True, index=True)
    name = Column(String(200), nullable=False)
    geography_type = Column(String(32), nullable=False)
    state = Column(String(100), nullable=False)
    district = Column(String(120), nullable=True)
    geography_reference = Column(String(200), nullable=True)
    planning_boundary_geojson = Column(JSON, nullable=True)
    settings = Column(JSON, nullable=True)
    objective = Column(Text, nullable=False)
    target_year = Column(Integer, nullable=False)
    budget_paise = Column(BigInteger, nullable=False)
    status = Column(String(32), nullable=False, default="planning")
    owner_officer_id = Column(Integer, ForeignKey("officers.id"), nullable=False, index=True)
    revision = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class ProjectMember(Base):
    __tablename__ = "project_members"
    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    officer_id = Column(Integer, ForeignKey("officers.id"), nullable=False, index=True)
    project_role = Column(String(32), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    assigned_by = Column(Integer, ForeignKey("officers.id"), nullable=False)
    __table_args__ = (UniqueConstraint("project_id", "officer_id", name="uq_project_member"),)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id = Column(Integer, primary_key=True, autoincrement=True)
    actor_officer_id = Column(Integer, ForeignKey("officers.id"), nullable=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=True)
    event_type = Column(String(64), nullable=False)
    event_metadata = Column("metadata", JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


# Project-scoped aggregate registration datasets. These hold registration flow,
# never a derived active vehicle stock.
class VahanDataset(Base):
    __tablename__ = "vahan_datasets"
    id = Column(Integer, primary_key=True, autoincrement=True)
    dataset_id = Column(String(100), nullable=False, unique=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False, index=True)
    version_number = Column(Integer, nullable=False)
    source_name = Column(String(240), nullable=False)
    source_type = Column(String(40), nullable=False)
    verification_status = Column(String(40), nullable=False)
    data_type = Column(String(40), nullable=False, default="registration_flow")
    state = Column(String(100), nullable=False)
    district = Column(String(120), nullable=True)
    date_start = Column(String(7), nullable=False)
    date_end = Column(String(7), nullable=False)
    extraction_date = Column(Date, nullable=True)
    original_filename = Column(String(255), nullable=True)
    content_sha256 = Column(String(64), nullable=False)
    notes = Column(Text, nullable=True)
    quality_summary = Column(JSON, nullable=False, default=dict)
    created_by_officer_id = Column(Integer, ForeignKey("officers.id"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    __table_args__ = (
        UniqueConstraint("project_id", "version_number", name="uq_vahan_project_version"),
        UniqueConstraint("project_id", "content_sha256", name="uq_vahan_project_checksum"),
    )


class VahanRegistration(Base):
    __tablename__ = "vahan_registration_rows"
    id = Column(Integer, primary_key=True, autoincrement=True)
    dataset_id = Column(Integer, ForeignKey("vahan_datasets.id", ondelete="CASCADE"), nullable=False, index=True)
    state = Column(String(100), nullable=False)
    district = Column(String(120), nullable=False)
    rto = Column(String(80), nullable=True)
    year = Column(Integer, nullable=False)
    month = Column(Integer, nullable=False)
    vehicle_category = Column(String(40), nullable=False)
    original_vehicle_category = Column(String(120), nullable=False)
    fuel_type = Column(String(40), nullable=False)
    original_fuel_type = Column(String(120), nullable=False)
    registration_count = Column(Integer, nullable=False)
    category_unknown = Column(Integer, nullable=False, default=0)


class ProjectVahanSelection(Base):
    __tablename__ = "project_vahan_selections"
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    dataset_id = Column(Integer, ForeignKey("vahan_datasets.id"), nullable=False)
    selected_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    selected_by_officer_id = Column(Integer, ForeignKey("officers.id"), nullable=False)


class ProjectGisAnalysis(Base):
    __tablename__ = "project_gis_analyses"
    id = Column(Integer, primary_key=True, autoincrement=True)
    analysis_id = Column(String(100), nullable=False, unique=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False, index=True)
    version_number = Column(Integer, nullable=False)
    vahan_dataset_id = Column(String(100), nullable=True)
    boundary_shape_id = Column(String(100), nullable=False)
    boundary_source_version = Column(String(40), nullable=False)
    charger_snapshot_date = Column(String(20), nullable=False)
    osm_snapshot_at = Column(String(40), nullable=False)
    algorithm_version = Column(String(40), nullable=False)
    gap_weights = Column(JSON, nullable=False)
    site_weights = Column(JSON, nullable=False)
    boundary_geojson = Column(JSON, nullable=False)
    source_metadata = Column(JSON, nullable=False)
    summary = Column(JSON, nullable=False)
    created_by_officer_id = Column(Integer, ForeignKey("officers.id"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    __table_args__ = (UniqueConstraint("project_id", "version_number", name="uq_project_gis_version"),)


class ProjectGisCell(Base):
    __tablename__ = "project_gis_cells"
    id = Column(Integer, primary_key=True, autoincrement=True)
    analysis_id = Column(Integer, ForeignKey("project_gis_analyses.id", ondelete="CASCADE"), nullable=False, index=True)
    cell_id = Column(String(32), nullable=False)
    center_lat = Column(Float, nullable=False)
    center_lon = Column(Float, nullable=False)
    geometry = Column(JSON, nullable=False)
    existing_charger_count = Column(Integer, nullable=False)
    nearest_charger_distance_km = Column(Float, nullable=True)
    road_access_score = Column(Float, nullable=False)
    poi_activity_score = Column(Float, nullable=False)
    estimated_demand_score = Column(Float, nullable=False)
    coverage_gap_score = Column(Float, nullable=False)
    candidate_priority_score = Column(Float, nullable=False)
    __table_args__ = (UniqueConstraint("analysis_id", "cell_id", name="uq_gis_analysis_cell"),)


class ProjectGisCandidate(Base):
    __tablename__ = "project_gis_candidates"
    id = Column(Integer, primary_key=True, autoincrement=True)
    candidate_id = Column(String(100), nullable=False, unique=True)
    analysis_id = Column(Integer, ForeignKey("project_gis_analyses.id", ondelete="CASCADE"), nullable=False, index=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False, index=True)
    name = Column(String(240), nullable=False)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    source_type = Column(String(40), nullable=False)
    source_object_id = Column(String(80), nullable=True)
    snapshot_id = Column(Integer, nullable=True)
    source_retrieved_at = Column(String(40), nullable=True)
    source_last_seen_at = Column(String(40), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    poi_type = Column(String(60), nullable=False)
    road_access_score = Column(Float, nullable=False)
    activity_score = Column(Float, nullable=False)
    demand_score = Column(Float, nullable=False)
    coverage_gap_score = Column(Float, nullable=False)
    separation_score = Column(Float, nullable=False)
    suitability_score = Column(Float, nullable=False)
    nearest_charger_distance_km = Column(Float, nullable=True)
    recommendation_status = Column(String(32), nullable=False, default="recommended")
    verification_status = Column(String(40), nullable=False, default="field_verification_required")
    planning_notes = Column(Text, nullable=True)
    reasons = Column(JSON, nullable=False)
    pending_verification = Column(JSON, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    __table_args__ = (UniqueConstraint("analysis_id", "source_object_id", name="uq_gis_source_object"),)


class CostAssumption(Base):
    __tablename__ = "cost_assumptions"
    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    item_code = Column(String(80), nullable=False)
    category = Column(String(40), nullable=False)
    name = Column(String(160), nullable=False)
    unit = Column(String(40), nullable=False)
    unit_cost_paise = Column(BigInteger, nullable=False)
    source = Column(String(200), nullable=False)
    source_reference = Column(String(500), nullable=True)
    effective_date = Column(Date, nullable=True)
    verification_status = Column(String(40), nullable=False)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    __table_args__ = (UniqueConstraint("project_id", "version", "item_code", name="uq_cost_item_version"),)


class SiteBudgetPlan(Base):
    __tablename__ = "site_budget_plans"
    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    candidate_id = Column(String(100), nullable=False)
    charger_configuration = Column(JSON, nullable=False)
    cost_assumption_version = Column(Integer, nullable=False)
    estimate = Column(JSON, nullable=False)
    included = Column(Boolean, nullable=False, default=False)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    __table_args__ = (UniqueConstraint("project_id", "candidate_id", name="uq_site_budget_candidate"),)


class BudgetScenario(Base):
    __tablename__ = "budget_scenarios"
    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(160), nullable=False)
    budget_paise = Column(BigInteger, nullable=False)
    result = Column(JSON, nullable=False)
    created_by_officer_id = Column(Integer, ForeignKey("officers.id"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class PlanningReport(Base):
    __tablename__ = "planning_reports"
    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    version_number = Column(Integer, nullable=False)
    report_code = Column(String(40), nullable=False)
    project_revision = Column(Integer, nullable=False)
    vahan_dataset_id = Column(String(100), nullable=False)
    vahan_dataset_version = Column(Integer, nullable=False)
    gis_analysis_id = Column(String(100), nullable=False)
    gis_analysis_version = Column(Integer, nullable=False)
    budget_scenario_id = Column(Integer, ForeignKey("budget_scenarios.id"), nullable=False)
    cost_assumption_version = Column(Integer, nullable=False)
    generated_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    generated_by_officer_id = Column(Integer, ForeignKey("officers.id"), nullable=False)
    status = Column(String(16), nullable=False, default="draft")
    snapshot = Column(JSON, nullable=False)
    pdf_sha256 = Column(String(64), nullable=False)
    pdf_bytes = Column(LargeBinary, nullable=False)
    __table_args__ = (UniqueConstraint("project_id", "version_number", name="uq_project_report_version"),)


class ProjectGisPoiSnapshot(Base):
    __tablename__ = "project_gis_poi_snapshots"
    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    geography_reference = Column(String(100), nullable=False, index=True)
    source = Column(String(120), nullable=False)
    retrieved_at = Column(String(40), nullable=True)
    status = Column(String(20), nullable=False)
    query_hash = Column(String(64), nullable=False)
    feature_count = Column(Integer, nullable=False, default=0)
    payload = Column(JSON, nullable=True)
    source_version = Column(String(80), nullable=True)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
