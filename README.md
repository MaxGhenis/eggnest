# Eggnest

Agent-callable household finance calculators with real tax calculations.

**[eggnest.co](https://eggnest.co)**

## What is Eggnest?

Eggnest exposes household finance calculations that AI agents and chat interfaces can call directly. Retirement simulations are one surface; the broader contract is deterministic, source-backed taxes, credits, benefits, and resource comparisons under explicit assumptions. The calculators are educational tools and avoid financial-advice language.

## Product Surfaces

- **US simulator**: Portfolio, Social Security, spouse, annuity, state-tax, and asset-allocation comparisons using PolicyEngine-US.
- **UK simulator**: ISA/SIPP/GIA retirement simulation using historical UK returns, stochastic earnings, mortality, and PolicyEngine UK compiled tax calculations.
- **Life event calculator**: Household tax and benefit deltas for common US life events.
- **Household resources**: Agent-facing annual US taxes, refundable credits, selected benefits, and net-resource comparisons across earnings.
- **Marketing/thesis pages**: Public product and market context in the same Next.js app.

## Architecture

```text
eggnest/
├── app/                     # Next.js app, simulator UI, marketing pages, tests
│   └── src/
│       ├── app/             # App Router routes
│       ├── components/      # Shared UI components
│       └── lib/             # API clients and utilities
├── api/                     # Python FastAPI backend
│   └── eggnest/
│       ├── core/            # Versioned scenario/result engine boundary
│       ├── simulation.py    # US Monte Carlo simulator
│       ├── simulation_uk.py # UK Monte Carlo simulator
│       ├── tax.py           # PolicyEngine-US integration
│       ├── tax_uk.py        # PolicyEngine UK compiled integration
│       └── models*.py       # Pydantic models
└── supabase/                # Database migrations
```

## Development

### Backend

```bash
cd api
uv venv
uv pip install -e ".[dev]"
uv run uvicorn main:app --reload --port 8000
```

### Frontend

```bash
cd app
bun install
bun run dev
```

The frontend runs on port `5174` and expects the API at `http://localhost:8000` unless `NEXT_PUBLIC_API_URL` is set.

## Engine Contract

New calculation surfaces should call the core engine envelope instead of importing UI/API-specific simulator code directly. The stable HTTP entry point is:

```bash
POST /core/simulate
```

with a versioned scenario envelope:

```json
{
  "schema_version": "eggnest.scenario.v1",
  "engine": "us_retirement",
  "country": "USA",
  "inputs": {
    "current_age": 65,
    "max_age": 95,
    "initial_capital": 500000,
    "annual_spending": 40000,
    "state": "CA",
    "filing_status": "single"
  }
}
```

Long-running agent calls should use the pollable job endpoint instead of
holding one HTTP request open:

```bash
# Start a core engine job.
curl -sS -X POST https://policyengine--eggnest-api-fastapi-app.modal.run/core/jobs \
  -H "Content-Type: application/json" \
  --data @scenario.json

# Poll until status is "succeeded" or "failed"; succeeded responses include
# result: { schema_version: "eggnest.result.v1", outputs: ... }.
curl -sS https://policyengine--eggnest-api-fastapi-app.modal.run/core/jobs/JOB_ID
```

A job and its result are gone one hour after it was submitted. A job that has
ended never changes.

At every job address, 404 means that the job is gone or never existed. If the
store that holds the jobs is down, the answer is 503 with `Retry-After: 5`, and
says nothing about the job: ask again. After a 503 from `POST /simulate/jobs` or
`POST /core/jobs`, a repeat starts a new job.

### Comparison jobs

Three tools run one full simulation per option, side by side, in the
background:

| Start with | Compares |
|---|---|
| `POST /compare-states/jobs` | States |
| `POST /compare-ss-timing/jobs` | Social Security claiming ages |
| `POST /compare-allocations/jobs` | Stock and bond mixes |

Each takes the same body as the address without `/jobs`, which answers only
when every option is done, and returns a `job_id` at once. Poll
`GET /comparison-jobs/JOB_ID` for each option's progress and the rows finished
so far. `status` ends as `succeeded`, `failed`, or `partial` when only some
options failed.

- **Shared paths.** Every option in one comparison faces the same markets and
  deaths. Supply `base_input.random_seed` to repeat those paths in a new job.
  State tax savings are the median of the savings on each path. The answer
  leaves out the individual paths.
- **Rankings.** The page names every age or mix tied for highest success. The
  API's single highest-success fields name the first of those rows for
  compatibility. Volatility is the population standard deviation of the
  annual stock and bond returns combined at the chosen weights over the
  years both funds cover.
- **Order.** The options come back in one order whatever order you send them
  in: the base state and then the others alphabetically, ages and stock shares
  from low to high.
- **Repeats.** The same request from the same address returns the comparison
  already started, while it runs or once it has succeeded. The order of the
  options makes no difference. If an option failed while others still run, a
  repeat returns the running comparison. Once they have all ended, a repeat
  starts a new one.
- **Deadline.** A comparison and its results are gone one hour after it was
  submitted. The address then answers 404.
- **Limits.** 5,000 paths an option, 4 unfinished comparisons per address, 60
  options in unfinished comparisons, and 1,000 options stored within the hour,
  those of comparisons that never started included. Over a limit, the answer is
  429 with a message. Requests that reach two servers at the same instant can
  pass a limit by one comparison. The cap of 20 workers is what bounds the cost.
- **Faults.** If the store fails while a comparison is written or read, the
  answer is 503 with `Retry-After: 5`. Send the same request again. If the
  comparison had already started, that picks it up, because it keeps running.
  If not, a new one starts. If the store stays down for more than about a second, a comparison
  that never started can count as waiting for 15 minutes, and a repeat finds it
  until then. If a worker can't start, the answer is still 202 and that option
  has `failed`, also when the store fails while that is recorded.
- **Ids.** Every address that takes a job id answers 404 unless the id has
  exactly the form the server makes.
- **Lists of accounts.** `/compare-allocations` and `/compare-allocations/jobs`
  answer 422 when `holdings` has any entries: each account has its own fund, so
  the mix would change nothing.

How long data stays: any request to a job address, refused ones included,
deletes what is past its hour, at most once a minute for each kind of job on
each server. If nobody sends one, it stays until somebody does. A repeat is
found through a hash of the address, the tool and the inputs. That hash is
deleted in the same way, between one and two hours after the request.

The jobs depend on two things about the store, a Modal Dict. Of several
servers that write a key with `put(..., skip_if_exists=True)`, one gets it.
And once a write has finished, every other server sees it. Modal documents the
option but says nothing about the second, so check that on staging before a
release.

#### After a rollback

A version from before comparison jobs doesn't know their keys, so it never
deletes them. Until somebody does, the store keeps the inputs (ages, savings,
income, spending), the results and the hashed address of every comparison that
was in it, and the claims' hashes. Modal's own limit is 7 days without a read or
write (30 days from writing, for a Dict made before 20 May 2025). Don't count on
it: the older version lists the whole store about once a minute while people use
it, which may count as reading.

1. Roll the API back, and check that the older version answers.
2. Wait 15 minutes. By then Modal has stopped every worker of the newer version,
   and none can write any more.
3. From a checkout that has the script, count what is there. This deletes
   nothing, and the script accepts no shortened flags:

   ```bash
   uv run --no-project --with modal python api/scripts/delete_comparisons.py
   ```

4. Run it again with `--delete`. It deletes only keys that start with
   `comparison:`, `comparison-option:` or `comparison-claim:`.
5. Count again after a few minutes. If it isn't 0, a worker wrote late: repeat
   step 4.

Add `--env NAME` for a Modal environment other than your default. Don't use
`modal dict clear` or `modal dict delete`: they also delete the simulations that
people are running. Don't run the script while the newer version is live, as it
would delete the comparisons that people are waiting for. The older version
deletes the newer one's other jobs itself, except for some `simulation:…:end`
and `core:…:end` entries that hold only a status and two times.

Supported core engines are currently `us_household_resources`, `us_retirement`, and `uk_retirement`. The response wraps numerical outputs with assumptions, FinBot-style `citations: [{id, url}]`, sources, caveats, and reproducibility metadata. Household resource payloads also include `output_citations` keyed by fields such as `benefits.snap`. Legacy endpoints such as `/simulate`, `/simulate-uk`, and `/calculate-household` keep their existing response shape while delegating to shared calculation logic where available.

## Agent and CLI Calls

Chat interfaces and MCP-style wrappers should prefer machine-readable CLI calls over parsing rich terminal output:

```bash
cd api

# Print the stable scenario envelope schema.
uv run eggnest core schema scenario

# Discover agent-callable programs and their primary outputs.
uv run eggnest programs list --jurisdiction us

# Run a scenario locally from YAML/JSON and return the full core envelope.
uv run eggnest core run scenario.yaml --output-format envelope

# Read raw US inputs from stdin and return only the legacy simulator payload.
cat scenario.yaml | uv run eggnest core run - --engine us_retirement --output-format legacy

# Keep the friendly simulate command, but emit JSON for tools.
uv run eggnest simulate scenario.yaml --local --output-format result

# Use the remote pollable job API for long-running simulations.
uv run eggnest simulate scenario.yaml --job --output-format envelope

# Compare account withdrawal orders without adding tax-policy logic to Eggnest.
uv run eggnest compare withdrawal-strategies scenario.yaml

# Compare historical market cohorts with contiguous, non-wrapping return paths.
uv run eggnest compare historical-cohorts scenario.yaml --start-year 1966 --start-year 1973

# Validate partial household intake and get next questions for an agent.
uv run eggnest household validate household.yaml

# Run US household resources. Federal tax is before refundable credits;
# refundable credits and SNAP are counted in benefits. The envelope includes
# flat citations plus per-field output_citations for agent UIs.
uv run eggnest household run household.yaml --output-format envelope

# Find earnings ranges where higher earnings reduce modeled net resources.
uv run eggnest compare earnings-grid household.yaml --income-min 0 --income-max 80000 --step 1000
```

Use `--output FILE` when a tool prefers file artifacts. `eggnest core run` accepts either a full `eggnest.scenario.v1` envelope or raw engine inputs. Policy logic belongs in PolicyEngine; Eggnest orchestrates schemas, validation, comparisons, and stable CLI/API contracts.

## Test Commands

```bash
cd api
uv run ruff check .
uv run black --check .
uv run pytest -n auto  # parallel; drop -n auto for serial runs

cd ../app
bun run lint
bun run test:run
bun run build
bun run test:e2e -- --project=chromium
```

## Stack

- **Frontend**: Next.js, React 19, TypeScript, Tailwind CSS, Plotly/Recharts
- **Backend**: FastAPI, NumPy, pandas, Pydantic
- **Tax engines**: PolicyEngine-US and PolicyEngine UK compiled
- **Database/auth**: Supabase
- **Hosting**: Vercel frontend, Python API deployment

## License

MIT
