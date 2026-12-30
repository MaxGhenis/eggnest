"""Required Minimum Distribution (RMD) calculations.

RMDs are required withdrawals from tax-deferred retirement accounts
(Traditional IRA, 401k) starting at 73 or 75, depending on birth year.

Formula: RMD = Account Balance / Distribution Period

The distribution period comes from IRS Uniform Lifetime Table.
"""

# IRS Uniform Lifetime Table (2024)
# Used when spouse is not sole beneficiary or spouse is not more than 10 years younger
# Source: https://www.irs.gov/publications/p590b
UNIFORM_LIFETIME_TABLE = {
    72: 27.4,
    73: 26.5,
    74: 25.5,
    75: 24.6,
    76: 23.7,
    77: 22.9,
    78: 22.0,
    79: 21.1,
    80: 20.2,
    81: 19.4,
    82: 18.5,
    83: 17.7,
    84: 16.8,
    85: 16.0,
    86: 15.2,
    87: 14.4,
    88: 13.7,
    89: 12.9,
    90: 12.2,
    91: 11.5,
    92: 10.8,
    93: 10.1,
    94: 9.5,
    95: 8.9,
    96: 8.4,
    97: 7.8,
    98: 7.3,
    99: 6.8,
    100: 6.4,
    101: 6.0,
    102: 5.6,
    103: 5.2,
    104: 4.9,
    105: 4.6,
    106: 4.3,
    107: 4.1,
    108: 3.9,
    109: 3.7,
    110: 3.5,
    111: 3.4,
    112: 3.3,
    113: 3.1,
    114: 3.0,
    115: 2.9,
    116: 2.8,
    117: 2.7,
    118: 2.5,
    119: 2.3,
    120: 2.0,
}

# The first birth year whose required withdrawals start at 75.
FIRST_BIRTH_YEAR_STARTING_AT_75 = 1960


def rmd_start_age(birth_year: int) -> int:
    """The age at which someone's required withdrawals start.

    This is the "applicable age" of 26 USC 401(a)(9)(C)(v):

    - Born 1951 through 1958: 73 (26 CFR 1.401(a)(9)-2(b)(2)(iv)).
    - Born in 1959: 73. This rests on a proposed rule, 1.401(a)(9)-2(b)(2)(v)
      (FR Doc. 2024-14543, July 19, 2024). Both clauses of the statute cover
      this year, because someone born in 1959 reaches 73 before 2033 and 74
      after 2032.
    - Born in 1960 or later: 75 (26 CFR 1.401(a)(9)-2(b)(2)(vi)).

    Someone born before 1951 started under earlier law. They are past 73 in
    any year Eggnest models, so 73 gives the right answer for them too.
    """
    return 75 if birth_year >= FIRST_BIRTH_YEAR_STARTING_AT_75 else 73


def calculate_rmd(account_balance: float, age: int, birth_year: int) -> float:
    """
    Calculate Required Minimum Distribution for a given age.

    Args:
        account_balance: Total balance in traditional (tax-deferred) accounts
        age: Current age of the account holder
        birth_year: The holder's birth year, which sets their start age

    Returns:
        Required minimum distribution amount. Returns 0 before the start age.
    """
    if age < rmd_start_age(birth_year):
        return 0.0

    if account_balance <= 0:
        return 0.0

    # Get distribution period, use max age if beyond table
    distribution_period = UNIFORM_LIFETIME_TABLE.get(age, UNIFORM_LIFETIME_TABLE[120])

    return account_balance / distribution_period


def get_rmd_factor(age: int, birth_year: int) -> float:
    """
    Get the RMD withdrawal factor (1 / distribution period) for an age.

    Args:
        age: Current age
        birth_year: The holder's birth year, which sets their start age

    Returns:
        Factor to multiply by account balance to get RMD.
        Returns 0 before the start age.
    """
    if age < rmd_start_age(birth_year):
        return 0.0

    distribution_period = UNIFORM_LIFETIME_TABLE.get(age, UNIFORM_LIFETIME_TABLE[120])
    return 1.0 / distribution_period
