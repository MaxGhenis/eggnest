from pathlib import Path

import modal

HERE = Path(__file__).parent

app = modal.App("eggnest-api")
job_statuses = modal.Dict.from_name("eggnest-job-statuses", create_if_missing=True)

# Every package the image installs, each pinned to its version in uv.lock:
# the project's dependencies in pyproject.toml and everything they need on
# CPython 3.11, Linux x86_64, so pip picks no version itself and the image
# runs the versions the tests ran. tests/test_modal_image.py fails when this
# list and uv.lock differ, and prints the list to paste here.
IMAGE_PYTHON = "3.11"
IMAGE_PACKAGES = (
    "annotated-doc==0.0.4",
    "annotated-types==0.7.0",
    "anyio==4.12.0",
    "asttokens==3.0.1",
    "blosc2==4.14.0",
    "census==0.8.27",
    "certifi==2025.11.12",
    "charset-normalizer==3.4.4",
    "click==8.3.1",
    "decorator==5.2.1",
    "defusedxml==0.7.1",
    "dpath==2.2.0",
    "et-xmlfile==2.0.0",
    "executing==2.2.1",
    "fastapi==0.123.10",
    "filelock==3.20.0",
    "fsspec==2025.12.0",
    "h11==0.16.0",
    "h2==4.3.0",
    "h5py==3.15.1",
    "hf-xet==1.2.0",
    "hpack==4.1.0",
    "httpcore==1.0.9",
    "httptools==0.7.1",
    "httpx==0.28.1",
    "huggingface-hub==1.2.1",
    "hyperframe==6.1.0",
    "idna==3.11",
    "iniconfig==2.3.0",
    "ipython==8.37.0",
    "jedi==0.19.2",
    "jellyfish==1.2.1",
    "jinja2==3.1.6",
    "jsonpickle==4.1.1",
    "markdown-it-py==4.0.0",
    "markupsafe==3.0.3",
    "matplotlib-inline==0.2.1",
    "mdurl==0.1.2",
    "microdf-python==1.1.1",
    "msgpack==1.2.2",
    "ndindex==1.10.1",
    "networkx==3.6",
    "numexpr==2.14.1",
    "numpy==2.3.5",
    "numpy-financial==1.0.0",
    "odfpy==1.4.1",
    "openpyxl==3.1.5",
    "packaging==25.0",
    "pandas==3.1.1",
    "parso==0.8.5",
    "pexpect==4.9.0",
    "plotly==5.24.1",
    "pluggy==1.6.0",
    "policyengine-core==3.37.2",
    "policyengine-uk-compiled==0.20.0",
    "policyengine-us==2.145.6",
    "prompt-toolkit==3.0.52",
    "psutil==6.1.1",
    "ptyprocess==0.7.0",
    "pure-eval==0.2.3",
    "py-cpuinfo==9.0.0",
    "pydantic==2.12.5",
    "pydantic-core==2.41.5",
    "pydantic-settings==2.12.0",
    "pygments==2.19.2",
    "pytest==8.4.2",
    "python-dateutil==2.9.0.post0",
    "python-dotenv==1.2.1",
    "pyvis==0.3.2",
    "pyyaml==6.0.3",
    "requests==2.33.1",
    "rich==15.0.0",
    "scipy==1.16.3",
    "shellingham==1.5.4",
    "six==1.17.0",
    "sortedcontainers==2.4.0",
    "spm-calculator==1.1.0",
    "stack-data==0.6.3",
    "standard-imghdr==3.13.0",
    "starlette==0.50.0",
    "tables==3.11.1",
    "tenacity==9.1.2",
    "threadpoolctl==3.7.0",
    "tqdm==4.67.1",
    "traitlets==5.14.3",
    "typer-slim==0.20.0",
    "typing-extensions==4.15.0",
    "typing-inspection==0.4.2",
    "urllib3==2.6.0",
    "us==3.2.0",
    "uvicorn[standard]==0.38.0",
    "uvloop==0.22.1",
    "watchfiles==1.1.1",
    "wcwidth==0.2.14",
    "websockets==15.0.1",
    "wheel==0.45.1",
)

# The Axiom rules engine and rulespec-uk, at the versions CI tests: the UK
# drawdown calculator and the UK simulator's Pension Credit check need them.
# EGGNEST_UK_TAX_ENGINE stays unset, so PolicyEngine still computes the
# simulator's tax.
AXIOM_ROOT = "/opt/axiom"
AXIOM_ENV = {
    "EGGNEST_AXIOM_ENGINE_BIN": f"{AXIOM_ROOT}/engine/axiom-rules-engine",
    "EGGNEST_RULESPEC_UK_ROOT": f"{AXIOM_ROOT}/rulespec-uk",
}

image = (
    modal.Image.debian_slim(python_version=IMAGE_PYTHON)
    .pip_install(*IMAGE_PACKAGES)
    .apt_install("curl", "git", "xz-utils")
    .add_local_file(
        str(HERE / "scripts" / "install_axiom.sh"),
        "/opt/install_axiom.sh",
        copy=True,
    )
    .run_commands(f"bash /opt/install_axiom.sh {AXIOM_ROOT}")
    .env(AXIOM_ENV)
    .add_local_dir(str(HERE / "eggnest"), "/root/eggnest")
    .add_local_file(str(HERE / "main.py"), "/root/main.py")
)


class ModalDictJobSnapshotStore:
    """Adapter around Modal Dict for JSON job status snapshots."""

    def __init__(self, modal_dict):
        self._dict = modal_dict

    def put(self, key: str, value: dict) -> None:
        self._dict.put(key, value)

    def put_if_absent(self, key: str, value: dict) -> bool:
        # One step on Modal's side: of several containers, one gets True.
        return self._dict.put(key, value, skip_if_exists=True)

    def get(self, key: str) -> dict | None:
        return self._dict.get(key)

    def delete(self, key: str) -> None:
        self._dict.pop(key, None)

    def items(self) -> list[tuple[str, dict]]:
        # Modal's blocking Dict.items() is a plain generator; `async for` over
        # it raises TypeError. Submits and polls sweep the store (at most
        # once a minute per job manager), so this must work from FastAPI's
        # sync threads.
        return list(self._dict.items())


def _prepare_imports() -> None:
    import sys

    sys.path.insert(0, "/root")


@app.function(
    image=image,
    cpu=4.0,
    memory=8192,
    timeout=900,
    max_containers=20,
    scaledown_window=60,
)
def run_simulation_job_worker(job_id: str, params_payload: dict):
    _prepare_imports()

    from eggnest.models import SimulationInput
    from eggnest.simulation_jobs import run_simulation_job_to_store

    run_simulation_job_to_store(
        job_id,
        SimulationInput.model_validate(params_payload),
        ModalDictJobSnapshotStore(job_statuses),
    )


# Comparisons start a worker per option. This container cap is the hard bound on
# what they can cost, as the limits in eggnest/comparison_jobs.py can be passed
# by requests that arrive together. It also keeps comparisons from holding up
# run_simulation_job_worker.
@app.function(
    image=image,
    cpu=4.0,
    memory=8192,
    timeout=900,
    max_containers=20,
    scaledown_window=60,
)
def run_comparison_option_worker(job_id: str, params_payload: dict):
    _prepare_imports()

    from eggnest.comparison_jobs import OPTION_PREFIX
    from eggnest.models import SimulationInput
    from eggnest.simulation_jobs import run_simulation_job_to_store

    run_simulation_job_to_store(
        job_id,
        SimulationInput.model_validate(params_payload),
        ModalDictJobSnapshotStore(job_statuses),
        snapshot_prefix=OPTION_PREFIX,
        summary_only=True,
    )


@app.function(
    image=image,
    cpu=4.0,
    memory=8192,
    timeout=900,
    max_containers=20,
    scaledown_window=60,
)
def run_core_job_worker(job_id: str, scenario_payload: dict):
    _prepare_imports()

    from eggnest.core.schemas import EngineScenario
    from eggnest.simulation_jobs import run_core_job_to_store

    run_core_job_to_store(
        job_id,
        EngineScenario.model_validate(scenario_payload),
        ModalDictJobSnapshotStore(job_statuses),
    )


@app.function(
    image=image,
    cpu=4.0,
    memory=8192,
    timeout=900,
    max_containers=4,
    scaledown_window=300,
)
@modal.concurrent(max_inputs=100)
@modal.asgi_app()
def fastapi_app():
    _prepare_imports()

    from main import app, configure_job_external_runners, configure_job_snapshot_store

    configure_job_snapshot_store(ModalDictJobSnapshotStore(job_statuses))
    configure_job_external_runners(
        simulation_runner=lambda job_id, params: run_simulation_job_worker.spawn(
            job_id,
            params.model_dump(mode="json"),
        ),
        core_runner=lambda job_id, scenario: run_core_job_worker.spawn(
            job_id,
            scenario.model_dump(mode="json"),
        ),
        comparison_runner=lambda job_id, params: run_comparison_option_worker.spawn(
            job_id,
            params.model_dump(mode="json"),
        ),
    )

    return app
