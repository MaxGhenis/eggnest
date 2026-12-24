"""Tests for writing a share as a percentage, and for the text that does."""

from types import SimpleNamespace

import pytest

from eggnest import cli
from eggnest.comparisons import ALLOCATION_COMPARISON
from eggnest.models import AllocationResult
from eggnest.percent import percent


def test_every_whole_percentage_is_written_as_itself():
    # Cutting off the decimals of 0.29 * 100 gives 28.
    assert [percent(n / 100) for n in range(101)] == [f"{n}%" for n in range(101)]


@pytest.mark.parametrize(
    ("share", "decimals", "text"),
    [
        (0.904, 0, "90%"),
        (0.904, 1, "90.4%"),
        (0.9996, 1, "100.0%"),
        # A half goes up, as in the page's tables.
        (0.125, 0, "13%"),
        (0.0625, 1, "6.3%"),
        (1, 0, "100%"),
        (0, 1, "0.0%"),
    ],
)
def test_it_rounds_as_the_tables_do(share, decimals, text):
    assert percent(share, decimals) == text


def mix(stocks: float, success: float, volatility: float) -> AllocationResult:
    return AllocationResult(
        stock_allocation=stocks,
        bond_allocation=1 - stocks,
        success_rate=success,
        median_final_value=0,
        percentile_5_final_value=0,
        percentile_95_final_value=0,
        volatility=volatility,
        expected_return=0,
    )


def test_the_summary_names_the_mixes_and_rates_in_the_rows():
    both = ALLOCATION_COMPARISON.combine(None, [mix(0.29, 0.904, 0.1)])
    assert both.comparison_summary.startswith(
        "29% stocks has both the highest modeled success rate (90.4%) and "
    )

    apart = ALLOCATION_COMPARISON.combine(
        None, [mix(0.57, 0.904, 0.2), mix(0.29, 0.85, 0.1)]
    )
    assert apart.comparison_summary.startswith(
        "57% stocks has the highest modeled success rate (90.4%); "
        "29% stocks has the lowest volatility"
    )


def test_the_command_line_shows_the_progress_it_was_sent(monkeypatch):
    answers = [
        {"job_id": "a", "status": "running", "progress": 0.29, "message": "Taxes"},
        {"job_id": "a", "status": "succeeded", "result": {"outputs": {}}},
    ]

    def answer(*_, **__):
        data = answers.pop(0)
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: data)

    monkeypatch.setattr("httpx.post", answer)
    monkeypatch.setattr("httpx.get", answer)
    shown = []
    progress = SimpleNamespace(update=lambda _, description: shown.append(description))

    cli._run_core_job(
        "http://x", SimpleNamespace(model_dump=dict), 0, progress=progress, task=1
    )

    assert shown == ["Taxes (29%)"]
