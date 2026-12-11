from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from app.services.gis_scoring import GAP_WEIGHTS, SITE_WEIGHTS, validate_weights

GeographyType = Literal["state", "district", "city", "highway_corridor", "custom"]
ProjectStatus = Literal["draft", "planning", "archived"]


class MapLayers(BaseModel):
    model_config = ConfigDict(extra="forbid")
    boundary: bool = True
    districts: bool = True
    chargers: bool = True
    borderChargers: bool = True
    gaps: bool = True
    roads: bool = False
    candidates: bool = True
    pois: bool = False


class MapPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    view_mode: Literal["2d", "3d"] = "2d"
    basemap: Literal["street", "satellite"] = "satellite"
    focus: Literal["project", "sites"] = "project"
    layers: MapLayers = Field(default_factory=MapLayers)


class AnalysisPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    resolution: Literal[5, 6, 7] = 6
    gap_weights: dict[str, float] = Field(default_factory=lambda: GAP_WEIGHTS.copy())
    site_weights: dict[str, float] = Field(default_factory=lambda: SITE_WEIGHTS.copy())

    @model_validator(mode="after")
    def check_weights(self):
        validate_weights(self.gap_weights, GAP_WEIGHTS)
        validate_weights(self.site_weights, SITE_WEIGHTS)
        return self


class ProjectSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    map: MapPreferences = Field(default_factory=MapPreferences)
    analysis: AnalysisPreferences = Field(default_factory=AnalysisPreferences)
    budget_weights: dict[str, float] = Field(default_factory=lambda: {
        "suitability": .4, "gap": .3, "demand": .2, "road": .1})

    @model_validator(mode="after")
    def check_budget_weights(self):
        expected = {"suitability", "gap", "demand", "road"}
        if set(self.budget_weights) != expected or any(not 0 <= value <= 1 for value in self.budget_weights.values()) or abs(sum(self.budget_weights.values()) - 1) > .001:
            raise ValueError("Portfolio benefit weights must contain four scores and total 100%.")
        return self


class ProjectSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1)
    settings: ProjectSettings


def project_settings(project) -> ProjectSettings:
    if project.settings:
        return ProjectSettings.model_validate(project.settings)
    defaults = ProjectSettings()
    if project.geography_type == "state":
        defaults.analysis.resolution = 5
    return defaults


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=3, max_length=200)
    geography_type: GeographyType
    state: str = Field(min_length=2, max_length=100)
    district: str | None = Field(default=None, max_length=120)
    geography_reference: str | None = Field(default=None, max_length=200)
    objective: str = Field(min_length=3, max_length=2000)
    target_year: int = Field(ge=2026, le=2100)
    budget_paise: int = Field(ge=150_000_000, le=10_000_000_000_000)

    @model_validator(mode="after")
    def require_region(self):
        if self.geography_type != "state" and not (self.district or self.geography_reference):
            raise ValueError("A district or region name is required for this geography type.")
        return self


class ProjectUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=3, max_length=200)
    geography_type: GeographyType | None = None
    state: str | None = Field(default=None, min_length=2, max_length=100)
    district: str | None = Field(default=None, max_length=120)
    geography_reference: str | None = Field(default=None, max_length=200)
    objective: str | None = Field(default=None, min_length=3, max_length=2000)
    target_year: int | None = Field(default=None, ge=2026, le=2100)
    budget_paise: int | None = Field(default=None, ge=150_000_000, le=10_000_000_000_000)
    status: ProjectStatus | None = None
    revision: int = Field(ge=1)

    @model_validator(mode="after")
    def prevent_null_required_fields(self):
        required = {"name", "geography_type", "state", "objective", "target_year", "budget_paise", "status"}
        if any(getattr(self, field) is None for field in required & self.model_fields_set):
            raise ValueError("Required project fields cannot be null.")
        return self


def project_dict(project, *, access: str) -> dict:
    return {
        "id": project.id, "project_code": project.project_code, "name": project.name,
        "geography_type": project.geography_type, "state": project.state,
        "district": project.district, "geography_reference": project.geography_reference,
        "planning_boundary_geojson": project.planning_boundary_geojson,
        "settings": project_settings(project).model_dump(),
        "objective": project.objective, "target_year": project.target_year,
        "budget_paise": project.budget_paise, "status": project.status,
        "owner_officer_id": project.owner_officer_id, "revision": project.revision,
        "created_at": project.created_at.isoformat(), "updated_at": project.updated_at.isoformat(),
        "access": access,
    }
