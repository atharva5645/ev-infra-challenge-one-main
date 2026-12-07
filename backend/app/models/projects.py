from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

GeographyType = Literal["state", "district", "city", "highway_corridor", "custom"]
ProjectStatus = Literal["draft", "planning", "archived"]


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=3, max_length=200)
    geography_type: GeographyType
    state: str = Field(min_length=2, max_length=100)
    district: str | None = Field(default=None, max_length=120)
    geography_reference: str | None = Field(default=None, max_length=200)
    objective: str = Field(min_length=3, max_length=2000)
    target_year: int = Field(ge=2026, le=2100)
    budget_paise: int = Field(ge=0, le=10_000_000_000_000)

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
    budget_paise: int | None = Field(default=None, ge=0, le=10_000_000_000_000)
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
        "objective": project.objective, "target_year": project.target_year,
        "budget_paise": project.budget_paise, "status": project.status,
        "owner_officer_id": project.owner_officer_id, "revision": project.revision,
        "created_at": project.created_at.isoformat(), "updated_at": project.updated_at.isoformat(),
        "access": access,
    }
