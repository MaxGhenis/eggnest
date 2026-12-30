# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Eggnest is an agent-callable household finance calculator suite with real tax calculations via PolicyEngine-US and PolicyEngine UK. Retirement simulation is one product surface; the emerging core is stable CLI/API contracts for AI agents to compute household resources, compare scenarios, and cite assumptions without putting policy logic outside PolicyEngine. The project uses a unified Next.js frontend with a Python FastAPI backend.

## Development Commands

### Backend (Python/FastAPI)
```bash
cd api
uv sync --all-extras  # dev extra: pytest, pytest-xdist, Hypothesis
uv run uvicorn main:app --reload --port 8000

# Run tests (the three US simulator files peak near 9 GB per test on
# policyengine-us 2.x, so CI runs them one at a time; see ci.yml)
uv run pytest tests/ -n 4 --dist loadfile --ignore=tests/test_simulation.py --ignore=tests/test_simulation_correctness.py --ignore=tests/test_simulation_holdings.py
uv run pytest tests/test_simulation.py -v  # Single test file
HYPOTHESIS_PROFILE=thorough uv run pytest tests/test_household_net_income.py  # 400 examples per property

# The Modal image (api/modal_app.py) pins every Python package it installs to
# uv.lock; if a lock change makes tests/test_modal_image.py fail, its message
# prints the new list. The image's three Debian packages are not pinned.
# The image and CI install the UK rules engine with scripts/install_axiom.sh

# Linting
uv run black .
uv run ruff check .
```

### Frontend (Next.js + Tailwind v4)
```bash
cd app
bun install
bun run dev              # Runs on port 5174
bun run build            # Next.js build
bun run lint             # ESLint flat config
bun run test             # Vitest watch mode
bun run test:run         # Vitest single run
```

### Environment Setup
Backend requires `api/.env` with Supabase credentials. Frontend uses `NEXT_PUBLIC_API_URL` to point to the API (defaults to `http://localhost:8000`).

## Architecture

```
eggnest/
├── api/                     # Python FastAPI backend
│   ├── main.py              # FastAPI app with endpoints
│   └── eggnest/             # Core simulation package
│       ├── core/            # Versioned scenario/result engine boundary
│       ├── simulation.py    # US MonteCarloSimulator (vectorized NumPy)
│       ├── simulation_uk.py # UK Monte Carlo simulator
│       ├── household_year.py # Who is in each path's household, and their income by type
│       ├── tax.py           # PolicyEngine-US integration
│       ├── tax_uk.py        # PolicyEngine UK compiled integration
│       ├── axiom_uk.py      # UK tax and Pension Credit via the Axiom rules engine
│       ├── drawdown_uk.py   # One-year UK drawdown calculator
│       ├── drawdown_us.py   # One-year US drawdown calculator
│       ├── us_year_engine.py # PolicyEngine-US households for each US draw amount
│       ├── job_store.py     # The store that background jobs share, and its rules
│       ├── simulation_jobs.py # Background simulation and core engine jobs
│       ├── comparison_jobs.py # Background comparisons, one job per option
│       ├── mortality.py     # SSA mortality tables
│       └── models.py        # Pydantic request/response models
├── app/                     # Next.js frontend (unified)
│   └── src/
│       ├── app/             # Next.js App Router pages
│       │   ├── (marketing)/ # Landing page & thesis (route group)
│       │   ├── simulator/   # US Monte Carlo simulator
│       │   ├── life-event/  # Tax & benefits calculator
│       │   ├── uk-simulator/# UK simulator
│       │   ├── uk-drawdown/ # One-year UK drawdown calculator
│       │   └── us-drawdown/ # One-year US drawdown calculator
│       ├── lib/api.ts       # US API client: simulations and comparisons as polled jobs
│       ├── lib/api-uk.ts    # UK API client
│       ├── hooks/           # Custom React hooks
│       └── components/      # UI components
└── supabase/                # Database migrations
```

## Key Technical Details

### Simulation Engine (`api/eggnest/simulation.py`)
- Vectorized NumPy for performance across 10,000+ Monte Carlo paths
- Year-by-year processing with mortality masks and income calculations
- Supports SSE streaming via `run_with_progress()` generator
- Tax-aware withdrawals using PolicyEngine-US microsimulation
- The engine is nominal: spending and Social Security grow at `inflation_rate`
  (default 2.5%); pensions and annuities stay fixed in nominal dollars
- Mortality semantics: income stops at each member's death, the surviving
  spouse receives the larger of the two Social Security benefits, estates
  freeze at death, and success means never depleting while alive
- Dividends: taxable-account dividends are distributed as taxable cash;
  traditional/Roth dividends reinvest untaxed inside their accounts
- Surplus: taxable dividends and RMDs beyond spending go back into taxable
  holdings gross, because tax on them already leaves as a withdrawal:
  `after = before - withdrawn + reinvested`, apart from growth. Surplus wages,
  Social Security, pensions and annuities stay outside the portfolio
- RMDs use the primary's age while they live, then the survivor's. Tax uses each
  person's own age. A couple files jointly through the year of a death (the last
  year both are marked alive), then the survivor files as single
- RMDs start at 73, or 75 for anyone born in 1960 or later, with birth year as
  `START_YEAR` minus age, per person. `rmd_start_age` in `api/eggnest/rmd.py`
  is the one rule; its 73 for people born in 1959 rests on a proposed regulation

### Tax Integration (`api/eggnest/tax.py`)
- `household_year.py` holds `HouseholdYear`, the one form in which a household reaches the tax engine: who is alive, ages, each person's income by type, and filing status. `simulation.py` fills it in. New income types go there, not in the simulator's own tax logic
- `TaxCalculator` sends each distinct household to one `policyengine_us.Simulation` per simulated year, as one list per variable, then groups couples
- Calculates federal and state income tax and employee payroll tax

### API Endpoints
- `GET /programs` - List agent-callable programs, primary outputs, caveats, and CLI entry points
- `POST /core/simulate` - Run a versioned core scenario envelope (`us_household_resources`, `us_retirement`, `uk_retirement`, `uk_drawdown_year`, `us_drawdown_year`)
- `POST /simulate` - Run US simulation, returns legacy result shape via the core engine
- `POST /simulate/stream` - SSE streaming with progress events
- `GET /mortality/{gender}` - Mortality rates and survival curves
- `POST /household/validate` - Validate partial household intake and return missing fields plus next questions
- `POST /household/resources` - Calculate annual US taxes, refundable credits, benefits, and net resources
- `POST /compare-earnings-grid` - Compare household resources over an annual earnings grid and flag cliffs
- `POST /compare-annuity` - Compare portfolio withdrawals vs annuity cash flows
- `POST /compare-withdrawal-strategies` - Compare holdings withdrawal orders under shared market/tax assumptions
- `POST /compare-historical-cohorts` - Compare contiguous historical market cohorts under shared tax assumptions
- `POST /compare-states`, `/compare-ss-timing`, `/compare-allocations` - Run every option inside one request, which takes over a minute per option
- `POST` the same three with `/jobs`, then `GET /comparison-jobs/{id}` - The same comparisons as background jobs, one worker per option
- `POST /simulate/jobs`, `POST /core/jobs`, and `GET` with `/{id}` - Pollable background jobs
- `POST /simulate-uk` - Run UK simulation

### Background jobs (`api/eggnest/job_store.py`)
- Containers share one store with no transactions. Never read a value and write it back to decide something: use `put_if_absent`, which one caller wins. This also relies on a finished write being visible to every container, which Modal doesn't document
- Whatever fails after a claim is written, give every option a worker or an end, or repeats find a comparison that nobody runs
- Count a write as carried out as soon as it is tried: it can land and still raise
- The managers raise `StoreUnavailable` when a read or write that the answer depends on fails, and every job address turns it into a 503. Tidying up only logs. A 404 is only for a job that is gone
- Look jobs up with `_get_job` in `main.py`, which refuses ids the server didn't make
- A job's end goes to `<key>:end`, once. The first writer wins, and everyone else reads it
- Only submitting creates a job's record. A worker whose record is gone, or past its deadline, stops
- Everything stored has a `deadline`; readers ignore what is past it, whether or not the sweep has run
- Test a race by stopping one container at each of its store operations (`tests/job_doubles.py`)

### Frontend API Client (`app/src/lib/api.ts`)
- `runSimulation()` - Standard POST request
- `runSimulationWithProgress()` - Starts a simulation job and yields its progress as it polls. There is no other way in: without `/simulate/jobs` it reports an error
- TypeScript interfaces mirror Pydantic models
- Read a background job with `fetchJob`, which counts any answer that isn't that job's status as lost contact. One clock covers the submit and the polling
- A result is shown only with the inputs that produced it: on the results page read `simulation.inputs`, never the form's `params`. `stopOutdatedRun` stops a run when the form changes

## Conventions

- Backend uses Pydantic v2 models with `Field()` validators
- New product surfaces should use `eggnest.core` scenario/result envelopes before adding API- or UI-specific contracts
- CLI/MCP-style callers should prefer `GET /programs`, `POST /core/simulate`, or `uv run eggnest core run ... --output-format envelope`; legacy product endpoints are compatibility shims
- For low- and middle-income household work, use `eggnest household validate`, `eggnest household run`, and `eggnest compare earnings-grid`; do not add tax or benefit policy formulas to Eggnest
- Household resources follow PolicyEngine-US `household_net_income` with health coverage excluded: `net_income = total_income - total_taxes + total_benefits`. Taxes are before refundable credits (federal income tax after non-refundable credits, state income tax before state refundable credits, payroll including state payroll such as CA SDI, self-employment tax, `other_taxes` for state use tax, local taxes and any reform flat tax). Refundable credits and benefits are counted once, in `total_benefits`. The marginal tax rate is `1 - Δnet_income / $1,000` of extra wages for the primary earner (the non-dependent person with the highest earnings)
- Household `benefits`, `tax_breakdown` and `non_refundable_credit_breakdown` keys are PolicyEngine-US variable names (`refundable_ctc`, `eitc`, `snap`, `ssi`, ...); `benefits` sums to `total_benefits` and `tax_breakdown` sums to `total_taxes`
- Agent-facing household outputs expose FinBot-style citations as `citations: [{id, url}]`; `HouseholdResult.output_citations` maps fields like `benefits.snap` to supporting sources
- Frontend uses Next.js App Router with React 19, TypeScript, and Tailwind CSS v4
- Styling uses Tailwind utility classes plus CSS custom properties defined in `globals.css`
- Tests use pytest (backend) and Vitest (frontend)
- `app/` is the unified frontend (marketing pages, simulator, and tools)
