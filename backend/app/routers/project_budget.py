"""Officer budget planning over saved, active GIS candidates."""
from datetime import date, datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuditEvent, BudgetScenario, CostAssumption, Officer, Project, ProjectGisAnalysis, ProjectGisCandidate, SiteBudgetPlan
from app.db.session import get_db
from app.models.projects import project_settings
from app.security.auth import approved_officer
from app.security.projects import accessible_project
from app.services.project_budget import DEFAULT_ITEMS, benefit, estimate_site
from app.services.budget_optimizer import optimize_portfolio

router = APIRouter(prefix="/api/v1/projects/{project_id}/budget", tags=["project budget"])


class ChargerLine(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: str = Field(max_length=80)
    quantity: int = Field(ge=1, le=100)


class SiteInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    chargers: list[ChargerLine] = Field(min_length=1, max_length=20)
    contingency_percent: Decimal = Field(default=Decimal("10"), ge=0, le=50)
    land_cost_paise: int | None = Field(default=None, ge=0, le=10_000_000_000_000)


class PlanUpdate(SiteInput):
    included: bool = False


class AssumptionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_code: str
    unit_cost_paise: int = Field(ge=0, le=10_000_000_000_000)
    source: str = Field(min_length=2, max_length=200)
    source_reference: str | None = Field(default=None, max_length=500)
    verification_status: str = Field(pattern="^(verified|supplier_quote|government_reference|planning_assumption|unverified)$")
    notes: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def require_reference_for_sourced_price(self):
        if self.verification_status in {"verified", "supplier_quote", "government_reference"} and not self.source_reference:
            raise ValueError("Provide a source reference before marking this cost as sourced or verified.")
        return self


class OptimizeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    budget_paise: int | None = Field(default=None, ge=0, le=10_000_000_000_000)


class ScenarioInput(OptimizeInput):
    name: str = Field(min_length=2, max_length=160)


def item_dict(row: CostAssumption) -> dict:
    return {"item_code": row.item_code, "category": row.category, "name": row.name, "unit": row.unit,
            "unit_cost_paise": row.unit_cost_paise, "source": row.source,
            "source_reference": row.source_reference, "effective_date": row.effective_date.isoformat() if row.effective_date else None,
            "verification_status": row.verification_status, "notes": row.notes, "version": row.version,
            "updated_at": row.created_at.isoformat()}


async def assumptions(db: AsyncSession, project_id: int) -> tuple[int, list[CostAssumption]]:
    latest = (await db.execute(select(func.max(CostAssumption.version)).where(CostAssumption.project_id == project_id))).scalar() or 0
    if not latest:
        for code, category, name, unit, price in DEFAULT_ITEMS:
            db.add(CostAssumption(project_id=project_id, version=1, item_code=code, category=category,
                                  name=name, unit=unit, unit_cost_paise=price, source="Editable demonstration planning assumption",
                                  verification_status="planning_assumption", effective_date=date.today(),
                                  notes="Illustrative allowance; replace with traceable local price or quotation before decisions."))
        await db.flush()
        latest = 1
    rows = (await db.execute(select(CostAssumption).where(CostAssumption.project_id == project_id,
                                                            CostAssumption.version == latest).order_by(CostAssumption.id))).scalars().all()
    return latest, list(rows)


async def planning_candidates(db: AsyncSession, project_id: int) -> list[ProjectGisCandidate]:
    analysis = (await db.execute(select(ProjectGisAnalysis).where(ProjectGisAnalysis.project_id == project_id)
                                 .order_by(ProjectGisAnalysis.version_number.desc()).limit(1))).scalar_one_or_none()
    if not analysis:
        return []
    return list((await db.execute(select(ProjectGisCandidate).where(
        ProjectGisCandidate.project_id == project_id, ProjectGisCandidate.analysis_id == analysis.id,
        ProjectGisCandidate.is_active.is_(True),
        or_(ProjectGisCandidate.recommendation_status == "shortlisted",
            ProjectGisCandidate.source_type == "officer_manual"))
        .order_by(ProjectGisCandidate.suitability_score.desc()))).scalars().all())


def site_dict(candidate: ProjectGisCandidate, plan: SiteBudgetPlan | None, weights: dict[str, float]) -> dict:
    return {"candidate_id": candidate.candidate_id, "name": candidate.name, "latitude": candidate.latitude,
            "longitude": candidate.longitude, "suitability_score": candidate.suitability_score,
            "coverage_gap_score": candidate.coverage_gap_score, "demand_score": candidate.demand_score,
            "road_access_score": candidate.road_access_score, "verification_status": candidate.verification_status,
            "source_type": candidate.source_type, "benefit_score": benefit(candidate.__dict__, weights),
            "plan": None if not plan else {"chargers": plan.charger_configuration["chargers"],
              "contingency_percent": plan.charger_configuration["contingency_percent"],
              "land_cost_paise": plan.charger_configuration["land_cost_paise"],
              "assumption_version": plan.cost_assumption_version, "estimate": plan.estimate, "included": plan.included}}


async def budget_data(db: AsyncSession, project_id: int, budget_paise: int) -> dict:
    project = await db.get(Project, project_id)
    weights = project_settings(project).budget_weights
    candidates = await planning_candidates(db, project_id)
    plans = (await db.execute(select(SiteBudgetPlan).where(SiteBudgetPlan.project_id == project_id))).scalars().all()
    by_id = {plan.candidate_id: plan for plan in plans}
    sites = [site_dict(candidate, by_id.get(candidate.candidate_id), weights) for candidate in candidates]
    selected = [site for site in sites if site["plan"] and site["plan"]["included"]]
    capex = sum(site["plan"]["estimate"]["total_capex_paise"] for site in selected)
    opex = sum(site["plan"]["estimate"]["annual_opex_paise"] for site in selected)
    return {"budget_paise": budget_paise, "sites": sites, "shortlisted_site_count": len(sites),
            "funded_site_count": len(selected), "selected_capex_paise": capex,
            "annual_opex_paise": opex, "budget_remaining_paise": budget_paise - capex,
            "budget_exceeded_paise": max(0, capex - budget_paise),
            "unconfigured_site_count": sum(site["plan"] is None for site in sites),
            "weights": weights}


async def candidate_or_404(db: AsyncSession, project_id: int, candidate_id: str) -> ProjectGisCandidate:
    candidates = await planning_candidates(db, project_id)
    match = next((candidate for candidate in candidates if candidate.candidate_id == candidate_id), None)
    if not match:
        raise HTTPException(404, "Active shortlisted site not found in the latest GIS analysis.")
    return match


def calculate(payload: SiteInput, rows: list[CostAssumption]) -> dict:
    try:
        return estimate_site([line.model_dump() for line in payload.chargers],
                             {row.item_code: row.unit_cost_paise for row in rows},
                             payload.contingency_percent, payload.land_cost_paise)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("")
async def get_budget(project_id: int, officer: Officer = Depends(approved_officer), db: AsyncSession = Depends(get_db)):
    project = await accessible_project(db, project_id, officer)
    return {"success": True, "data": await budget_data(db, project_id, project.budget_paise)}


@router.get("/assumptions")
async def get_assumptions(project_id: int, officer: Officer = Depends(approved_officer), db: AsyncSession = Depends(get_db)):
    await accessible_project(db, project_id, officer)
    version, rows = await assumptions(db, project_id)
    await db.commit()
    return {"success": True, "data": {"version": version, "items": [item_dict(row) for row in rows]}}


@router.patch("/assumptions")
async def edit_assumption(project_id: int, payload: AssumptionUpdate, officer: Officer = Depends(approved_officer),
                          db: AsyncSession = Depends(get_db)):
    await accessible_project(db, project_id, officer, edit=True)
    version, rows = await assumptions(db, project_id)
    if payload.item_code not in {row.item_code for row in rows}:
        raise HTTPException(404, "Cost item not found.")
    changes = payload.model_dump(exclude={"item_code"})
    for row in rows:
        data = {column.name: getattr(row, column.name) for column in CostAssumption.__table__.columns
                if column.name not in {"id", "version", "created_at"}}
        if row.item_code == payload.item_code:
            data.update(changes)
            data["effective_date"] = date.today()
        db.add(CostAssumption(**data, version=version + 1))
    db.add(AuditEvent(actor_officer_id=officer.id, project_id=project_id, event_type="COST_ASSUMPTIONS_VERSIONED",
                      event_metadata={"version": version + 1, "item_code": payload.item_code}))
    await db.commit()
    return {"success": True, "data": {"version": version + 1}}


@router.post("/sites/{candidate_id}/estimate")
async def estimate_candidate(project_id: int, candidate_id: str, payload: SiteInput,
                             officer: Officer = Depends(approved_officer), db: AsyncSession = Depends(get_db)):
    await accessible_project(db, project_id, officer)
    await candidate_or_404(db, project_id, candidate_id)
    version, rows = await assumptions(db, project_id)
    result = calculate(payload, rows)
    await db.commit()
    return {"success": True, "data": {"assumption_version": version, **result}}


@router.patch("/sites/{candidate_id}")
async def save_site(project_id: int, candidate_id: str, payload: PlanUpdate,
                    officer: Officer = Depends(approved_officer), db: AsyncSession = Depends(get_db)):
    await accessible_project(db, project_id, officer, edit=True)
    await candidate_or_404(db, project_id, candidate_id)
    version, rows = await assumptions(db, project_id)
    result = calculate(payload, rows)
    plan = (await db.execute(select(SiteBudgetPlan).where(SiteBudgetPlan.project_id == project_id,
                     SiteBudgetPlan.candidate_id == candidate_id))).scalar_one_or_none()
    if plan is None:
        plan = SiteBudgetPlan(project_id=project_id, candidate_id=candidate_id)
        db.add(plan)
    plan.charger_configuration = {"chargers": [line.model_dump() for line in payload.chargers],
                                  "contingency_percent": float(payload.contingency_percent),
                                  "land_cost_paise": payload.land_cost_paise}
    plan.cost_assumption_version = version
    plan.estimate = result
    plan.included = payload.included
    plan.updated_at = datetime.now(timezone.utc)
    db.add(AuditEvent(actor_officer_id=officer.id, project_id=project_id, event_type="SITE_BUDGET_SAVED",
                      event_metadata={"candidate_id": candidate_id, "assumption_version": version}))
    await db.commit()
    return {"success": True, "data": await budget_data(db, project_id, (await accessible_project(db, project_id, officer)).budget_paise)}


@router.patch("/sites/{candidate_id}/selection")
async def select_site(project_id: int, candidate_id: str, included: bool,
                      officer: Officer = Depends(approved_officer), db: AsyncSession = Depends(get_db)):
    project = await accessible_project(db, project_id, officer, edit=True)
    await candidate_or_404(db, project_id, candidate_id)
    plan = (await db.execute(select(SiteBudgetPlan).where(SiteBudgetPlan.project_id == project_id,
                     SiteBudgetPlan.candidate_id == candidate_id))).scalar_one_or_none()
    if plan is None:
        raise HTTPException(409, "Configure and save the site's estimate first.")
    plan.included = included
    plan.updated_at = datetime.now(timezone.utc)
    await db.commit()
    return {"success": True, "data": await budget_data(db, project_id, project.budget_paise)}


async def optimized(db: AsyncSession, project_id: int, budget_paise: int) -> dict:
    data = await budget_data(db, project_id, budget_paise)
    ready = [{**site, "estimate": site["plan"]["estimate"]} for site in data["sites"] if site["plan"]]
    return {**optimize_portfolio(ready, budget_paise, data["weights"]), "weights": data["weights"],
            "unconfigured_site_count": data["unconfigured_site_count"]}


@router.post("/optimize")
async def optimize(project_id: int, payload: OptimizeInput, officer: Officer = Depends(approved_officer),
                   db: AsyncSession = Depends(get_db)):
    project = await accessible_project(db, project_id, officer)
    return {"success": True, "data": await optimized(db, project_id, payload.budget_paise if payload.budget_paise is not None else project.budget_paise)}


@router.get("/scenarios")
async def scenarios(project_id: int, officer: Officer = Depends(approved_officer), db: AsyncSession = Depends(get_db)):
    await accessible_project(db, project_id, officer)
    rows = (await db.execute(select(BudgetScenario).where(BudgetScenario.project_id == project_id)
                             .order_by(BudgetScenario.created_at.desc()))).scalars().all()
    return {"success": True, "data": [{"id": row.id, "name": row.name, "budget_paise": row.budget_paise,
        "result": row.result, "created_at": row.created_at.isoformat()} for row in rows]}


@router.post("/scenarios", status_code=201)
async def save_scenario(project_id: int, payload: ScenarioInput, officer: Officer = Depends(approved_officer),
                        db: AsyncSession = Depends(get_db)):
    project = await accessible_project(db, project_id, officer, edit=True)
    budget = payload.budget_paise if payload.budget_paise is not None else project.budget_paise
    result = await optimized(db, project_id, budget)
    row = BudgetScenario(project_id=project_id, name=payload.name.strip(), budget_paise=budget,
                         result=result, created_by_officer_id=officer.id)
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return {"success": True, "data": {"id": row.id, "name": row.name, "budget_paise": budget,
                                      "result": result, "created_at": row.created_at.isoformat()}}
