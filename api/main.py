"""Eggnest API - Main FastAPI application."""

import json
import logging
import math

from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Query,
    Request,
    routing,
)
from fastapi.concurrency import run_in_threadpool
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from pydantic import ValidationError

from eggnest.comparison_jobs import (
    NOT_STARTED,
    ComparisonJobManager,
    ComparisonLimitReached,
    ComparisonNotStarted,
)
from eggnest.comparisons import (
    ALLOCATION_COMPARISON,
    SS_TIMING_COMPARISON,
    STATE_COMPARISON,
    ComparisonNotPossible,
    OptionComparison,
    compare_historical_cohorts,
    compare_withdrawal_strategies,
)
from eggnest.config import get_settings
from eggnest.core.schemas import EngineJobStatus, EngineResult, EngineScenario
from eggnest.household import (
    HouseholdCalculator,
    compare_earnings_grid,
    validate_household_payload,
)
from eggnest.job_store import StoreUnavailable, is_job_id
from eggnest.models import (
    AllocationComparisonResult,
    AllocationInput,
    AnnuityComparison,
    AnnuityComparisonResult,
    ComparisonJobStatus,
    EarningsGridComparisonResult,
    EarningsGridInput,
    HistoricalCohortComparisonInput,
    HistoricalCohortComparisonResult,
    HouseholdInput,
    HouseholdResult,
    HouseholdValidationResult,
    LifeEventComparison,
    LifeEventComparisonInput,
    MortalityRates,
    ProgramSpec,
    SavedSimulation,
    SimulationInput,
    SimulationJobStatus,
    SimulationResult,
    SSTimingComparisonResult,
    SSTimingInput,
    StateComparisonInput,
    StateComparisonResult,
    WithdrawalStrategyComparisonInput,
    WithdrawalStrategyComparisonResult,
)
from eggnest.models_uk import UKSimulationInput
from eggnest.mortality import calculate_survival_curve, interpolate_mortality_rate
from eggnest.programs import list_programs
from eggnest.simulation import MonteCarloSimulator, compare_to_annuity
from eggnest.simulation_jobs import CoreJobManager, SimulationJobManager
from eggnest.supabase_client import (
    delete_simulation,
    get_user_simulations,
    save_simulation,
    verify_jwt,
)

logger = logging.getLogger(__name__)

app = FastAPI(
    title="Eggnest API",
    description="""
Monte Carlo financial planning simulation API with real tax calculations.

## Features
- **Retirement Simulation**: Run 10,000+ Monte Carlo simulations with mortality-adjusted outcomes
- **Real Tax Calculations**: Federal and state taxes via PolicyEngine-US
- **Social Security Timing**: Compare claiming strategies from age 62-70
- **Asset Allocation**: Compare stock/bond mixes under shared assumptions
- **State Comparison**: Compare tax impact across different states
- **Life Event Analysis**: See how major life changes affect your taxes

## Quick Start
```python
import httpx

response = httpx.post("https://api.eggnest.co/simulate", json={
    "initial_capital": 500000,
    "annual_spending": 40000,
    "current_age": 65,
    "state": "CA"
})
result = response.json()
print(f"Success rate: {result['success_rate']:.1%}")
```
""",
    version="0.1.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

settings = get_settings()
simulation_jobs = SimulationJobManager(
    max_workers=settings.simulation_job_workers,
    ttl_seconds=settings.simulation_job_ttl_seconds,
    max_records=settings.simulation_job_max_records,
)
core_jobs = CoreJobManager(
    max_workers=settings.simulation_job_workers,
    ttl_seconds=settings.simulation_job_ttl_seconds,
    max_records=settings.simulation_job_max_records,
)

comparison_jobs = ComparisonJobManager(
    max_workers=settings.simulation_job_workers,
    ttl_seconds=settings.simulation_job_ttl_seconds,
    max_option_records=settings.comparison_option_max_records,
    max_active_per_caller=settings.comparison_max_active_per_caller,
    max_active_options=settings.comparison_max_active_options,
)


def configure_job_snapshot_store(snapshot_store) -> None:
    """Attach a shared job status store for multi-container deployments."""
    simulation_jobs.set_snapshot_store(snapshot_store, prefix="simulation:")
    core_jobs.set_snapshot_store(snapshot_store, prefix="core:")
    comparison_jobs.set_snapshot_store(snapshot_store)


def configure_job_external_runners(
    simulation_runner=None,
    core_runner=None,
    comparison_runner=None,
) -> None:
    """Attach external execution runners for serverless deployments."""
    simulation_jobs.set_external_runner(simulation_runner)
    core_jobs.set_external_runner(core_runner)
    comparison_jobs.set_external_runner(comparison_runner)


def _sweep_jobs() -> None:
    """Delete expired jobs of every kind.

    Each of the three managers does so at most once a minute in this
    container, however often it is asked.
    """
    for jobs in (simulation_jobs, core_jobs, comparison_jobs):
        try:
            jobs.sweep()
        except Exception:
            # Tidying up must not fail the request that happened to trigger it.
            logger.exception("Sweeping expired jobs failed")


def _try_again(message: str) -> HTTPException:
    """The answer when the job store fails."""
    return HTTPException(status_code=503, detail=message, headers={"Retry-After": "5"})


class JobRoute(routing.APIRoute):
    """A job address: any request to it also deletes expired jobs.

    This runs before the request is read, so requests that are then refused
    sweep too.

    A store that is down gives a 503 at every one of them: never a 404, which
    would say that the job is gone.
    """

    def get_route_handler(self):
        handle = super().get_route_handler()

        async def sweep_then_handle(request: Request):
            await run_in_threadpool(_sweep_jobs)
            try:
                return await handle(request)
            except StoreUnavailable as exc:
                logger.exception("The job store failed")
                raise _try_again(
                    NOT_STARTED
                    if request.method == "POST"
                    else "We can't check on this job right now. It may still be "
                    "running. Please try again."
                ) from exc

        return sweep_then_handle


job_routes = APIRouter(route_class=JobRoute)


def _get_job(jobs, job_id: str, name: str):
    """The job with this id, or a 404.

    Every address that takes a job id must use this: the id becomes part of a
    key in the store.
    """
    job = jobs.get(job_id) if is_job_id(job_id) else None
    if job is None:
        raise HTTPException(status_code=404, detail=f"{name} not found")
    return job


# CORS. The regex admits localhost (dev) and this project's Vercel preview
# deployments only — not arbitrary *.vercel.app origins, which anyone can
# create.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_origin_regex=r"^(http://localhost:\d+|https://eggnest[\w-]*\.vercel\.app)$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _cap_comparison_simulations(params):
    """Bound per-run paths for comparison endpoints that fan out N runs."""
    cap = settings.comparison_max_simulations
    if params.n_simulations <= cap:
        return params
    return params.model_copy(update={"n_simulations": cap})


def _cap_comparison(params):
    return params.model_copy(
        update={"base_input": _cap_comparison_simulations(params.base_input)}
    )


def _run_comparison(comparison: OptionComparison, params):
    """Run every option in this request, one after another."""
    params = _cap_comparison(params)
    try:
        options = comparison.options(params)
    except ComparisonNotPossible as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    rows = [
        comparison.row(params, option, MonteCarloSimulator(option_params).run())
        for option, option_params in options
    ]
    return comparison.combine(params, rows)


def _submit_comparison(comparison: OptionComparison, params, request: Request):
    """Start a background comparison, or refuse with a message to show."""
    caller = request.client.host if request.client else "unknown"
    try:
        return comparison_jobs.submit(comparison, _cap_comparison(params), caller)
    except ComparisonLimitReached as exc:
        raise HTTPException(
            status_code=429, detail=str(exc), headers={"Retry-After": "60"}
        ) from exc
    except ComparisonNotStarted as exc:
        logger.exception("Starting a comparison failed")
        raise _try_again(str(exc)) from exc
    except ComparisonNotPossible as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=_first_message(exc)) from exc


def _first_message(exc: ValueError) -> str:
    """One readable sentence from a validation error."""
    if isinstance(exc, ValidationError):
        return exc.errors()[0]["msg"]
    return str(exc)


async def get_current_user(authorization: str | None = Header(None)) -> dict | None:
    """Extract and verify user from Authorization header."""
    if not authorization:
        return None
    if not authorization.startswith("Bearer "):
        return None
    token = authorization.replace("Bearer ", "")
    return await verify_jwt(token)


async def require_user(
    user: dict | None = Depends(get_current_user),  # noqa: B008
) -> dict:
    """Require authenticated user."""
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user


@app.get("/")
def root():
    """Health check endpoint."""
    return {
        "status": "ok",
        "service": "eggnest-api",
        "version": "0.1.0",
        "docs": "/docs",
        "redoc": "/redoc",
    }


@app.get("/health")
def health():
    """Render health check endpoint."""
    return {"status": "healthy"}


@app.post("/simulate", response_model=SimulationResult)
def run_simulation(params: SimulationInput):
    """
    Run a Monte Carlo retirement simulation.

    Returns probability distributions of portfolio outcomes.
    """
    # Validate n_simulations
    if params.n_simulations > settings.max_n_simulations:
        raise HTTPException(
            status_code=400,
            detail=f"n_simulations cannot exceed {settings.max_n_simulations}",
        )

    from eggnest.core.us_retirement import (
        extract_us_simulation_result,
        run_us_retirement,
    )

    core_result = run_us_retirement(params)
    return extract_us_simulation_result(core_result)


@app.post("/simulate/stream")
async def run_simulation_stream(params: SimulationInput):
    """
    Run a Monte Carlo simulation with progress streaming via SSE.

    Sends progress events as JSON, then final result.
    """
    if params.n_simulations > settings.max_n_simulations:
        raise HTTPException(
            status_code=400,
            detail=f"n_simulations cannot exceed {settings.max_n_simulations}",
        )

    def generate():
        simulator = MonteCarloSimulator(params)
        for event in simulator.run_with_progress():
            yield f"data: {json.dumps(event)}\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        },
    )


@job_routes.post("/simulate/jobs", response_model=SimulationJobStatus, status_code=202)
def create_simulation_job(params: SimulationInput):
    """
    Start a simulation in the background and return a pollable job status.

    This is easier for browsers, CLIs, and AI agents to resume than a single
    long-lived HTTP stream. The job and its result are gone one hour after this
    request.
    """
    if params.n_simulations > settings.max_n_simulations:
        raise HTTPException(
            status_code=400,
            detail=f"n_simulations cannot exceed {settings.max_n_simulations}",
        )

    return simulation_jobs.submit(params)


@job_routes.get("/simulate/jobs/{job_id}", response_model=SimulationJobStatus)
def get_simulation_job(job_id: str):
    """Get the latest status or final result for a background simulation."""
    return _get_job(simulation_jobs, job_id, "Simulation job")


@app.get("/mortality/{gender}", response_model=MortalityRates)
def get_mortality(
    gender: str,
    start_age: int = Query(default=65, ge=0, le=119),
    end_age: int = Query(default=100, ge=0, le=119),
):
    """
    Get mortality rates and survival curve for a given gender.

    Returns annual mortality rates and cumulative survival probability.
    """
    if gender not in ["male", "female"]:
        raise HTTPException(status_code=400, detail="Gender must be 'male' or 'female'")
    if end_age < start_age:
        raise HTTPException(
            status_code=400, detail="end_age must be at least start_age"
        )

    ages = list(range(start_age, end_age + 1))
    rates = [interpolate_mortality_rate(age, gender) for age in ages]
    survival = calculate_survival_curve(start_age, end_age, gender)

    return MortalityRates(ages=ages, rates=rates, survival_curve=survival)


@app.post("/compare-annuity", response_model=AnnuityComparisonResult)
def compare_annuity_endpoint(comparison: AnnuityComparison):
    """
    Compare a simulation to an annuity option.

    Returns comparison metrics and a factual summary.
    """
    simulator = MonteCarloSimulator(comparison.simulation_input)
    sim_result = simulator.run()

    n_years = (
        comparison.simulation_input.max_age - comparison.simulation_input.current_age
    )
    annuity_comparison = compare_to_annuity(
        simulation_result=sim_result,
        annuity_monthly_payment=comparison.annuity_monthly_payment,
        annuity_guarantee_years=comparison.annuity_guarantee_years,
        n_years=n_years,
        total_withdrawn=simulator._total_withdrawn,
        total_taxes=simulator._total_taxes,
    )

    return AnnuityComparisonResult(
        simulation_result=sim_result,
        annuity_total_guaranteed=annuity_comparison["annuity_total_guaranteed"],
        probability_simulation_beats_annuity=annuity_comparison[
            "probability_simulation_beats_annuity"
        ],
        simulation_median_total_income=annuity_comparison[
            "simulation_median_total_income"
        ],
        comparison_summary=annuity_comparison["comparison_summary"],
    )


@app.post("/compare-states", response_model=StateComparisonResult)
def compare_states_endpoint(comparison: StateComparisonInput):
    """
    Compare simulation outcomes across different states.

    Runs the same simulation for each state and compares tax impact.
    Useful for comparing state-level tax differences under shared assumptions.

    Takes over a minute per state and answers only at the end. Prefer
    /compare-states/jobs, which returns at once and reports progress.
    """
    return _run_comparison(STATE_COMPARISON, comparison)


@app.post("/compare-ss-timing", response_model=SSTimingComparisonResult)
def compare_ss_timing_endpoint(timing_input: SSTimingInput):
    """
    Compare Social Security claiming strategies at different ages.

    Adjusts benefits for early/delayed claiming and runs simulations
    to compare modeled outcomes.

    Takes over a minute per age and answers only at the end. Prefer
    /compare-ss-timing/jobs, which returns at once and reports progress.
    """
    return _run_comparison(SS_TIMING_COMPARISON, timing_input)


@app.post("/compare-allocations", response_model=AllocationComparisonResult)
def compare_allocations_endpoint(allocation_input: AllocationInput):
    """
    Compare simulation outcomes across different asset allocations.

    Runs the same simulation for each stock/bond allocation and compares
    success rates, volatility, and final values. Answers 422 for a list of
    holdings: each has its own fund, so the mix would change nothing.

    Takes over a minute per allocation and answers only at the end. Prefer
    /compare-allocations/jobs, which returns at once and reports progress.
    """
    return _run_comparison(ALLOCATION_COMPARISON, allocation_input)


@job_routes.post(
    "/compare-states/jobs", response_model=ComparisonJobStatus, status_code=202
)
def create_state_comparison_job(comparison: StateComparisonInput, request: Request):
    """
    Start a state comparison in the background and return a pollable status.

    Returns at once with a job_id. Poll /comparison-jobs/{job_id} every few
    seconds: it lists each option's progress, and the rows finished so far.

    Sending the same comparison again from the same address within the hour
    returns the one already started, while it runs or if every option
    succeeded. The order of the states makes no difference, and the rows come
    in alphabetical order after the base state. If an option failed, a repeat
    starts a new comparison, but only once the others have ended.

    The comparison and its results are gone one hour after this request.
    Answers 429, with a message, if this address already has 4 comparisons
    running or the service is busy. Answers 503 if the store failed while the
    comparison was written or read: send the same request again, which also
    picks up a comparison that did start. If a worker can't start, the answer
    is still 202, and that option has failed.
    """
    return _submit_comparison(STATE_COMPARISON, comparison, request)


@job_routes.post(
    "/compare-ss-timing/jobs", response_model=ComparisonJobStatus, status_code=202
)
def create_ss_timing_comparison_job(timing_input: SSTimingInput, request: Request):
    """
    Start a claiming-age comparison in the background.

    Works like /compare-states/jobs.
    """
    return _submit_comparison(SS_TIMING_COMPARISON, timing_input, request)


@job_routes.post(
    "/compare-allocations/jobs", response_model=ComparisonJobStatus, status_code=202
)
def create_allocation_comparison_job(
    allocation_input: AllocationInput, request: Request
):
    """
    Start an allocation comparison in the background.

    Works like /compare-states/jobs. Answers 422 for a list of holdings: each
    has its own fund, so the mix would change nothing.
    """
    return _submit_comparison(ALLOCATION_COMPARISON, allocation_input, request)


@job_routes.get("/comparison-jobs/{job_id}", response_model=ComparisonJobStatus)
def get_comparison_job(job_id: str):
    """
    Get a background comparison's progress and the options finished so far.

    ``status`` is ``partial`` when every option has ended and some failed. An
    option that has ended never changes. Answers 404 from one hour after the
    comparison was submitted.
    """
    return _get_job(comparison_jobs, job_id, "Comparison job")


@app.post(
    "/compare-withdrawal-strategies",
    response_model=WithdrawalStrategyComparisonResult,
)
def compare_withdrawal_strategies_endpoint(
    comparison: WithdrawalStrategyComparisonInput,
):
    """Compare holdings withdrawal orders under shared assumptions."""
    return compare_withdrawal_strategies(comparison)


@app.post(
    "/compare-historical-cohorts",
    response_model=HistoricalCohortComparisonResult,
)
def compare_historical_cohorts_endpoint(
    comparison: HistoricalCohortComparisonInput,
):
    """Compare contiguous historical market cohorts under shared assumptions."""
    return compare_historical_cohorts(comparison)


@app.get("/programs", response_model=list[ProgramSpec])
def list_programs_endpoint(jurisdiction: str | None = None):
    """List agent-callable calculation programs."""
    return list_programs(jurisdiction=jurisdiction)


@app.post("/household/validate", response_model=HouseholdValidationResult)
def validate_household_endpoint(payload: dict):
    """Validate partial household intake and return next questions."""
    return validate_household_payload(payload)


@app.post("/household/resources", response_model=HouseholdResult)
def calculate_household_resources_endpoint(household: HouseholdInput):
    """Calculate annual US household resources."""
    return HouseholdCalculator().calculate(household)


@app.post(
    "/compare-earnings-grid",
    response_model=EarningsGridComparisonResult,
)
def compare_earnings_grid_endpoint(grid_input: EarningsGridInput):
    """Compare annual household resources across earned-income levels."""
    return compare_earnings_grid(grid_input)


@app.exception_handler(RequestValidationError)
async def handle_request_validation(
    request: Request, exc: RequestValidationError
) -> Response:
    """FastAPI's own 422 response, but able to echo any invalid input.

    FastAPI fails with a 500 when that input holds a number JSON cannot encode,
    or half of a surrogate pair, which UTF-8 cannot. NaN and infinity are shown
    as null here, and text beyond ASCII is escaped.
    """
    errors = jsonable_encoder(
        exc.errors(),
        custom_encoder={
            float: lambda value: value if math.isfinite(value) else None,
            # A body that isn't declared as JSON is echoed as bytes.
            bytes: lambda value: value.decode(errors="replace"),
        },
    )
    return Response(
        json.dumps({"detail": errors}, allow_nan=False),
        status_code=422,
        media_type="application/json",
    )


@app.exception_handler(UnicodeError)
async def handle_text_that_is_not_unicode(
    request: Request, exc: UnicodeError
) -> Response:
    """A 422 for text that holds half of a surrogate pair.

    JSON can escape such text, so it gets past the parser. Pydantic then fails
    when an error message quotes it, before the handler above can run. Which
    field held it is lost by then.
    """
    logger.warning("Refused text that is not valid Unicode", exc_info=exc)
    error = {
        "type": "value_error",
        "loc": ["body"],
        "msg": "The request holds text that is not valid Unicode",
    }
    return Response(
        json.dumps({"detail": [error]}),
        status_code=422,
        media_type="application/json",
    )


# === Household Tax Calculator Endpoints ===


@app.post("/calculate-household", response_model=HouseholdResult)
def calculate_household_endpoint(household: HouseholdInput):
    """
    Calculate taxes and benefits for a household.

    Supports any household composition: singles, married couples, families with children.
    Returns federal/state taxes, payroll taxes, and benefit amounts (EITC, SNAP, etc.).

    ``net_income = total_income - total_taxes + total_benefits``, matching
    PolicyEngine-US ``household_net_income`` without health coverage. Taxes are
    before refundable credits; refundable credits are counted once, as benefits.
    """
    calc = HouseholdCalculator()
    return calc.calculate(household)


@app.post("/compare-life-event", response_model=LifeEventComparison)
def compare_life_event_endpoint(comparison: LifeEventComparisonInput):
    """
    Compare tax and benefit outcomes before and after a life event.

    Useful for understanding how life changes (having a child, getting married,
    changing income, moving states) affect your taxes and benefits.
    """
    calc = HouseholdCalculator()
    return calc.compare(comparison.before, comparison.after, comparison.event_name)


# === Authenticated endpoints for saved simulations ===


@app.get("/simulations", response_model=list[SavedSimulation])
async def list_simulations(user: dict = Depends(require_user)):  # noqa: B008
    """List the current user's saved simulations.

    One saved before the limits on inputs, and outside them, is left out. It
    stays saved.
    """
    saved = []
    for row in await get_user_simulations(user["id"]):
        try:
            saved.append(SavedSimulation.model_validate(row))
        except ValidationError as error:
            # The fields alone: the values are the user's finances.
            fields = [".".join(map(str, e["loc"])) for e in error.errors()]
            logger.warning(
                "Left saved simulation %s out of its owner's list: %s",
                row.get("id"),
                ", ".join(fields),
            )
    return saved


@app.post("/simulations", response_model=SavedSimulation)
async def create_simulation(
    simulation: SavedSimulation, user: dict = Depends(require_user)  # noqa: B008
):
    """Save a new simulation configuration."""
    result = await save_simulation(
        user_id=user["id"],
        name=simulation.name,
        input_params=simulation.input_params.model_dump(),
    )
    if not result:
        raise HTTPException(status_code=500, detail="Failed to save simulation")
    return SavedSimulation(
        id=result["id"],
        user_id=result["user_id"],
        name=result["name"],
        input_params=SimulationInput(**result["input_params"]),
        created_at=result.get("created_at"),
    )


@app.delete("/simulations/{simulation_id}")
async def remove_simulation(
    simulation_id: str, user: dict = Depends(require_user)  # noqa: B008
):
    """Delete a saved simulation."""
    success = await delete_simulation(user["id"], simulation_id)
    if not success:
        raise HTTPException(status_code=404, detail="Simulation not found")
    return {"status": "deleted"}


@app.post("/core/simulate", response_model=EngineResult)
def run_core_simulation_endpoint(scenario: EngineScenario):
    """Run a versioned core calculation scenario.

    This is the stable engine-first contract for API, CLI, MCP, and web
    surfaces. Legacy product endpoints can continue returning their existing
    shapes while delegating to this core layer.
    """
    from eggnest.core.router import run_core_scenario
    from eggnest.drawdown_uk import DrawdownEngineUnavailable
    from eggnest.models import HouseholdInput, SimulationInput
    from eggnest.models_uk_drawdown import UKDrawdownYearInput
    from eggnest.models_us_drawdown import USDrawdownYearInput

    try:
        if scenario.engine == "us_retirement":
            parsed = SimulationInput.model_validate(scenario.inputs)
        elif scenario.engine == "uk_retirement":
            parsed = UKSimulationInput.model_validate(scenario.inputs)
        elif scenario.engine == "us_household_resources":
            parsed = HouseholdInput.model_validate(scenario.inputs)
        elif scenario.engine == "uk_drawdown_year":
            parsed = UKDrawdownYearInput.model_validate(scenario.inputs)
        elif scenario.engine == "us_drawdown_year":
            parsed = USDrawdownYearInput.model_validate(scenario.inputs)
        else:
            parsed = None
    except ValidationError as exc:
        raise RequestValidationError(exc.errors()) from exc

    if (
        parsed is not None
        and hasattr(parsed, "n_simulations")
        and parsed.n_simulations > settings.max_n_simulations
    ):
        raise HTTPException(
            status_code=400,
            detail=f"n_simulations cannot exceed {settings.max_n_simulations}",
        )

    try:
        return run_core_scenario(scenario)
    except DrawdownEngineUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@job_routes.post("/core/jobs", response_model=EngineJobStatus, status_code=202)
def create_core_job(scenario: EngineScenario):
    """
    Start a stable core engine scenario as a background job.

    The job and its result are gone one hour after this request.
    """
    from eggnest.models import HouseholdInput, SimulationInput
    from eggnest.models_uk_drawdown import UKDrawdownYearInput
    from eggnest.models_us_drawdown import USDrawdownYearInput

    try:
        if scenario.engine == "us_retirement":
            parsed = SimulationInput.model_validate(scenario.inputs)
        elif scenario.engine == "uk_retirement":
            parsed = UKSimulationInput.model_validate(scenario.inputs)
        elif scenario.engine == "us_household_resources":
            parsed = HouseholdInput.model_validate(scenario.inputs)
        elif scenario.engine == "uk_drawdown_year":
            parsed = UKDrawdownYearInput.model_validate(scenario.inputs)
        elif scenario.engine == "us_drawdown_year":
            parsed = USDrawdownYearInput.model_validate(scenario.inputs)
        else:
            parsed = None
    except ValidationError as exc:
        raise RequestValidationError(exc.errors()) from exc

    if (
        parsed is not None
        and hasattr(parsed, "n_simulations")
        and parsed.n_simulations > settings.max_n_simulations
    ):
        raise HTTPException(
            status_code=400,
            detail=f"n_simulations cannot exceed {settings.max_n_simulations}",
        )

    return core_jobs.submit(scenario)


@job_routes.get("/core/jobs/{job_id}", response_model=EngineJobStatus)
def get_core_job(job_id: str):
    """Get the latest status or final result for a background core engine job."""
    return _get_job(core_jobs, job_id, "Core job")


@app.post("/simulate-uk", response_model=None)
def run_uk_simulation_endpoint(params: UKSimulationInput):
    """Run a UK Monte Carlo retirement simulation (ISA/SIPP/GIA + State Pension).

    UK income tax, NI, and dividend tax are computed per-sim via
    ``policyengine-uk-compiled`` (Rust). Supports stochastic earnings
    (Meghir-Pistaferri style), historical UK asset-return sampling (JST
    Macrohistory 1871-2020), and the UK-specific UFPLS / MPA / LSA rules.
    """
    from eggnest.core.uk_retirement import (
        extract_uk_simulation_result,
        run_uk_retirement,
    )

    if params.n_simulations > settings.max_n_simulations:
        raise HTTPException(
            status_code=400,
            detail=f"n_simulations cannot exceed {settings.max_n_simulations}",
        )
    core_result = run_uk_retirement(params)
    result = extract_uk_simulation_result(core_result)
    return result.model_dump()


@app.post("/simulate-uk/stream")
async def run_uk_simulation_stream(params: UKSimulationInput):
    """UK simulation with SSE progress streaming."""
    from eggnest.simulation_uk import run_uk_simulation_with_progress

    if params.n_simulations > settings.max_n_simulations:
        raise HTTPException(
            status_code=400,
            detail=f"n_simulations cannot exceed {settings.max_n_simulations}",
        )

    def generate():
        for event in run_uk_simulation_with_progress(params):
            yield f"data: {json.dumps(event)}\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


app.include_router(job_routes)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=settings.api_host, port=settings.api_port)
