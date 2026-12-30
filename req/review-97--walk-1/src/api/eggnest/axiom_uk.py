"""Experimental UK tax and benefits backend via the Axiom rules engine.

Evaluates rulespec-uk statute encodings (Income Tax Act 2007 ss.10/13/35,
SSCBA 1992 s.8, State Pension Credit Act 2002 s.2, SI 2002/1792 reg 6)
through the Axiom rules engine binary. Each computed amount carries a
statute-level citation harvested from the engine's explain traces.

This backend is opt-in (EGGNEST_UK_TAX_ENGINE=axiom) and degrades to
unavailable when the engine binary or the rulespec-uk checkout is absent.

Known gaps versus policyengine-uk-compiled, asserted in tests and reported
by scripts/uk_engine_parity.py:
- no Scottish or Welsh rates: the region input is ignored.
(The former savings-allowance and dividend-nil-rate gaps closed when
rulespec-uk encoded ITA ss.12-12B and s.13A.)

Statutory values that rulespec-uk still takes as runtime inputs (band
limits, rates, NI thresholds) come from data/axiom_uk_parameters.yaml with
per-value legal sources.
"""

from __future__ import annotations

import atexit
import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, replace
from datetime import date
from functools import lru_cache
from pathlib import Path

import numpy as np
import yaml

from .citations import Citation
from .tax_uk import (
    DAYS_IN_52_WEEKS,
    UKYearInputs,
    UKYearResults,
    share_of_year_over_state_pension_age,
)

_TAX_YEAR_START = "-04-06"
_TAX_YEAR_END = "-04-05"

# ITA 2007 s.25(3A), inserted for 2027-28 onwards by Finance Act 2026 s.6(6), (8).
_NON_SAVINGS_FIRST_FROM = 2027

# Engine releases this backend speaks to: axiom-rules-engine v0.2.x, whose
# compiled artifacts are format 2 and whose compile step takes an explicit
# --rulespec-root. CI pins the release; see docs/uk-axiom-engine.md.
_ARTIFACT_FORMAT_VERSION = 2
_ENGINE_VERSION_PREFIX = "0.2."

# rulespec-uk keeps national (UK-wide) content under this directory. The
# engine requires the checkout itself to be named exactly rulespec-uk and
# rejects content directories at its top level.
_RULESPEC_ROOT_NAME = "rulespec-uk"
_RULESPEC_COUNTRY_DIR = "uk"
_FORBIDDEN_ROOT_DIRS = (
    "legislation",
    "policies",
    "programs",
    "regulations",
    "statutes",
)

# Rule modules evaluated by this backend, relative to the national directory.
_ARTIFACT_SOURCES = {
    "ita_s10": "statutes/ukpga/2007/3/10.yaml",
    "ita_s12": "statutes/ukpga/2007/3/12.yaml",
    "ita_s12B": "statutes/ukpga/2007/3/12B.yaml",
    "ita_s13A": "statutes/ukpga/2007/3/13A.yaml",
    "ita_s35": "statutes/ukpga/2007/3/35.yaml",
    "sscba_s8": "statutes/ukpga/1992/4/8.yaml",
    "spca_s2": "statutes/ukpga/2002/16/2.yaml",
    "spc_regs_6": "regulations/uksi/2002/1792/6.yaml",
    "spc_regs_15": "regulations/uksi/2002/1792/15.yaml",
}

_REF_PREFIXES = {
    "ita_s10": "uk:statutes/ukpga/2007/3/10#",
    "ita_s12": "uk:statutes/ukpga/2007/3/12#",
    "ita_s12B": "uk:statutes/ukpga/2007/3/12B#",
    "ita_s13A": "uk:statutes/ukpga/2007/3/13A#",
    "ita_s35": "uk:statutes/ukpga/2007/3/35#",
    "sscba_s8": "uk:statutes/ukpga/1992/4/8#",
    "spca_s2": "uk:statutes/ukpga/2002/16/2#",
    "spc_regs_6": "uk:regulations/uksi/2002/1792/6#",
    "spc_regs_15": "uk:regulations/uksi/2002/1792/15#",
}

# s.13A re-derives the s.13 outputs with the nil rate applied, so its input
# slots live under the s.13 module reference.
_ITA_S13_INPUT_PREFIX = "uk:statutes/ukpga/2007/3/13#input."

_PARAMS_PATH = Path(__file__).parent / "data" / "axiom_uk_parameters.yaml"


def engine_binary() -> Path | None:
    """Locate the Axiom rules engine binary, if configured or on PATH."""
    configured = os.environ.get("EGGNEST_AXIOM_ENGINE_BIN")
    if configured:
        path = Path(configured)
        return path.resolve() if path.is_file() else None
    found = shutil.which("axiom-rules-engine")
    return Path(found).resolve() if found else None


def rulespec_uk_root() -> Path | None:
    """Locate a rulespec-uk checkout the engine will accept.

    The engine only takes an absolute, canonical path (no symlink or alias
    such as macOS /tmp) to a real directory named exactly ``rulespec-uk``
    with no content directories at its top level, so anything else is
    reported as unavailable here rather than failing at compile time.
    """
    configured = os.environ.get("EGGNEST_RULESPEC_UK_ROOT")
    if not configured:
        return None
    root = Path(configured).resolve()
    if (
        root.name != _RULESPEC_ROOT_NAME
        or not (root / _RULESPEC_COUNTRY_DIR).is_dir()
        or any((root / name).exists() for name in _FORBIDDEN_ROOT_DIRS)
    ):
        return None
    return root


@lru_cache(maxsize=4)
def _engine_capabilities(binary: Path) -> dict | None:
    """The engine's self-reported version and artifact format, or None."""
    try:
        process = subprocess.run(
            [str(binary), "capabilities"],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        return json.loads(process.stdout) if process.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def available() -> bool:
    """Whether the Axiom backend can run in this environment: a supported
    engine release and a usable rulespec-uk checkout are both present."""
    binary = engine_binary()
    if binary is None or rulespec_uk_root() is None:
        return False
    capabilities = _engine_capabilities(binary)
    return (
        isinstance(capabilities, dict)
        and capabilities.get("artifact_format_version") == _ARTIFACT_FORMAT_VERSION
        and str(capabilities.get("engine_version", "")).startswith(
            _ENGINE_VERSION_PREFIX
        )
    )


def versions() -> dict[str, str]:
    """The engine release and rulespec-uk revision in use, for result
    metadata. Call only when available()."""
    binary = engine_binary()
    capabilities = _engine_capabilities(binary) if binary else None
    found = {
        "axiom-rules-engine": str((capabilities or {}).get("engine_version", "unknown"))
    }
    root = rulespec_uk_root()
    revision = None
    if root is not None:
        try:
            process = subprocess.run(
                ["git", "-C", str(root), "rev-parse", "HEAD"],
                capture_output=True,
                text=True,
                check=False,
                timeout=10,
            )
            if process.returncode == 0:
                revision = process.stdout.strip() or None
        except (OSError, subprocess.TimeoutExpired):
            revision = None
    found["rulespec-uk"] = revision or "unknown"
    return found


@lru_cache(maxsize=1)
def _statutory_inputs() -> dict:
    """Cited statutory values supplied as runtime inputs (see module doc)."""
    raw = yaml.safe_load(_PARAMS_PATH.read_text())
    return {
        group: {name: entry["value"] for name, entry in entries.items()}
        for group, entries in raw.items()
    }


@lru_cache(maxsize=1)
def statutory_input_citations() -> list[Citation]:
    """Citations for the interim statutory input values."""
    raw = yaml.safe_load(_PARAMS_PATH.read_text())
    citations: list[Citation] = []
    for entries in raw.values():
        for name, entry in entries.items():
            citations.append(Citation(id=f"statutory-input:{name}", url=entry["url"]))
    return _dedupe_citations(citations)


def _dedupe_citations(citations: list[Citation]) -> list[Citation]:
    seen: set[tuple[str, str]] = set()
    unique: list[Citation] = []
    for citation in citations:
        key = (citation.id, citation.url)
        if key not in seen:
            seen.add(key)
            unique.append(citation)
    return unique


@dataclass(frozen=True)
class _Artifacts:
    """Compiled engine artifacts for one process lifetime."""

    directory: Path
    paths: dict[str, Path]


@lru_cache(maxsize=1)
def _artifacts() -> _Artifacts:
    binary = engine_binary()
    root = rulespec_uk_root()
    if binary is None or root is None:
        raise RuntimeError(
            "Axiom backend unavailable: set EGGNEST_AXIOM_ENGINE_BIN and "
            "EGGNEST_RULESPEC_UK_ROOT (a checkout named rulespec-uk)"
        )
    directory = Path(tempfile.mkdtemp(prefix="eggnest-axiom-uk-")).resolve()
    atexit.register(shutil.rmtree, directory, ignore_errors=True)
    paths: dict[str, Path] = {}
    for key, relative in _ARTIFACT_SOURCES.items():
        output = directory / f"{key}.compiled.json"
        process = subprocess.run(
            [
                str(binary),
                "compile",
                "--program",
                str(root / _RULESPEC_COUNTRY_DIR / relative),
                "--rulespec-root",
                str(root),
                "--output",
                str(output),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if process.returncode != 0:
            raise RuntimeError(
                f"Axiom compile failed for {relative}: {process.stderr.strip()}"
            )
        paths[key] = output
    return _Artifacts(directory=directory, paths=paths)


def _artifact_parameter(artifact_key: str, name: str, year: int) -> float:
    """Read an encoded parameter value, as of the tax-year start, from a
    compiled artifact — so values rulespec-uk has parameterized are never
    duplicated in eggnest."""
    artifact = json.loads(_artifacts().paths[artifact_key].read_text())
    cutoff = f"{year}{_TAX_YEAR_START}"
    for parameter in artifact["program"]["parameters"]:
        if parameter["name"] == name:
            chosen = None
            for version in parameter["versions"]:
                if version["effective_from"] <= cutoff:
                    chosen = version
            if chosen is None:
                chosen = parameter["versions"][0]
            return float(chosen["values"]["0"]["value"])
    raise KeyError(f"{artifact_key} has no parameter {name}")


def _tax_year_period(year: int) -> dict:
    return {
        "period_kind": "tax_year",
        "start": f"{year}{_TAX_YEAR_START}",
        "end": f"{year + 1}{_TAX_YEAR_END}",
    }


def _scalar(value: float | bool) -> dict:
    if isinstance(value, bool):
        return {"kind": "bool", "value": value}
    return {"kind": "decimal", "value": f"{float(value):.6f}"}


def _execute(
    artifact_key: str,
    *,
    year: int,
    per_entity_inputs: dict[str, np.ndarray],
    shared_inputs: dict[str, float | bool],
    outputs: list[str],
    mode: str = "fast",
    n: int | None = None,
) -> dict[str, np.ndarray] | tuple[dict[str, np.ndarray], list[dict]]:
    """Run one rule module for a batch of entities (one per Monte Carlo path)."""
    artifacts = _artifacts()
    prefix = _REF_PREFIXES[artifact_key]
    period = _tax_year_period(year)
    interval = {"start": period["start"], "end": period["end"]}

    if n is None:
        n = len(next(iter(per_entity_inputs.values())))
    records = []
    for name, values in per_entity_inputs.items():
        ref = name if ":" in name else prefix + "input." + name
        is_bool = np.asarray(values).dtype == bool
        for index in range(n):
            value = bool(values[index]) if is_bool else float(values[index])
            records.append(
                {
                    "name": ref,
                    "entity": "Person",
                    "entity_id": f"p{index}",
                    "interval": interval,
                    "value": _scalar(value),
                }
            )
    for name, value in shared_inputs.items():
        ref = name if ":" in name else prefix + "input." + name
        for index in range(n):
            records.append(
                {
                    "name": ref,
                    "entity": "Person",
                    "entity_id": f"p{index}",
                    "interval": interval,
                    "value": _scalar(value),
                }
            )

    output_refs = {
        output: (output if ":" in output else prefix + output) for output in outputs
    }
    request = {
        "mode": mode,
        "dataset": {"inputs": records, "relations": []},
        "queries": [
            {
                "entity_id": f"p{index}",
                "period": period,
                "outputs": list(output_refs.values()),
            }
            for index in range(n)
        ],
    }
    process = subprocess.run(
        [
            str(engine_binary()),
            "run-compiled",
            "--artifact",
            str(artifacts.paths[artifact_key]),
        ],
        input=json.dumps(request),
        capture_output=True,
        text=True,
        check=False,
    )
    if process.returncode != 0:
        raise RuntimeError(
            f"Axiom execution failed for {artifact_key}: {process.stderr.strip()}"
        )
    response = json.loads(process.stdout)

    results: dict[str, np.ndarray] = {
        output: np.zeros(n, dtype=float) for output in outputs
    }
    by_entity = {result["entity_id"]: result for result in response["results"]}
    for index in range(n):
        result = by_entity[f"p{index}"]
        for output in outputs:
            value = result["outputs"][output_refs[output]]["value"]["value"]
            results[output][index] = float(value)

    if mode == "explain":
        traces = [result.get("trace", {}) for result in response["results"]]
        return results, traces
    return results


def _rule_citation_url(rule_id: str) -> str:
    """Map an engine rule id to its legislation.gov.uk URL."""
    # e.g. uk:statutes/ukpga/2007/3/10#income_tax_on_section_10_income
    path = rule_id.split(":", 1)[1].split("#", 1)[0]
    parts = path.split("/")
    if len(parts) >= 5 and parts[0] == "statutes":
        _, kind, year, chapter, section = parts[:5]
        return (
            f"https://www.legislation.gov.uk/{kind}/{year}/{chapter}/section/{section}"
        )
    if len(parts) >= 5 and parts[0] == "regulations":
        _, kind, year, number, regulation = parts[:5]
        return f"https://www.legislation.gov.uk/{kind}/{year}/{number}/regulation/{regulation}"
    # Act-level, schedule, or other shapes: link the document path directly.
    if parts and parts[0] in ("statutes", "regulations"):
        return "https://www.legislation.gov.uk/" + "/".join(parts[1:])
    return f"https://www.legislation.gov.uk/{path}"


def _trace_citations(traces: list[dict]) -> list[Citation]:
    citations: list[Citation] = []
    for trace in traces:
        for rule_id, node in trace.items():
            url = node.get("source_url") or _rule_citation_url(rule_id)
            citations.append(Citation(id=rule_id, url=url))
    return _dedupe_citations(citations)


def _s10(year: int, amount: np.ndarray, *outputs: str) -> dict[str, np.ndarray]:
    """ITA 2007 s.10 on an amount stacked from £0; its rate limits are encoded
    parameters in the module."""
    rates = _statutory_inputs()["income_tax_rates"]
    return _execute(
        "ita_s10",
        year=year,
        per_entity_inputs={"income_charged_under_section_10": amount},
        shared_inputs={
            name: rates[name]
            for name in ("basic_rate", "higher_rate", "additional_rate")
        },
        outputs=list(outputs),
    )


def _s10_tax(year: int, amount: np.ndarray) -> np.ndarray:
    output = "income_tax_on_section_10_income"
    return _s10(year, amount, output)[output]


def _savings_allowance(year: int, taxable: np.ndarray) -> np.ndarray:
    """ITA 2007 s.12B: the personal savings allowance, sized by whether any
    income for the year is charged at the higher or additional rates.

    The flags ask whether any income is charged at those rates, or would be but
    for the nil rates. Where total taxable income sits in the s.10 bands already
    includes the nil-rated slices, so it answers the combined question. The
    Scottish/Welsh, property, default, and dividend variants are false for this
    engine (Scottish rates are the one remaining gap; dividend bands are covered
    by the total placement).
    """
    bands = _s10(
        year,
        taxable,
        "income_charged_at_higher_rate",
        "income_charged_at_additional_rate",
    )
    return _execute(
        "ita_s12B",
        year=year,
        per_entity_inputs={name: amount > 0 for name, amount in bands.items()},
        shared_inputs={
            "income_charged_at_default_higher_rate": False,
            "income_charged_at_default_additional_rate": False,
            "income_charged_at_dividend_upper_rate": False,
            "income_charged_at_dividend_additional_rate": False,
            "income_charged_at_property_higher_rate": False,
            "income_charged_at_property_additional_rate": False,
            "income_would_be_charged_at_higher_rate_but_for_savings_nil_rate": False,
            "income_would_be_charged_at_additional_rate_but_for_savings_nil_rate": False,
            "income_would_be_charged_at_default_higher_rate_but_for_savings_nil_rate": False,
            "income_would_be_charged_at_default_additional_rate_but_for_savings_nil_rate": False,
            "income_would_be_charged_at_dividend_upper_rate_but_for_dividend_nil_rate": False,
            "income_would_be_charged_at_dividend_additional_rate_but_for_dividend_nil_rate": False,
            "scottish_or_welsh_taxpayer_income_would_be_charged_at_higher_property_or_default_higher_rate": False,
            "scottish_or_welsh_taxpayer_income_would_be_charged_at_additional_property_or_default_additional_rate": False,
        },
        outputs=["savings_allowance"],
    )["savings_allowance"]


def allowance_splits(
    non_savings: np.ndarray,
    savings: np.ndarray,
    dividends: np.ndarray,
    taxable: np.ndarray,
    savings_allowance: np.ndarray,
    *,
    basic_rate_limit: float,
    starting_rate_limit: float,
    dividend_nil_rate: float,
    non_savings_first: bool,
) -> list[tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """The ways of setting the Personal Allowance that can charge least tax,
    each as the non-savings, savings and dividend income left taxable.

    ITA 2007 s.25(2) deducts the allowance in the way that reduces income tax
    most, so the caller charges each way and keeps the lowest. Every way leaves
    the same total taxable, so the same savings allowance (s.12B), and tax is
    then piecewise linear in how much of each income stays taxable: it is lowest
    where an income just fills a 0% or a rate band. Four such points are enough:
    1. as little non-savings income taxable as possible, and as much savings as
       their 0% rates cover;
    2. the same, but with savings filling the basic rate band;
    3. non-savings income that leaves room in that band for all the savings;
    4. as much savings and dividends as their 0% rates cover, and the rest
       non-savings income, up to the basic rate limit.
    TestAllowanceOrder (test_axiom_uk.py) checks the four against every point
    where the lowest tax can lie, on random households: a search, not a proof.

    ``non_savings_first``: s.25(3A), from 2027/28, takes the allowance off
    non-savings income first, which leaves 1 and 2.
    """
    least = np.maximum(taxable - savings - dividends, 0.0)
    most = np.minimum(non_savings, taxable)

    def split(non_savings_top, savings_top):
        """Taxable non-savings income, then savings, then dividends, stacked,
        with the first two ending at these points or the nearest they can."""
        first = np.clip(non_savings_top, least, most)
        second = np.clip(
            savings_top,
            np.maximum(first, taxable - dividends),
            np.minimum(first + savings, taxable),
        )
        return first, second - first, taxable - second

    def at_zero_rates(non_savings_top):
        """Savings up to what the starting rate and the allowance cover."""
        first = np.clip(non_savings_top, least, most)
        return first, np.maximum(first, starting_rate_limit) + savings_allowance

    basic = np.minimum(basic_rate_limit, taxable - dividend_nil_rate)
    ways = [split(*at_zero_rates(least)), split(least, basic)]
    if not non_savings_first:
        untaxed = np.minimum(savings, savings_allowance) + np.minimum(
            dividends, dividend_nil_rate
        )
        ways += [
            split(basic_rate_limit - savings, basic),
            split(*at_zero_rates(np.minimum(basic_rate_limit, taxable - untaxed))),
        ]
    return ways


def _income_tax_by_kind(
    year: int,
    taxable_non_savings: np.ndarray,
    taxable_savings: np.ndarray,
    taxable_dividends: np.ndarray,
    savings_allowance: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Income tax on non-savings, savings and dividend income, which stack in
    that order (ITA 2007 s.16)."""
    params = _statutory_inputs()
    # Finance Act 2026 s.4 changed the dividend rates from 2026-27.
    dividend_rates = params[
        "dividend_tax_from_2026_27" if year >= 2026 else "dividend_tax"
    ]

    # ITA 2007 s.10 on non-savings income.
    non_savings_tax = _s10_tax(year, taxable_non_savings)

    # Savings income stacks above non-savings (ITA 2007 s.16).
    if bool(np.any(taxable_savings > 0)):
        # s.12: starting rate for savings (0%) for the slice of the starting
        # rate limit not used by non-savings income.
        starting_rate_savings = _execute(
            "ita_s12",
            year=year,
            per_entity_inputs={
                "income_already_charged_before_section_12_savings_income": (
                    taxable_non_savings
                ),
                "savings_income_otherwise_charged_at_basic_or_default_basic_rate": (
                    taxable_savings
                ),
            },
            shared_inputs={
                "starting_rate_for_savings": params["savings"][
                    "starting_rate_for_savings"
                ]
            },
            outputs=["savings_income_charged_at_starting_rate_for_savings"],
        )["savings_income_charged_at_starting_rate_for_savings"]

        # Nil-rated savings (starting rate + allowance) still consume band
        # capacity; the taxed remainder stacks above them. Marginal band tax
        # comes from two s.10 evaluations (engine-side banding).
        savings_zero_rated = np.minimum(
            starting_rate_savings
            + np.minimum(savings_allowance, taxable_savings - starting_rate_savings),
            taxable_savings,
        )
        savings_tax = _s10_tax(year, taxable_non_savings + taxable_savings) - _s10_tax(
            year, taxable_non_savings + savings_zero_rated
        )
    else:
        savings_tax = np.zeros_like(taxable_savings)

    # ITA 2007 s.13A: dividend income stacks on top (s.16) with the dividend
    # nil rate applied; the dividend rates and nil-rate amount are encoded.
    # Its input slots live under the s.13 module reference, and the rate
    # limits it needs are read from the encoded parameters.
    basic_rate_limit = _artifact_parameter("ita_s10", "basic_rate_limit", year)
    higher_rate_limit = float(
        _s10(year, np.zeros(1), "higher_rate_limit")["higher_rate_limit"][0]
    )
    s13a = _execute(
        "ita_s13A",
        year=year,
        per_entity_inputs={
            _ITA_S13_INPUT_PREFIX
            + "dividend_income_subject_to_section_13_rates": taxable_dividends,
            _ITA_S13_INPUT_PREFIX
            + "income_already_charged_before_section_13_dividend_income": (
                taxable_non_savings + taxable_savings
            ),
        },
        shared_inputs={
            _ITA_S13_INPUT_PREFIX + "basic_rate_limit": basic_rate_limit,
            _ITA_S13_INPUT_PREFIX + "higher_rate_limit": higher_rate_limit,
            _ITA_S13_INPUT_PREFIX
            + "dividend_ordinary_rate": dividend_rates["dividend_ordinary_rate"],
            _ITA_S13_INPUT_PREFIX
            + "dividend_upper_rate": dividend_rates["dividend_upper_rate"],
            _ITA_S13_INPUT_PREFIX
            + "dividend_additional_rate": dividend_rates["dividend_additional_rate"],
        },
        outputs=[
            "uk:statutes/ukpga/2007/3/13#income_tax_on_section_13_dividend_income",
            "dividend_ordinary_rate_amount_charged_at_dividend_nil_rate",
            "dividend_upper_rate_amount_charged_at_dividend_nil_rate",
            "dividend_additional_rate_amount_charged_at_dividend_nil_rate",
        ],
    )
    # ITA 2007 s.13A: the first slice of dividend income is charged at the
    # nil rate instead of the dividend rates. The engine computes how much
    # of the nil-rated amount falls in each band; the tax relieved is that
    # amount at the band's rate.
    dividend_tax = (
        s13a["uk:statutes/ukpga/2007/3/13#income_tax_on_section_13_dividend_income"]
        - s13a["dividend_ordinary_rate_amount_charged_at_dividend_nil_rate"]
        * dividend_rates["dividend_ordinary_rate"]
        - s13a["dividend_upper_rate_amount_charged_at_dividend_nil_rate"]
        * dividend_rates["dividend_upper_rate"]
        - s13a["dividend_additional_rate_amount_charged_at_dividend_nil_rate"]
        * dividend_rates["dividend_additional_rate"]
    )
    return non_savings_tax, savings_tax, dividend_tax


def _tax_at_later_limits(inputs: UKYearInputs) -> UKYearResults:
    """Tax for a year whose limits have grown: the tax on incomes at the prices of
    the year the encoded limits are for, put back at this year's. The engine takes
    one set of limits a run, so this raises them all, even the £100,000 of s.35(2)
    and the dividend and savings allowances, which the Act holds still."""
    growth = inputs.limit_growth
    tax = calculate_uk_tax_axiom(
        replace(
            inputs,
            limit_growth=None,
            **{
                name: getattr(inputs, name) / growth
                for name in (
                    "state_pension",
                    "private_pension_income",
                    "savings_interest",
                    "dividend_income",
                    "employment_income",
                )
            },
        )
    )
    return UKYearResults(
        net_income=tax.net_income * growth,
        total_tax=tax.total_tax * growth,
        income_tax=tax.income_tax * growth,
        employee_ni=tax.employee_ni * growth,
        non_savings_income_tax=tax.non_savings_income_tax * growth,
    )


def calculate_uk_tax_axiom(inputs: UKYearInputs) -> UKYearResults:
    """UK tax for one simulated year via the Axiom rules engine.

    Mirrors the ITA 2007 s.23 calculation steps, with each computed step
    delegated to the statute encodings; only income classification and the
    choice of split for the allowance (s.25(2)) live here.
    """
    if inputs.limit_growth is not None:
        return _tax_at_later_limits(inputs)
    year = inputs.year
    ni = _statutory_inputs()["national_insurance"]

    employment = inputs.employment_income.astype(float)
    non_savings = (
        employment
        + inputs.state_pension.astype(float)
        + inputs.private_pension_income.astype(float)
    )
    savings = inputs.savings_interest.astype(float)
    dividends = inputs.dividend_income.astype(float)
    total_income = non_savings + savings + dividends

    # ITA 2007 s.35: personal allowance with the adjusted-net-income taper.
    pa = _execute(
        "ita_s35",
        year=year,
        per_entity_inputs={"adjusted_net_income": total_income},
        shared_inputs={
            "individual_makes_claim": True,
            "individual_meets_requirements_under_section_56": True,
        },
        outputs=["personal_allowance"],
    )["personal_allowance"]

    # ITA 2007 s.25(2): the split of the allowance that gives the least tax;
    # where several give the same tax, non-savings income first, as s.25(3A)
    # will require from 2027/28. Each different split is charged once.
    taxable = total_income - np.minimum(pa, total_income)
    savings_allowance = (
        _savings_allowance(year, taxable)
        if bool(np.any(savings > 0))
        else np.zeros_like(taxable)
    )
    splits = allowance_splits(
        non_savings,
        savings,
        dividends,
        taxable,
        savings_allowance,
        basic_rate_limit=_artifact_parameter("ita_s10", "basic_rate_limit", year),
        starting_rate_limit=_artifact_parameter(
            "ita_s12", "starting_rate_limit_for_savings", year
        ),
        dividend_nil_rate=_artifact_parameter(
            "ita_s13A", "dividend_nil_rate_allowance", year
        ),
        non_savings_first=year >= _NON_SAVINGS_FIRST_FROM,
    )
    rows, inverse = np.unique(
        # Adding 0.0 turns a rounded -0.0 into 0.0.
        np.round(np.hstack([[*split, savings_allowance] for split in splits]).T, 6)
        + 0.0,
        axis=0,
        return_inverse=True,
    )
    by_kind = np.array(_income_tax_by_kind(year, *rows.T))[
        :, np.asarray(inverse).reshape(len(splits), -1)
    ]
    lowest = np.argmin(np.round(by_kind.sum(axis=0), 6), axis=0)
    non_savings_tax, savings_tax, dividend_tax = by_kind[
        :, lowest, np.arange(len(lowest))
    ]

    # SSCBA 1992 s.8: primary Class 1 contributions on employment earnings,
    # week by week over the days worked: the full weeks' pay in the first row,
    # and in the second what the days of a last part week pay. s.6(3): none on
    # earnings paid after pensionable age (Pensions Act 1995 Sch 4). Payday
    # isn't an input, so the days worked before that age stand in for the pay
    # received before it, and a week that crosses it bears its share of days.
    over_spa = share_of_year_over_state_pension_age(inputs)
    if over_spa < 1.0 and bool(np.any(employment > 0)):
        through_year = inputs.days_worked is None
        days_paid = DAYS_IN_52_WEEKS if through_year else inputs.days_worked
        full_weeks, days_left = divmod(days_paid, 7)
        daily = np.asarray(employment, dtype=float) / days_paid
        s8 = _execute(
            "sscba_s8",
            year=year,
            per_entity_inputs={
                "earnings_paid_in_tax_week_in_respect_of_employment": (
                    np.concatenate([daily * 7, daily * days_left])
                )
            },
            shared_inputs={
                "current_primary_threshold_or_prescribed_equivalent": (
                    ni["weekly_primary_threshold"]
                ),
                "current_upper_earnings_limit_or_prescribed_equivalent": (
                    ni["weekly_upper_earnings_limit"]
                ),
                "primary_class_1_contribution_payable_as_mentioned_in_section_6_1_a": True,
                "regulations_under_section_6_6_do_not_displace_calculation": True,
                "regulations_under_sections_116_to_120_do_not_displace_calculation": True,
            },
            outputs=["primary_class_1_contribution"],
        )
        full, part = np.reshape(s8["primary_class_1_contribution"], (2, -1))
        # Days from 6 April to pensionable age. A job through the year is paid
        # over 52 weeks, so its 364 days stand for the whole year, and it bears
        # the share of them that the year has before that age. One that ends on
        # 4 April is paid for 364 days too, but they are calendar days.
        days_in_year = (
            DAYS_IN_52_WEEKS
            if through_year
            else (date(year + 1, 4, 6) - date(year, 4, 6)).days
        )
        days_before = days_in_year * (1.0 - over_spa)
        national_insurance = full * min(full_weeks, days_before / 7)
        if days_left:
            national_insurance = national_insurance + part * np.clip(
                (days_before - 7 * full_weeks) / days_left, 0.0, 1.0
            )
    else:
        national_insurance = np.zeros_like(employment)

    income_tax = non_savings_tax + savings_tax + dividend_tax
    total_tax = income_tax + national_insurance
    return UKYearResults(
        net_income=total_income - total_tax,
        total_tax=total_tax,
        income_tax=income_tax,
        employee_ni=national_insurance,
        non_savings_income_tax=non_savings_tax,
    )


_REG6_SINGLE_CLAIMANT = {
    "claimant_has_partner": False,
    "claimant_is_prisoner": False,
    "member_of_religious_order_fully_maintained_by_order": False,
    "detained_in_custody_on_remand_pending_trial": False,
    "detained_pending_sentence_upon_conviction": False,
    "detained_pending_trial_or_sentence_following_conviction_by_court": False,
    "detained_for_period_not_exceeding_52_weeks": False,
    "detained_in_custody_for_more_than_52_weeks": False,
    "awarded_tax_credit_under_tax_credits_act": False,
}


def pension_credit_screen(
    *,
    year: int,
    weekly_income: np.ndarray,
    capital: np.ndarray,
    guarantee_growth: np.ndarray | float = 1.0,
) -> dict:
    """Guarantee credit for a batch of claimant-years, one entity each.

    ``weekly_income`` is the income State Pension Credit counts, before any
    income deemed from capital: retirement pension income (SPC Act 2002
    s.16) and earnings (SI 2002/1792 reg 17A), less the tax and NI payable
    on them (reg 17(10)). ``capital`` is the capital reg 15(6) deems to
    yield income: savings such as ISAs and GIAs, not pension pots (Sch V
    para 22). Actual income from that capital is disregarded (Sch IV para
    18), so it must not be in ``weekly_income``. ``guarantee_growth`` is how much
    higher the minimum guarantee stands in each claimant-year than in ``year``:
    it is uprated by the same rule as the State Pension (Social Security
    Administration Act 1992 s.150A(1)(d)). The amounts in reg 15(6) are not.

    Evaluates, through the rules engine: reg 6 (single claimant's standard
    minimum guarantee), reg 15(6) (deemed weekly income from capital) and
    SPC Act 2002 s.2 (guarantee credit). Returns the weekly deemed income,
    the annual guarantee credit (never negative), the weekly minimum
    guarantee, and the citations the engine's explain traces give.
    """
    weekly_income = np.asarray(weekly_income, dtype=float)
    capital = np.asarray(capital, dtype=float)

    reg6, reg6_traces = _execute(
        "spc_regs_6",
        year=year,
        per_entity_inputs={},
        n=1,
        shared_inputs=_REG6_SINGLE_CLAIMANT,
        outputs=["standard_minimum_guarantee"],
        mode="explain",
    )
    weekly_guarantee = float(reg6["standard_minimum_guarantee"][0])

    reg15_inputs = {"capital_disregarded_under_regulation_17_8": False}
    reg15 = _execute(
        "spc_regs_15",
        year=year,
        per_entity_inputs={"claimant_capital": capital},
        shared_inputs=reg15_inputs,
        outputs=["capital_deemed_weekly_income"],
    )
    tariff = reg15["capital_deemed_weekly_income"]

    s2_inputs = {
        "claimant_is_entitled_to_guarantee_credit": True,
        "standard_minimum_guarantee": weekly_guarantee * 52.0,
        "prescribed_additional_amounts_applicable": 0.0,
    }
    s2 = _execute(
        "spca_s2",
        year=year,
        per_entity_inputs={
            "claimant_income": (weekly_income + tariff) * 52.0,
            "standard_minimum_guarantee": np.broadcast_to(
                weekly_guarantee * 52.0 * guarantee_growth, weekly_income.shape
            ),
        },
        shared_inputs={
            name: value
            for name, value in s2_inputs.items()
            if name != "standard_minimum_guarantee"
        },
        outputs=["guarantee_credit"],
    )

    # Citations from one explained evaluation of each rule; the rules are the
    # same for every entity in the batch.
    _, reg15_traces = _execute(
        "spc_regs_15",
        year=year,
        per_entity_inputs={"claimant_capital": np.array([20_000.0])},
        shared_inputs=reg15_inputs,
        outputs=["capital_deemed_weekly_income"],
        mode="explain",
    )
    _, s2_traces = _execute(
        "spca_s2",
        year=year,
        per_entity_inputs={"claimant_income": np.array([0.0])},
        shared_inputs=s2_inputs,
        outputs=["guarantee_credit"],
        mode="explain",
    )
    return {
        "weekly_deemed_income": tariff,
        "annual_amount": np.maximum(0.0, s2["guarantee_credit"]),
        "weekly_minimum_guarantee": weekly_guarantee,
        "citations": _trace_citations(reg6_traces + reg15_traces + s2_traces),
    }


def tax_citations(year: int) -> list[Citation]:
    """Statute citations for the tax rules this backend evaluates."""
    _, traces = _execute(
        "ita_s35",
        year=year,
        per_entity_inputs={"adjusted_net_income": np.array([30_000.0])},
        shared_inputs={
            "individual_makes_claim": True,
            "individual_meets_requirements_under_section_56": True,
        },
        outputs=["personal_allowance"],
        mode="explain",
    )
    citations = _trace_citations(traces)
    for key in ("ita_s10", "ita_s12", "ita_s12B", "ita_s13A", "sscba_s8"):
        prefix = _REF_PREFIXES[key]
        rule_id = prefix.rstrip("#")
        citations.append(Citation(id=rule_id, url=_rule_citation_url(rule_id + "#x")))
    citations.append(
        Citation(
            id="ITA 2007 s.25(2): the order in which the personal allowance comes off",
            url="https://www.legislation.gov.uk/ukpga/2007/3/section/25",
        )
    )
    return _dedupe_citations(citations + statutory_input_citations())
