from eggnest.core.us_retirement import _caveats
from eggnest.models import Holding, SimulationInput, SpouseInput


def test_limits_follow_inputs():
    base = {"initial_capital": 500000, "annual_spending": 50000, "current_age": 73}
    inputs = SimulationInput(
        **base,
        employment_income=100000,
        retirement_age=76,
        social_security_monthly=2400,
        has_spouse=True,
        filing_status="married_filing_jointly",
        spouse=SpouseInput(
            age=62,
            social_security_monthly=800,
            social_security_start_age=62,
            employment_income=80000,
            retirement_age=65,
        ),
        holdings=[Holding(account_type="traditional_401k", balance=500000, fund="vt")],
        include_mortality=True,
    )
    warnings = " ".join(_caveats(inputs))
    single = " ".join(_caveats(SimulationInput(**base)))
    for term in (
        "spousal benefit",
        "82.5%",
        "earnings test",
        "sole beneficiary",
        "current employer",
    ):
        assert term in warnings
        assert term not in single
