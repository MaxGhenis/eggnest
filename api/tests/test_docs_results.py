"""Check the methodology examples without running retirement simulations."""

import runpy
import sys
from pathlib import Path

import pytest

from eggnest.models import SimulationInput, SSTimingResult

HELPER = Path(__file__).resolve().parents[2] / "docs" / "eggnest_results.py"


def test_missing_rmd_module_stops_paper(monkeypatch):
    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.setitem(sys.modules, "eggnest.rmd", None)
    with pytest.raises(ImportError, match="eggnest.rmd"):
        runpy.run_path(str(HELPER))


def test_paper_examples(monkeypatch):
    monkeypatch.setattr(sys, "path", sys.path.copy())
    results = runpy.run_path(str(HELPER))["r"]
    assert not hasattr(results, "strategies")
    assert not hasattr(results, "bracket_inflation")
    assert results.rmd_example.calculation == "$300,000 ÷ 24.6 = $12,195"


def test_bond_history_description():
    assert "2008-2024" in SimulationInput.model_fields["bond_index"].description


def test_social_security_horizon_description():
    description = SSTimingResult.model_fields["total_ss_income_median"].description
    assert "today's dollars" in description
    assert "max_age" in description
    assert "median" not in description.lower()
