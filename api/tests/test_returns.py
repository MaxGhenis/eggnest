"""Tests for returns module with separate price and dividend returns."""

import numpy as np
import pytest

from eggnest.returns import (
    BND_TOTAL_RETURNS,
    FUND_ARRAYS,
    FUND_SERIES,
    RETURNS_ARRAY,
    SP500_DIVIDEND_ARRAY,
    SP500_PRICE_ARRAY,
    SP500_YEARS,
    TREASURY_RETURNS,
    TREASURY_YIELDS,
    VT_TOTAL_RETURNS,
    circular_block_indices,
    generate_blended_returns,
    generate_fund_returns,
    generate_returns,
    get_blended_historical_series,
    get_historical_stats,
    get_return_arrays,
)


def test_generate_blended_returns_returns_tuple():
    """generate_blended_returns should return (price_growth, dividend_yields)."""
    price_ret, div_ret = generate_blended_returns(
        n_simulations=100,
        n_years=10,
        stock_allocation=0.8,
    )
    assert isinstance(price_ret, np.ndarray)
    assert isinstance(div_ret, np.ndarray)
    assert price_ret.shape == (100, 10)
    assert div_ret.shape == (100, 10)


def test_price_and_dividend_separate():
    """Price returns and dividends should be separate, not double-counted."""
    price_ret, div_ret = generate_blended_returns(
        n_simulations=1000,
        n_years=30,
        stock_allocation=1.0,
        stock_index="sp500",
    )

    # Price returns can be negative
    assert np.any(price_ret < 0)

    # Dividend returns should always be positive (or at least non-negative)
    assert np.all(div_ret >= 0)

    # Mean dividend yield should be around 2-5% historically
    mean_div = np.mean(div_ret)
    assert 0.01 < mean_div < 0.10


def test_vt_bnd_indexes():
    """VT and BND indexes should work."""
    price_ret, div_ret = generate_blended_returns(
        n_simulations=100,
        n_years=10,
        stock_allocation=0.6,
        stock_index="vt",
        bond_index="bnd",
    )
    assert price_ret.shape == (100, 10)
    assert div_ret.shape == (100, 10)


def test_get_return_arrays_alignment():
    """Return arrays should be aligned to same length when mixing indexes."""
    stock_price, stock_div, bond_price, bond_div = get_return_arrays(
        stock_index="vt",
        bond_index="bnd",
    )

    # All should have same length
    assert len(stock_price) == len(stock_div)
    assert len(stock_price) == len(bond_price)
    assert len(stock_price) == len(bond_div)


def test_nominal_returns_not_inflation_adjusted():
    """S&P 500 nominal returns should include years with >30% returns."""
    # In nominal terms, 1954 had ~52% total return
    total_returns = SP500_PRICE_ARRAY + SP500_DIVIDEND_ARRAY
    assert np.max(total_returns) > 0.40  # Should have some very high nominal years


@pytest.mark.parametrize(
    ("fund", "total_returns"),
    [
        ("vt", VT_TOTAL_RETURNS),
        ("bnd", BND_TOTAL_RETURNS),
        ("treasury", TREASURY_RETURNS),
    ],
)
def test_fund_components_sum_to_nominal_total(fund, total_returns):
    price, dividend = FUND_ARRAYS[fund]
    expected = [total_returns[year] for year in sorted(total_returns)]
    np.testing.assert_allclose(price + dividend, expected, rtol=0, atol=1e-16)


def test_sp500_dividend_range():
    assert np.all(SP500_DIVIDEND_ARRAY >= 0)
    # Data snapshot: 1950 is the only year with a dividend return above 10%.
    above_ten_percent = SP500_DIVIDEND_ARRAY > 0.10
    np.testing.assert_array_equal(SP500_YEARS[above_ten_percent], [1950])
    np.testing.assert_array_equal(SP500_DIVIDEND_ARRAY[above_ten_percent], [0.1003])


def test_treasury_stats_count_income_once():
    assert get_historical_stats()["treasury_mean"] == pytest.approx(
        np.mean(list(TREASURY_RETURNS.values())), rel=0, abs=1e-16
    )


def test_sp500_treasury_historical_blend_counts_income_once():
    years, price, dividend = get_blended_historical_series(0.6, "sp500", "treasury")
    np.testing.assert_array_equal(years, SP500_YEARS)
    treasury_total = np.array([TREASURY_RETURNS[year] for year in years])
    treasury_yield = np.array([TREASURY_YIELDS[year] for year in years])
    np.testing.assert_allclose(
        price + dividend, 0.6 * RETURNS_ARRAY + 0.4 * treasury_total, rtol=0, atol=1e-16
    )
    np.testing.assert_array_equal(
        dividend, 0.6 * SP500_DIVIDEND_ARRAY + 0.4 * treasury_yield
    )


@pytest.mark.parametrize(("stock", "bond"), [("sp500", "bnd"), ("vt", "treasury")])
def test_get_return_arrays_aligns_calendar_years(stock, bond):
    expected = [
        [series[year] for year in range(2008, 2025)]
        for fund in (stock, bond)
        for series in FUND_SERIES[fund]
    ]
    np.testing.assert_array_equal(get_return_arrays(stock, bond), expected)


_RETURN_GENERATORS = pytest.mark.parametrize(
    ("generate", "kwargs", "history"),
    [
        (generate_fund_returns, {"fund": "vt"}, FUND_ARRAYS["vt"]),
        (generate_fund_returns, {"fund": "bnd"}, FUND_ARRAYS["bnd"]),
        (
            generate_blended_returns,
            {"stock_allocation": 0.6},
            get_blended_historical_series(0.6, "vt", "bnd")[1:],
        ),
        (generate_returns, {}, FUND_ARRAYS["sp500"]),
    ],
    ids=["vt", "bnd", "blended", "sp500"],
)


@_RETURN_GENERATORS
@pytest.mark.parametrize("block_size", [0, -1, pytest.param(None, id="n+1")])
def test_block_bootstrap_rejects_invalid_block_size(
    generate, kwargs, history, block_size
):
    n_historical = len(history[0])
    if block_size is None:
        block_size = n_historical + 1
    with pytest.raises(
        ValueError, match=rf"block_size.*1 and {n_historical}\b.*history"
    ):
        generate(
            n_simulations=1,
            n_years=n_historical + 2,
            method="block_bootstrap",
            block_size=block_size,
            **kwargs,
        )


@_RETURN_GENERATORS
def test_bootstrap_keeps_seeded_draws(generate, kwargs, history):
    indices = np.random.default_rng(42).integers(0, len(history[0]), size=(2, 7))
    price, dividend = generate(
        n_simulations=2,
        n_years=7,
        method="bootstrap",
        rng=np.random.default_rng(42),
        **kwargs,
    )
    np.testing.assert_array_equal(price, history[0][indices])
    np.testing.assert_array_equal(dividend, history[1][indices])


@_RETURN_GENERATORS
def test_block_bootstrap_weights_each_year_equally(generate, kwargs, history):
    n = len(history[0])
    price, dividend = generate(
        n_simulations=2_000 * n,
        n_years=5,
        method="block_bootstrap",
        rng=np.random.default_rng(42),
        **kwargs,
    )
    # Each path is one block. Both components together tell apart years with
    # identical price returns.
    blocks, draws = np.unique(
        np.stack((price, dividend), axis=-1), axis=0, return_counts=True
    )
    assert len(blocks) == n
    for year in zip(*history, strict=True):
        assert np.count_nonzero((blocks == year).all(axis=-1)) == 5
    # Every year sits in five blocks, so years weigh the same only if blocks
    # are drawn equally often. A 10% gap is 4.6 standard deviations here.
    np.testing.assert_allclose(draws, 2_000, rtol=0.1)


def test_every_block_in_a_path_starts_uniformly_and_independently():
    n, size, n_blocks = 17, 5, 4
    indices = circular_block_indices(
        n_simulations=2_000 * n,
        n_years=size * n_blocks,
        n_historical=n,
        block_size=size,
        rng=np.random.default_rng(42),
    )
    starts = indices[:, ::size]
    for block in range(n_blocks):
        draws = np.bincount(starts[:, block], minlength=n)
        np.testing.assert_allclose(draws, 2_000, rtol=0.1)
    for block in range(1, n_blocks):
        # Each pair of starts should come up about 118 times. A gap of 60%
        # is 6.5 standard deviations.
        pairs = np.bincount(starts[:, block - 1] * n + starts[:, block], minlength=n**2)
        np.testing.assert_allclose(pairs, 2_000 / n, rtol=0.6)


_BLOCK_SEED = 208  # Starts at 15 and 16 in the 17-year history, so both blocks wrap.
_SHORT_HISTORY_BLOCKS = [
    pytest.param(len(VT_TOTAL_RETURNS), id="full-history"),
    pytest.param(5, id="partial-last-block"),
]


def _block_indices(n_historical, block_size):
    """Replay one full block and the first two years of the next block."""
    rng = np.random.default_rng(_BLOCK_SEED)
    # Circular blocks can start in any year, even for a full-history block.
    first, second = rng.integers(0, n_historical, size=2)
    return np.r_[first : first + block_size, second : second + 2] % n_historical


@pytest.mark.parametrize("fund", ["vt", "bnd"])
@pytest.mark.parametrize("block_size", _SHORT_HISTORY_BLOCKS)
def test_generate_fund_returns_block_bootstrap(fund, block_size):
    fund_price, fund_dividend = FUND_ARRAYS[fund]
    indices = _block_indices(len(fund_price), block_size)
    price, dividend = generate_fund_returns(
        fund,
        n_simulations=1,
        n_years=len(indices),
        method="block_bootstrap",
        block_size=block_size,
        rng=np.random.default_rng(_BLOCK_SEED),
    )
    np.testing.assert_array_equal(price, [fund_price[indices]])
    np.testing.assert_array_equal(dividend, [fund_dividend[indices]])


@pytest.mark.parametrize("block_size", _SHORT_HISTORY_BLOCKS)
def test_generate_blended_returns_block_bootstrap(block_size):
    _, expected_price, expected_dividend = get_blended_historical_series(
        0.6, "vt", "bnd"
    )
    indices = _block_indices(len(expected_price), block_size)
    price, dividend = generate_blended_returns(
        n_simulations=1,
        n_years=len(indices),
        stock_allocation=0.6,
        method="block_bootstrap",
        block_size=block_size,
        rng=np.random.default_rng(_BLOCK_SEED),
    )
    np.testing.assert_array_equal(price, [expected_price[indices]])
    np.testing.assert_array_equal(dividend, [expected_dividend[indices]])


def test_generate_returns_block_bootstrap_full_history():
    n_historical = len(SP500_YEARS)
    price, dividend = generate_returns(
        n_simulations=1,
        n_years=n_historical + 2,
        method="block_bootstrap",
        block_size=n_historical,
        rng=np.random.default_rng(_BLOCK_SEED),
    )
    indices = _block_indices(n_historical, n_historical)
    np.testing.assert_array_equal(price, [SP500_PRICE_ARRAY[indices]])
    np.testing.assert_array_equal(dividend, [SP500_DIVIDEND_ARRAY[indices]])


def _wrapped_indices(n_historical, seed):
    # A path longer than the history wraps for every possible starting year.
    start = np.random.default_rng(seed).integers(0, n_historical, size=1)[0]
    return (start + np.arange(n_historical + 2)) % n_historical


def test_generate_returns_historical_wraps():
    seed = 292
    indices = _wrapped_indices(len(SP500_YEARS), seed)
    price, dividend = generate_returns(
        n_simulations=1,
        n_years=len(indices),
        method="historical",
        rng=np.random.default_rng(seed),
    )
    np.testing.assert_array_equal(price, [SP500_PRICE_ARRAY[indices]])
    np.testing.assert_array_equal(dividend, [SP500_DIVIDEND_ARRAY[indices]])


def test_generate_blended_returns_historical_wraps():
    _, expected_price, expected_dividend = get_blended_historical_series(
        0.6, "vt", "bnd"
    )
    seed = 7
    indices = _wrapped_indices(len(expected_price), seed)
    price, dividend = generate_blended_returns(
        n_simulations=1,
        n_years=len(indices),
        stock_allocation=0.6,
        method="historical",
        rng=np.random.default_rng(seed),
    )
    np.testing.assert_array_equal(price, [expected_price[indices]])
    np.testing.assert_array_equal(dividend, [expected_dividend[indices]])
