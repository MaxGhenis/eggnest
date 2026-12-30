# UK Axiom rules engine integration

The UK simulator can compute UK income tax and National Insurance, and a
Pension Credit screen, from statute encodings via the
[Axiom rules engine](https://github.com/TheAxiomFoundation/axiom-rules-engine)
and [rulespec-uk](https://github.com/TheAxiomFoundation/rulespec-uk). The
Pension Credit screen carries citations to the legislation behind it (from
the engine's explain traces); the tax backend's numbers do not yet carry
per-number citations in the API response.

## Enabling

The backend targets axiom-rules-engine **v0.2.x** and a rulespec-uk
checkout. `api/scripts/install_axiom.sh` installs the pinned pair, v0.2.2 and
`932390f`, on Linux x86_64 and prints the first two variables below. CI and the
Modal image both run it.

```bash
export EGGNEST_AXIOM_ENGINE_BIN=/path/to/axiom-rules-engine   # v0.2.x release binary
export EGGNEST_RULESPEC_UK_ROOT=/path/to/rulespec-uk          # directory named rulespec-uk
export EGGNEST_UK_TAX_ENGINE=axiom   # optional: switch the tax backend
```

The engine is strict about the checkout: the path must be the canonical,
absolute path to a real directory named exactly `rulespec-uk` (no symlink,
no macOS `/tmp` alias), with no `legislation/`, `statutes/` or similar
directories at its top level. `axiom_uk.rulespec_uk_root()` resolves the
path and reports the backend unavailable otherwise, and `available()` also
asks the engine for its capabilities (artifact format 2, version 0.2.x).
The adapter compiles each rule module once per process with
`compile --program <root>/uk/<module> --rulespec-root <root>`.

With the first two variables set, every UK simulation carries a Pension
Credit screen, whichever tax backend is selected. The result names the
backend that computed the tax (`metadata.tax_engine`), and the core
envelope's `assumptions.tax_engine`, `sources` and
`reproducibility.tax_engine_versions` list the engines that ran, with the
Axiom engine release and the rulespec-uk commit when Axiom was used. Both API jobs in
`.github/workflows/ci.yml` run `install_axiom.sh` and set
`EGGNEST_REQUIRE_AXIOM=1`, which makes `test_axiom_uk.py` fail rather than skip
if the engine is missing.

## What the engine computes

Tax (with `EGGNEST_UK_TAX_ENGINE=axiom`):

- Income tax bands and band tax, with the basic rate limit as an encoded
  parameter and the higher rate limit derived per s.10(5A) (ITA 2007 s.10)
- Personal allowance with the £100k taper (ITA 2007 s.35)
- Starting rate for savings (ITA 2007 s.12) and the personal savings
  allowance tiers (ITA 2007 s.12B)
- Dividend stacking and rates structure with the dividend nil rate
  (ITA 2007 ss.13, 13A)
- Class 1 employee NI (SSCBA 1992 s.8)

Pension Credit (always, when the engine is configured):

- Standard minimum guarantee for a single claimant (SI 2002/1792 reg 6)
- Income deemed from capital: £1 a week for each £500, or part, above
  £10,000 (SI 2002/1792 reg 15(6))
- Guarantee credit (State Pension Credit Act 2002 s.2)

Values still supplied as cited runtime inputs from
`api/eggnest/data/axiom_uk_parameters.yaml`: the income tax rates (ITA s.6
in rulespec-uk is still deferred), the dividend rates (see the upstream
issue below), the 0% starting rate for savings, and the NI weekly
thresholds (an explicit annual-equivalence convention).

Computed in eggnest, with citations, because rulespec-uk has no encoding:

- The order in which the Personal Allowance comes off income: the one that gives
  the least tax (ITA 2007 s.25(2)), and from 2027/28 non-savings income first
  (s.25(3A)). The engine charges up to four splits a person-year and the backend
  keeps the lowest tax; `allowance_splits` in `api/eggnest/axiom_uk.py` says why
  four are enough and which test checks it.
- State Pension age, from Pensions Act 1995 Sch 4 Pt I para 1 as amended
  (`api/eggnest/state_pension_age.py`, schedule in
  `api/eggnest/data/state_pension_age.json`, checked against the
  legislation.gov.uk text of 2026-09-29; the tests compare it with every
  enacted table row). It sets the Pension Credit qualifying age (SPC Act
  2002 s.1(6)) and ends employee NI on earnings after it (SSCBA 1992
  s.6(3)) in both tax backends. The simulator knows only a whole-year age,
  so it takes the person's birthday to be the run date.

## The Pension Credit screen

For up to 500 evenly spaced simulated paths, in every year a path is alive
from the qualifying age (pro rata in the year it is reached), the screen
counts income as State Pension Credit does and asks the engine for the
guarantee credit:

- **Counted:** State Pension in full, including a deferred one from the
  qualifying age (reg 18(1)); pension drawdown in full, tax-free cash
  included (SPC Act s.16(1)(f), with DWP's DMG 85456 and 85476 treating
  regular drawdown as income); earnings less half of pension
  contributions (reg 17A(4A)) and £5 a week (Sch VI para 5(a)); less the
  income tax and NI payable (reg 17(10)); plus reg 15(6) deemed income on
  ISA and GIA balances at the start of the year. A pension pot counts as the
  annuity it could buy, less what is drawn from it (reg 18(2)-(3); DMG 85460), at
  the Government Actuary's Department rate that the drawdown calculator uses, for
  the person's age that year. We use 5.25% as a fixed example. The official
  yield changes each month and can change the answer near the cutoff for
  credit. No tax comes off that assumed income. Under regulation 24A we
  round weekly income down and the weekly guarantee up to pennies before
  checking entitlement. Only then do we convert awards to today's money.
- **Not counted:** actual dividends and interest on savings, which Sch IV
  para 18 disregards (the savings count as capital instead), and the SIPP
  pot, which is not capital (Sch V para 22).
- **Not modeled:** savings credit, housing costs, couples. Each year is valued as if
  the person claimed then. DWP values a pot again only after a withdrawal of
  capital, income above the assumed amount, or a request (DMG 85458), so for an
  untouched pot it can keep an earlier, lower figure.

Each simulated year's nominal income and capital are compared with today's
minimum guarantee (reg 6 in rulespec-uk has a single, current rate) raised by
that path's prices since the first year. Social Security Administration Act 1992
s.150A(1)(d) uprates the guarantee by the same rule as the State Pension, so the
two keep their places. The £10,000 and £500 of reg 15(6) stay as they are. The
credit is then put back in today's money.

The result reports the share of screened paths with credit indicated
(overall and by age), the median credit by age where indicated, the
median credit across every indicated path-year at its full-year rate
(`median_annual_amount`, which the card quotes), the median first age,
and the qualifying age. A plan that ends before the qualifying age
returns `status: "under_qualifying_age"`. The screen is never added to
spendable income or to success rates.

## Parity status

`api/scripts/uk_engine_parity.py` compares the Axiom and PolicyEngine tax
backends across a 72-case grid for 2025/26 and exits non-zero on any difference
over £1. With engine v0.2.2 and rulespec-uk `932390f`, **all 72 agree to the
pound**.

policyengine-uk-compiled alone departs from the law in ways that
`api/eggnest/tax_uk.py` and the simulator put right:

1. It imputes a State Pension at State Pension age. The simulator switches that
   off.
2. It charges employee NI at every age. The simulator stops it at State Pension
   age.
3. It sets the Personal Allowance against non-savings income, then savings, then
   dividends. ITA 2007 s.25(2) takes the order that saves most, and from 2027/28
   s.25(3A) takes non-savings income first. `split_allowance` picks the order,
   and the engine charges the non-savings income left with its own allowance
   switched off. It covers Scottish rates, which the Axiom backend doesn't.
4. It takes the dividend nil rate off the top slice of dividends. ITA 2007 s.13A
   gives it to the first £500, which matters where dividends cross £50,270 or
   £125,140 of income.
5. It sizes the savings allowance on non-savings income alone. S.12B(8) counts
   savings and dividends above the limits too.

Because of 4 and 5, `tax_uk.py` charges savings and dividends itself, at the
engine's rates and limits, and the engine charges non-savings income and NI. The
order that saves most in law need not save most in the engine, and choosing by
one while charging by the other made tax jump by up to £125 as a pension rose.
For £9,360 of pension, £3,000 of interest and £3,210 of dividends in 2025/26, the
tax falls from £218.75 to nothing. For £50,000 of pension and £5,000 of
dividends, it rises from £8,937.25 to £8,967.62.

6. From 2026/27 its limits and dividend rates are out of date. It has the 2025/26
   Scottish bands for 2026/27 and projects them with prices for 2027/28. It raises
   the income tax and National Insurance limits from 2028/29, though Finance Act
   2026 s.10 holds the Personal Allowance at £12,570 and the basic rate limit at
   £37,700 through 2030/31, which holds the higher rate limit at £125,140 (ITA 2007
   s.10(5A)), and announced policy holds the National Insurance limits until April
   2031. It has the 2025/26 dividend rates too. `tax_uk.py` puts the figures in
   `api/eggnest/data/uk_tax_years.yaml` in place of all of these. That file cites
   each one and says whether it is law, announced, proposed or assumed.
7. The engine has one set of limits per run. Each simulated year uses the tax
   year containing its first day, starting on 6 April. From 2031/32 each path
   raises the previous year's rounded limits when prices rise. We round the
   Personal Allowance and the savings starting limit up to £10 and the basic
   limit up to £100 (ITA 2007 ss.57 and 21). At 2.5%, £12,570 becomes £12,890 and
   £37,700 becomes £38,700. The higher rate limit is twice the allowance plus
   £100,000 (s.10(5A)). The taper threshold, £500 dividend amount and savings
   allowances stay fixed. We apply the engine's rates to these bands in
   nominal pounds. We assume Scottish bands rise with prices except for the
   top threshold, which follows the UK one. For National Insurance we scale
   pay and contributions to model limits rising with prices as announced
   (explanatory memorandum to SI 2026/231, para 5.1). A run starting after
   the freeze takes the last set limits as its starting amounts.

Differences that remain:

- The Axiom backend ignores region, so it has no Scottish or Welsh rates.
- Axiom refuses tax calculations after 2030/31 because it cannot hold the
  taper threshold and dividend and savings allowances fixed while raising
  other limits. The Pension Credit screen still works with the default backend.
- policyengine-uk-compiled leaves out s.35(3)'s rounding of a tapered allowance
  up to a pound, worth up to 65p, or 67p at Scottish rates.
- Its savings rates stay at 20%, 40% and 45%. Finance Act 2026 s.5 set 22%, 42%
  and 47% for 2027/28, and Budget 2026 then announced 24%, 44% and 49% from 6 April
  2027, to be enacted in Finance Bill 2026-27. The simulator passes no interest, so
  this affects only code that calls `calculate_uk_tax` with some.
- The simulator doesn't tax interest on gilts held outside an ISA or a pension,
  though the law does (ITTOIA 2005 s.369). Its gilt returns are total returns, with
  no split between interest and price changes.
- Neither backend has the Pension Tax Allowance that Budget 2026 announced for
  people over State Pension age in 2027/28 to 2029/30, which isn't law yet.

Upstream issue to track: rulespec-uk's ITA s.8 encoding dates the Finance
Act 2026 dividend rates (10.75%/35.75%) from 2024-04-06, while Finance Act
2026 s.4 applies them from 2026-27. Until upstream corrects the dating,
eggnest feeds dividend rates by year from its cited values file: 8.75%/33.75%
through 2025-26 and 10.75%/35.75% from 2026-27.

## WASM feasibility

The engine core compiled for `wasm32-unknown-unknown`
(`cargo check --target wasm32-unknown-unknown --lib`) when checked on
2026-06-10; not re-checked on v0.2.x. A client-side UK calculator (engine
plus compiled rulespec artifacts shipped to the browser) would remove cold
starts and server cost for the UK simulator; the remaining work is a
wasm-bindgen interface and artifact bundling.

## Deployment note

The Modal image in `api/modal_app.py` installs the engine and rulespec-uk with
the same script and sets the two variables, so an API deployed from it answers
the UK drawdown calculator and returns the `pension_credit` screen, which the
UK simulator page then shows. The image leaves `EGGNEST_UK_TAX_ENGINE` unset:
PolicyEngine still computes the simulator's tax.

The API is deployed by hand, so production can run older code than `main`. To
see what is live, post a `uk_retirement` scenario that reaches Pension Credit
age, such as one from age 70 to 71, to `/core/simulate`. Once an image with a
working engine is live, `pension_credit.status` is `screened` and
`reproducibility.tax_engine_versions` lists `axiom-rules-engine` and
`rulespec-uk`. If `pension_credit` is missing, the engine or rulespec-uk is
missing or doesn't work. The logs say `Pension Credit screen skipped` if the
engine reports an error while it screens. They say nothing if the engine can't
start, is a version we don't support, or can't find rulespec-uk. With
PolicyEngine computing the tax, as deployed, a scenario that ends before that
age lists neither version, engine or no engine, because nothing was screened.
Until a working engine is live the homepage must not mention Pension Credit
screening.
