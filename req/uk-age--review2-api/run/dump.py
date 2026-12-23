"""Flows for people the change should not touch, hashed, to compare with base."""
import hashlib, sys
from datetime import date
import numpy as np
from eggnest.models_uk import UKSimulationInput
from eggnest.simulation_uk import iterate_uk_year_flows
COLS = ["withdrawal_gia","withdrawal_isa","withdrawal_sipp","total_tax","gia_end","isa_end","sipp_end","failed","sipp_locked","unmet_spending","excess_income","reinvested_dividends","contribution_isa","contribution_sipp"]
rng = np.random.default_rng(7)
for i in range(60):
    age = int(rng.choice([55, 56, 57, 60, 65, 72, 30, 40]))
    young = age < 55
    inp = UKSimulationInput(current_age=age, max_age=(52 if young else min(age+30, 95)),
        annual_spending=float(rng.integers(10, 80))*1000, gia_balance=float(rng.integers(0, 300))*1000,
        isa_balance=float(rng.integers(0, 300))*1000, sipp_balance=float(rng.integers(0, 900))*1000,
        employment_income=float(rng.choice([0, 30000, 70000, 120000])), retirement_age=min(max(age+3, 58), 80),
        savings_rate=float(rng.choice([0, .08, .3])), n_simulations=100, random_seed=i,
        spending_mode=str(rng.choice(["real", "nominal"])))
    h = hashlib.sha256()
    for f in iterate_uk_year_flows(inp, today=date(2026, 12, 23)):
        for c in COLS:
            h.update(np.round(np.asarray(getattr(f, c), dtype=float), 4).tobytes())
    print(i, age, h.hexdigest()[:16])
