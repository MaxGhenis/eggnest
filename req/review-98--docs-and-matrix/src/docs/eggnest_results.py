"""
RMD example and mortality summary for the Eggnest methodology paper.
"""

import sys
from pathlib import Path
from dataclasses import dataclass, field

# Add the API module to path
api_path = Path(__file__).parent.parent / "api"
sys.path.insert(0, str(api_path))

from eggnest.rmd import UNIFORM_LIFETIME_TABLE


@dataclass
class ReferenceCase:
    """Reference case individual for baseline comparisons."""
    age: int = 55
    retirement_age: int = 65
    max_age: int = 95
    gender: str = "male"
    state: str = "CA"
    filing_status: str = "single"

    # Portfolio
    initial_capital: int = 1_000_000
    traditional_401k: int = 600_000
    roth_ira: int = 200_000
    taxable: int = 200_000

    # Income
    annual_spending: int = 50_000
    social_security_monthly: int = 2_500
    social_security_start_age: int = 67

    @property
    def description(self) -> str:
        return f"{self.age}-year-old {self.gender} in {self.state}"

    @property
    def portfolio_description(self) -> str:
        return (f"${self.initial_capital:,} total "
                f"(${self.traditional_401k:,} traditional 401k, "
                f"${self.roth_ira:,} Roth IRA, "
                f"${self.taxable:,} taxable)")


@dataclass
class RMDExample:
    """RMD calculation example."""
    age: int = 75
    traditional_balance: int = 300_000

    @property
    def divisor(self) -> float:
        return UNIFORM_LIFETIME_TABLE[self.age]

    @property
    def rmd_amount(self) -> float:
        return self.traditional_balance / self.divisor

    @property
    def rmd_fmt(self) -> str:
        return f"${self.rmd_amount:,.0f}"

    @property
    def calculation(self) -> str:
        return f"${self.traditional_balance:,} ÷ {self.divisor} = ${self.rmd_amount:,.0f}"


@dataclass
class MortalitySummary:
    """Rounded values from Eggnest's embedded survival curves starting at 65."""
    male_life_expectancy_65: float = 18.2
    female_life_expectancy_65: float = 20.8
    male_prob_survive_85: float = 0.46
    female_prob_survive_85: float = 0.58

    @property
    def male_le_fmt(self) -> str:
        return f"{self.male_life_expectancy_65:.1f} years"

    @property
    def female_le_fmt(self) -> str:
        return f"{self.female_life_expectancy_65:.1f} years"


@dataclass
class Results:
    """All computed results for the paper."""
    reference: ReferenceCase = field(default_factory=ReferenceCase)
    rmd_example: RMDExample = field(default_factory=RMDExample)
    mortality: MortalitySummary = field(default_factory=MortalitySummary)


# Singleton instance for import
r = Results()


if __name__ == "__main__":
    print("Eggnest Paper Results")
    print("=" * 50)
    print(f"\nReference Case: {r.reference.description}")
    print(f"Portfolio: {r.reference.portfolio_description}")

    print(f"\nRMD Example: {r.rmd_example.calculation}")
