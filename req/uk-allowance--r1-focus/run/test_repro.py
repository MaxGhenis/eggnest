"""Issue 45 on whichever tree PYTHONPATH names. Fails on base/src."""
import numpy as np, eggnest
from eggnest.tax_uk import UKYearInputs, calculate_uk_tax
def test_issue_45():
    print(eggnest.__file__)
    z=np.zeros(1); r=calculate_uk_tax(UKYearInputs(age=67,year=2025,state_pension=z,private_pension_income=np.array([9360.]),savings_interest=np.array([3000.]),dividend_income=np.array([3210.]),employment_income=z))
    assert abs(r.income_tax[0]) < 0.005
