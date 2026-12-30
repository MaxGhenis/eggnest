# One-year US drawdown calculator

The calculator answers one question for one household in one tax year: if we
take this much from this account in 2026, what do we keep after taxes and any
benefits we lose? It also shows what the draw adds to the household's Medicare
premiums in 2028 and whether it covers each person's required minimum
distribution.

It covers a single filer or a married couple filing jointly, everyone 65 or
older by the end of 2026, drawing from a traditional IRA or 401(k), a Roth IRA,
taxable investments or cash. It runs at `/us-drawdown` in the app, through
`POST /core/simulate` and through the CLI, and all three return the same
`eggnest.core` envelope. `GET /programs` lists it as `us_drawdown_year`.

```bash
cd api
uv run eggnest core run scenario.yaml --engine us_drawdown_year --output-format envelope
```

```yaml
# scenario.yaml
state: NC
filing_status: single
you:
  birth_year: 1952
  social_security: 24000
  traditional_balance: 250000
cash_savings: 15000
draw_source: traditional
draw_amount: 30000
```

`api/eggnest/models_us_drawdown.py` documents every input and output. Every
amount of money comes in rounded to the cent, half a cent up, on the decimal
it prints as, which is what the page's fields show: 1.005 becomes $1.01 and
0.125 becomes 13 cents (`api/eggnest/money.py`).

PolicyEngine-US holds amounts as 32-bit floats (policyengine-core 3.49.43 maps
float variables to `numpy.float32`), inputs and results alike, so it doesn't
see every cent. Below $131,072 neighbouring float32 values sit at most 1/128
of a dollar apart, so each cent reaches it as its own value, within 0.4
cents. From $131,072 to $262,144 they sit 1/64 of a dollar apart: the engine
sees a draw up to 0.75 cents off, and two draws a cent apart can reach it as
one ($250,000.01 and $250,000.02 both arrive as $250,000.015625). The spacing
doubles at each power of two above that: 3.125 cents from $262,144, 25 cents
from $2,097,152 and $2 from $16,777,216. From $33,554,432 it is $4 or more,
and the bands took that rounding for changes of rate: a Texas pension of $35
million came back with 1,875 of them. So a household's income for the year,
with its withdrawals, Roth conversions and the draw, can total $25 million at
most, the household calculator's own limit. A sale of investments counts its
gain and a cash draw counts nothing. Balances can still go up to $100 million
each. The spacing is $1 from $8,388,608 and $2 from $16,777,216, and tax adds
up several rounded amounts. So at draws that take income that high, a change
of rate has to move tax $4 or $8 off a straight line, not $2, to get a band of
its own (`drawdown_us._band_series`). Smaller draws in the same sweep keep $2.
The calculator still asks for each draw at a whole cent and adds the draw
itself to money to spend; only what PolicyEngine-US figures from it sees the
rounded draw.

## What decides each number

PolicyEngine-US computes every tax and benefit, and Eggnest holds no tax or
benefit formulas here. It changes two PolicyEngine-US parameters
(`us_year_engine.rule_changes`): the income New York's pension exclusion covers
and SSI's unearned income sources, for reasons given below. If a release moves
either list, the calculator stops until someone reviews the change.
`api/eggnest/us_year_engine.py` builds one PolicyEngine-US household per draw
amount in a single simulation and decides what each household's inputs hold.
`api/eggnest/drawdown_us.py` chooses the draw amounts and reads the results.

| Draw | What PolicyEngine-US receives |
| --- | --- |
| Traditional IRA | The owner's `taxable_ira_distributions` |
| Traditional workplace plan, such as a 401(k) or 403(b) | The owner's `taxable_401k_distributions` |
| Roth IRA | The owner's `tax_exempt_ira_distributions`, which add no federal tax and no Medicare income |
| Taxable investments | `long_term_capital_gains` on the gain share of each sale; the rest returns what the household paid, and PolicyEngine-US never sees it |
| Cash | Nothing, since spending savings adds no income |

### Housing and medical costs

The optional group starts at zero with heating or cooling unchecked.
Enter household totals. Eggnest multiplies monthly rent, mortgage payments
and medical bills by 12. It sends rent, yearly property tax and medical
costs beyond Medicare premiums once, on the first person, as `rent`,
`real_estate_taxes` and `other_medical_expenses`. The SNAP unit gets
`mortgage_payments`, yearly `homeowners_insurance` and the yes or no answer
`has_heating_cooling_expense`. Only check it for a separate bill. Enter
principal and interest without any tax or insurance collected by the lender.
Eggnest infers ownership with a mortgage from a payment, rental from rent,
and outright ownership from property tax or insurance alone.

PolicyEngine-US applies SNAP deductions, state credits and federal deductions.
These bills don't come off money to spend. With the group empty, the page
warns when SNAP pays or the household passes the asset or categorical test.
Shelter and medical costs can raise SNAP and make the loss on a draw larger
or smaller (#81, 7 CFR 273.9(d)(3) and (6)).

### Retirement accounts

A traditional draw's `draw_account` says which kind of account it comes from,
`ira` (the default) or `workplace_plan`. Each person's other traditional
withdrawals have their own `other_withdrawals_account`, since they can come from
a different account than the draw; the calculator adds them to the same two
variables. PolicyEngine-US's rules treat 401(k) and 403(b) withdrawals alike, so
`taxable_401k_distributions` stands for both, and some states treat them unlike
IRA withdrawals: Maryland's pension subtraction (Md. Code Tax-Gen. 10-209) and
Rhode Island's retirement income subtraction (R.I. Gen. Laws 44-30-12(c)(9))
cover workplace plans but not IRAs.

New York goes the other way. Its exclusion of up to $20,000 covers a withdrawal
from an IRA whether or not it is one of a series. It treats a self-employed
person's own plan, such as a Keogh, the same way, unless special lump-sum
averaging taxes the payment or the money went in after retirement. It covers a
payment from an employer's plan only when it is one of a series of periodic
payments (N.Y. Tax Law 612(c)(3-a); 20 NYCRR 112.3(c)(2)(i)(b), (ii); Form
IT-201-I).
PolicyEngine-US gives it to every `taxable_401k_distributions`, so the
calculator takes that variable out of the list
(`gov.states.ny.tax.income.agi.subtractions.pension_exclusion.sources`) and
taxes every workplace withdrawal as a one-off: a $50,000 one takes a single
filer born in 1959 from $1,023 of New York tax to $2,103. The form doesn't tell
a self-employed person's plan from an employer's. A caveat says that regular
payments, and one-off payments from a self-employed person's plan, can get the
exclusion, and that New York leaves out what is paid for government service
from the federal Thrift Savings Plan or a plan a New York government employer
paid into (N.Y. Tax Law 612(c)(3); 20 NYCRR 112.3(c)(1)(i); TSB-A-17(1)I).
Another says the exclusion doesn't cover an annuity bought outside a retirement
plan (20 NYCRR 112.3(c)(2)(i)(c)), though the calculator applies it to all of
`pension_income`. A Roth conversion keeps the exclusion, which covers money
converted from a traditional IRA (TSB-M-98(7)I). The form doesn't ask which
account a conversion comes from, so a caveat says New York taxes a one-off
conversion from an employer's plan in full.

Each person's `pension_income` goes to PolicyEngine-US's
`taxable_private_pension_income` and `government_pension_income` to
`taxable_public_pension_income`, which gets the relief a state gives some
pensions. States favor different pensions, so the form's hint and the API's
field description say which ones go in `government_pension_income`; every other
pension and annuity goes in `pension_income`.

| State | What goes in `government_pension_income` |
| --- | --- |
| Alabama | Any defined benefit pension, public or private (Ala. Admin. Code 810-3-19-.04) |
| Idaho | A CSRS or older Foreign Service annuity, military retired pay, a pension from Idaho's firefighters' fund or a closed city police fund, or a retired Idaho city police officer's PERSI pension for work outside Social Security (the Tax Commission says PERSI's Base Plan doesn't qualify) (Idaho Code 63-3022A(1)) |
| Massachusetts | A federal, Massachusetts or local pension, or one from another state that has no income tax or doesn't tax Massachusetts's public pensions (Mass. Department of Revenue) |
| Minnesota | Military retired pay (Minn. Stat. 290.0132 subd. 21, which exempts it unless the person claims Minnesota's credit for past military service), or a pension from government work that didn't pay into Social Security or from another state that exempts Minnesota's pensions (subd. 34(c)) |
| Missouri | Any state's government pension (Mo. Rev. Stat. 143.124) |
| Nebraska | A federal CSRS annuity or military retired pay (Neb. Rev. Stat. 77-2716(15), (20)) |
| New York | A federal, New York or local pension, or one from the District of Columbia or a US territory (N.Y. Tax Law 612(c)(3)) |
| Elsewhere | A federal pension, or one from the household's own state or its local governments |

In Alabama the box makes no difference to the tax: PolicyEngine-US 2.239.25
exempts `pension_income` too, though Alabama exempts defined benefit plans only
(Ala. Admin. Code 810-3-19-.04). So it shows no tax on an annuity or a defined
contribution pension that Alabama taxes, and a caveat says so.

The wrong box changes the state tax: another state's $50,000 pension entered as
a government pension takes New York's tax for a single filer born in 1959 from
$1,023 to nothing (N.Y. Tax Law 612(c)(3), (3-a)).

Four states' rules on pensions, IRA withdrawals and workplace plan withdrawals
have been checked against their own law: Louisiana, Nebraska, New York and North
Carolina (`core.us_drawdown_year.CHECKED_PENSION_STATES`, whose comment lists
the sources). In any other state with an income tax, a caveat tells a household
with a pension, a traditional withdrawal or a Roth conversion that we haven't
checked them. Another caveat names exemptions the calculator doesn't apply:
North Carolina's cover government retirees with five years of service as of
August 12, 1989, money withdrawn or converted from the state's own 401(k) and
457 plans joined before that date, and military retired pay after 20 years of
service or a medical retirement (N.C. Gen. Stat. 105-153.5(b)(5), (5a)).
Louisiana exempts $12,000 a person from age 65, rising with prices from 2026
(La. R.S. 47:44.1(A)). PolicyEngine-US has $12,324 for 2026 and applies it to
pensions, IRA and workplace plan withdrawals and Roth conversions alike.
Nebraska leaves out a federal CSRS annuity (Neb. Rev. Stat. 77-2716(20)), which
PolicyEngine-US limits to `csrs_retirement_pay`, so for a Nebraska household the
calculator sets that to `government_pension_income` too.

The calculator counts each draw as spent evenly through the year and holds
savings at their January 1, 2026 balances for the whole year. So the resource
tests treat a withdrawal as still held, while money to spend counts it as
spent. SSI tests resources as of the first moment of each month and counts
money spent from the next month (20 CFR 416.1207(a); POMS SI 01110.600 B.2),
so a household that spends down below a limit could qualify for later months,
which the calculator doesn't show.

It puts each person's IRA and 401(k) balances into `ssi_countable_resources`,
since the owner can withdraw them (POMS SI 01120.210 B, D.2), along with the
household's cash and investments. SSA values a retirement fund at what the
owner could withdraw now, less any penalty for withdrawing early, with no
deduction for income tax (SI 01120.210 A.3). Everyone here is 65 or older, past
the IRS early-withdrawal tax (26 USC 72(t)(2)(A)(i)), and the calculator takes
no plan surrender charge, so it counts the whole balance. SSI's resource test
reads that figure, and so do PolicyEngine-US's asset tests for the Medicare
Savings Programs and Medicaid's senior and disability groups. That matches a
state that follows SSI's rules for retirement accounts, but not every state
does. SNAP's asset test reads bank, stock and bond assets and leaves
retirement accounts out.

California's Medi-Cal and Medicare Savings Programs, non-MAGI programs whose
asset test returned on January 1, 2026, follow ACWDL 02-51 for retirement
accounts (Medi-Cal Eligibility Division Information Letter 26-03). Once the
owner takes regular payments of principal and interest, systematic
withdrawals or required minimum distributions, California leaves the balance
out of savings, and from age 70½ any withdrawal does the same; a Roth IRA
needs regular payments of principal and interest at any age (ACWDL 02-51,
questions 8 to 11). California counts regular payments as income and a cash
lump sum as savings (question 4).
The calculator counts the whole balance and leaves withdrawals out of
SSI-method income, the reverse on both counts, and no PolicyEngine-US input
says whether an account pays out, so its Medi-Cal and Medicare Savings Program
results for a California household with a traditional or Roth balance can be
wrong either way: no coverage where California would leave the balance out,
or coverage where it would count the withdrawals as income. Zeroing the
balance alone would leave the second error and could overstate coverage. For
such a household the result's `coverage_notes` names both results with the
caveat that says so, and the page marks the Medi-Cal and Medicare Savings
Program rows, keeping both rows even where they read No, and their markers on
the chart. The page calls Medicaid Medi-Cal in California.

A wrong Medicare Savings Program answer also moves SNAP, which deducts the Part
B premium as a medical expense only when no program pays it (7 CFR
273.9(d)(3)(v)), and so money to spend. When SNAP pays at the chosen draw or
with no draw, the note's `figures` names both and its caveat says why.

A plan at a current employer that pays nothing until the owner leaves the job
is not a resource (POMS SI 01120.210 C.1). The calculator's traditional
balance doesn't tell such a plan apart, so it counts it; a caveat says so when
someone with a traditional balance has earnings.

For a married couple the calculator splits interest, dividends and the gain on
investments sold evenly between the spouses, as from accounts they hold
together. States that exclude retirement or investment income for each person,
such as Georgia's retirement exclusion (`ga_retirement_exclusion_person`, which
counts interest, dividends and capital gains), then apply each spouse's own
exclusion. Federal tax and SNAP read the couple's or household's total, so
the split leaves them as they were; SSI and the programs that follow its income
rules leave interest and dividends out (below). Cash and investment balances
sit with the first person. The SSI, Medicaid and Medicare Savings Program
resource tests add up the couple's resources, and so do most state programs
that read `ssi_countable_resources`. Seven PolicyEngine-US programs read one
spouse's own figure, at least in some cases, and only Colorado's Old Age
Pension (`co_oap_eligible`) can pay the calculator's households. The other
six pay only in a care setting or certified placement that the calculator
never sets: Maryland's Public Assistance to Adults (`md_paa_eligible`),
North Carolina's Special Assistance (`nc_sa_eligible`), Virginia's
Auxiliary Grant (`va_ag_eligible`), Ohio's Residential State Supplement
(`oh_rss`), South Dakota's supplemental care payment (`sd_ssp_care`) and
Iowa's State Supplementary Assistance in residential care
(`ia_ssa_eligible`). Colorado counts the couple's
resources together against its limit for a married client (9 CCR 2503-5
3.520.72 A), so for a Colorado couple with savings the page can show an Old
Age Pension that Colorado wouldn't pay; a caveat says so. Splitting the
savings evenly would make that worse, so they stay with the first person.
PolicyEngine-US also deems the other spouse's unearned income above the
$1,032 grant standard to the spouse it pays (`co_oap_deemed_income`; 9 CCR
2503-5 3.534 B), retirement-account withdrawals included, so that pension can
fall as the other spouse withdraws from a retirement account; the caveat says
that too where the other spouse has a retirement balance.

What someone receives for a resource is the resource in another form, not
income (20 CFR 416.1103(c), 416.1207(e); POMS SI 01110.600 B.4). Because SSI
counts retirement balances as resources, the calculator reads a withdrawal
from them the same way. That is Eggnest's reading: no regulation or POMS
section we found says it in words for an SSI claimant's own IRA or 401(k).
POMS says it for Trump Accounts, which it calls a type of traditional IRA (SI
01120.250 A): "Distributions of TA funds are not income, but a conversion of a
resource" (SI 01120.250 B.2). It says the same for a deemed spouse's or
parent's pension withdrawals (SI 01330.120 C.2, SI 01330.220 C.2).

SSI also leaves out interest and dividends earned on countable resources (42
USC 1382a(b)(23); 20 CFR 416.1124(c)(22); POMS SI 00830.500). The calculator
counts all the household's cash and investments as resources, so it leaves out
all the interest and dividends entered. A caveat asks for the savings behind
them when someone enters interest or dividends with no cash or investments.

PolicyEngine-US leaves interest and dividends out of SSI's income too, since
2.185.1. It leaves retirement accounts out of SSI resources and counts
`retirement_distributions` as SSI unearned income. To follow the rules that go
with counting the balances, the calculator runs PolicyEngine-US with those
taken out of SSI's unearned income sources
(`gov.ssa.ssi.income.sources.unearned`) from 2026 on.
Everything PolicyEngine-US builds on SSI's income follows that change, whether
it reads `ssi_unearned_income` itself or SSI's countable income or payment:

- SSI itself, including deeming between spouses;
- the Medicare Savings Programs (`msp_countable_income`), which use SSI's
  income method (42 USC 1396d(p)(1)(B));
- Medicaid's senior and disability groups
  (`medicaid_optional_senior_or_disabled_countable_income`) and its medically
  needy group (`is_medically_needy_for_medicaid`);
- the state supplements that can pay the calculator's households: Alaska's
  Adult Public Assistance; California's, Maine's, Massachusetts's,
  Michigan's, New Hampshire's, New Jersey's, New York's, Oklahoma's,
  Pennsylvania's, Rhode Island's and Vermont's state supplements; Minnesota
  Supplemental Aid; Nevada's optional state supplement; and Connecticut's
  state supplement, which here pays a couple but not a single person, whose
  rate needs rent the calculator doesn't ask for (`ct_ssp_shelter_allowance`).

Some programs that read SSI's income count interest and dividends all the same.
PolicyEngine-US adds them back (`ssi_gross_unearned_income`) for Connecticut's
and New Hampshire's supplements and Minnesota Supplemental Aid's gross income
test, and for Medicaid's senior and disability groups in the states that count
them (`medicaid_senior_or_disabled_unearned_income`). South Dakota's and
Wyoming's supplements go only to SSI recipients with no other income (ARSD
67:12:14:03(2); Eligibility Online Manual M1804), so any interest or dividends
stop them (`sd_ssp_independent`, which pools an eligible couple's income, and
`wy_ssp_eligible`, which reads each person's own). A retirement withdrawal
doesn't, since the calculator doesn't treat it as income.

Other state programs read SSI's income but pay only in a care facility, under
an approved care plan or placement, or to people PolicyEngine-US takes the
calculator's households not to be (blind, disabled or not citizens), so they
pay nothing here: Alabama's, Delaware's, the District of Columbia's,
Florida's, Hawaii's, Indiana's, Kentucky's, Louisiana's, Montana's, New
Mexico's, Oregon's, South Carolina's and Texas's supplements; California's
Cash Assistance Program for Immigrants and 250 Percent Working Disabled
Program; Colorado's state supplement; Maryland's Public Assistance to Adults;
North Carolina's Special Assistance; Ohio's Residential State Supplement; and
Virginia's Auxiliary Grant. Two more pay only when an input the calculator
doesn't set says so: Idaho's Aid to the Aged, Blind and Disabled
(`id_aabd_living_arrangement`), and Iowa's State Supplementary Assistance,
whose $1 supplement for Medicare and Medicaid eligibles (441 IAC 52.1(7))
needs `ia_ssa_category`. A test pins that Iowa's, Ohio's and Virginia's
programs pay the calculator's households nothing.

Some supplements don't read SSI's income. Wisconsin's pays a set amount to
anyone SSI pays, so it moves when the reform changes whether SSI pays, as
SNAP does. Nebraska's Aid to the Aged, Blind or Disabled pays SSI recipients
its standard less SSI's full rate, which in 2026 leaves nothing for one
person or a couple living in their own home. Utah's pays a set amount to
anyone PolicyEngine-US finds eligible for SSI who doesn't live alone,
whatever their income, so here to a couple, and the reform doesn't change it.
Two programs that read SSI's income in earlier PolicyEngine-US releases now
keep their own income lists, which the reform doesn't reach: Missouri's
supplements (`mo_sab_countable_income`, `mo_snc_countable_income`), which pay
only blind people or people in care facilities, and Colorado's Old Age
Pension (`co_oap_unearned_income`), which counts retirement withdrawals.

The Old Age Pension's list (`gov.states.co.ssa.oap.income.sources.unearned`,
from PolicyEngine-US #10176) leaves out interest and dividends, as SSI
does (9 CCR 2503-5 3.520.786 K takes in SSI's exclusions, which
cover interest and dividends on countable resources), but counts retirement
withdrawals, Roth ones included. Colorado's rules don't
settle how a withdrawal from your own account counts. They count pension and
retirement payments as income (3.520.785 B.2) and value a retirement account
as a resource "regardless of whether the client ... is receiving any monthly
income from the account" (3.520.73 B.1). Until February 1, 2026 they also
said money moved from your own retirement account into checking is unearned
income (3.510). The February 2026 rules struck that sentence in a package
that says it clarifies "how to categorize income and resources" (basis and
purpose, tracking number 2025-00414). The same package rewrote the definition
of resources to take in cash and convertible assets, IRAs and 401(k)s among
them, "less the value counted as income in the same month" (3.510);
retirement accounts were countable resources before and after. Colorado
treats the proceeds from selling a home or personal property as resources
(3.520.72 B.2-B.4), but no Colorado text we read says that of a withdrawal
from your own account, as Eggnest reads SSI's rule to (20 CFR 416.1103(c)).
So the calculator keeps PolicyEngine-US's choice: in Colorado a withdrawal
leaves SSI as it was and can lower or end the pension. Because a pension
under $189 a month is raised to $189 (3.530 C, 3.532 B), withdrawals of $38 a
month or more end it for a single person on SSI whose only other income is
Social Security. PolicyEngine-US spreads a withdrawal over the year, while
Colorado counts income in the month received, though it averages over 12
months income it expects but whose amount varies (3.520.781 G, G.2.d); a
caveat says both. Colorado also values a retirement account at its balance
less the tax due, or 80% of it when the tax isn't known (3.520.73 B.1); the
calculator counts the full balance, as SSI does.

SNAP keeps its own list of sources, which includes all three, so SNAP counts
withdrawals from both kinds of IRA, and interest and dividends, as unearned
income. SNAP also counts SSI payments, so it moves when the reform changes SSI.

SSA treats a plan that entitles its owner to periodic payments differently.
Periodic payments are those "which result from entitlement under a retirement
fund" (POMS SI 01120.210 A.2). The owner must apply for them and choose them
over a lump sum (SI 01120.210 E.1); the fund then "may not be a countable
resource" (SI 01120.210 B), and the payments are unearned income (20 CFR
416.1121(a); POMS SI 00830.160 B.1). Taking a lump sum when periodic payments
are available can make the owner ineligible for SSI for that month (POMS SI
00510.001 D.4). The calculator doesn't model that case; a caveat says so.
Whether required minimum distributions, or withdrawals an IRA owner schedules,
are periodic payments is not settled by any text we read.

PolicyEngine-US's `age`, `is_ssi_aged` and `is_medicare_eligible` are yearly,
while SSI is decided month by month (20 CFR 416.420) and counts someone as aged
once they are 65 (20 CFR 416.202(a)(1)). So someone born in 1961 counts as 65
for all of 2026, and SSI, Medicaid and Medicare Savings Program results for
them can include months before their birthday. A caveat says so.

The calculator takes every tax before refundable credits and counts those
credits once, among benefits:

- Federal income tax comes from `income_tax_before_refundable_credits`, which
  includes the net investment income tax and the alternative minimum tax.
  `federal_income_tax.citations` adds 26 USC 1411 or 26 USC 55 when the
  household pays either at the chosen draw or with no draw.
- State income tax comes from `state_income_tax_before_refundable_credits`.
  For 2026, Wisconsin lets a filer 67 or older subtract up to $24,000 of
  retirement plan and IRA income ($48,000 on a joint return when both spouses
  are 67 or older), but one who does may not claim any credit listed under
  Wis. Stat. 71.07 (Wis. Stat. 71.05(6)(b)54m). PolicyEngine-US takes the
  exclusion where it lowers the tax after refundable credits
  (`wi_retirement_income_exclusion_elected`) and figures both the tax before
  refundable credits and the refundable credits on that path, so the
  calculator reads them as in any other state. The calculator enters no
  children, rent or property tax, so PolicyEngine-US gives the household no
  Wisconsin refundable credit on either path. The state tax is then the lower
  of the two paths' taxes, and switching between them adds no jump of its own.
  When PolicyEngine-US takes the exclusion at the chosen draw,
  `state_income_tax.citations` adds `wi_retirement_income_exclusion_elected`
  and Wis. Stat. 71.05(6)(b)54m.
- Other taxes add employee payroll and self-employment tax to the rest of
  PolicyEngine-US's `household_tax_before_refundable_credits`: state use tax,
  local income tax and local occupational tax. In North Carolina, for example,
  PolicyEngine-US sets use tax from adjusted gross income, so a traditional draw
  raises it.
  `other_taxes.citations` names the ones the household pays at the chosen draw
  or with no draw.

Benefits start from PolicyEngine-US's `household_benefits`, leave out Social
Security, which the household enters as income, health coverage and CSFP, and add
refundable credits and the Alaska Permanent Fund Dividend. `benefits_by_program`
splits them by PolicyEngine-US variable, such as `snap` and `ssi`. The
calculator marks where PolicyEngine-US stops finding the household eligible for
Medicaid (`is_medicaid_eligible`) or a Medicare Savings Program (`msp`), and it
leaves the value of that coverage out of money to spend.

The page assumes households claim the benefits they qualify for. CSFP food
boxes have limited places and waiting lists (#82, 7 CFR 247.10–11).
PolicyEngine-US's `gov/usda/csfp/amount.yaml` divides program cost by places.
Eggnest sets `takes_up_csfp_if_eligible` to false for each person and reads
`commodity_supplemental_food_program_eligible` separately. Losing eligibility
doesn't cost the household cash.

Money to spend adds the income the household enters, the draw and benefits,
and takes away taxes. It matches PolicyEngine-US's `household_net_income` plus
the cost of the investments the household sells and the cash it spends, which
PolicyEngine-US never sees as income, without health benefits or costs. A
Roth conversion adds tax but no money.

Social Security sets the income-related part of each person's 2028 Part B and
Part D premiums from their 2026 income (42 USC 1395r(i)(4)). The calculator
asks PolicyEngine-US for 2028:
each enrolled person's Part B premium less the base premium, plus
`income_adjusted_part_d_premium_surcharge`. Both premiums read
`medicare_irmaa_magi`, which is `medicare_irmaa_magi_two_years_prior` while
`gov.simulation.medicare_irmaa_uses_current_year_income` is false, as it is
by default and here. For the calculator's households, whose inputs start in
2026, that is 2026's `medicare_irmaa_tax_year_magi`: adjusted gross income
plus tax-exempt interest. Medicare income on the page reads
`medicare_irmaa_magi_two_years_prior` directly.

This year's premium works the same way: it turns on 2024 income, which the form
doesn't ask for. PolicyEngine-US deducts it from income in some states, Iowa,
Idaho, Missouri, New Jersey and Wisconsin among them, so the calculator gives
everyone 2026's standard premium (`medicare_irmaa_magi_two_years_prior` set to
zero for 2026). Left alone, PolicyEngine-US would set it from 2026 income, and a
larger draw would raise the premium and cut state tax. Someone who pays more
than the standard premium can owe slightly less state tax than the page shows.

PolicyEngine-US's IRMAA files end at 2027 on 2.239.25, and PolicyEngine-US
projects every later year when it loads them (PolicyEngine-US PR #10103), so it
projects 2028's lines and amounts until a release adds CMS's own. The lines are
the $85,000, $107,000, $133,500 and $160,000 of 42 USC 1395r(i)(3)(C)(i)(III),
raised under (i)(5) by average CPI-U for the 12 months ending August 2027 over
the 12 months ending August 2018, and its $500,000 raised by the same average
over the 12 months ending August 2026 ((i)(5)(C)(ii)), each rounded to the
nearest $1,000. The projected lines count only the inflation figures
PolicyEngine-US holds, while the law counts inflation through August 2027:
PolicyEngine-US gives each month after the last CPI-U figure its release holds
that figure (`parameters/uprating_extensions.py`). On 2.239.25 the last is
November 2026's, which stands in for nine of the twelve months, so its lines
count no inflation after November 2026. The Part B amounts are CMS's for 2027
raised as the Medicare Trustees project the standard premium to grow ($209.50 in
2027 to $224.50 in 2028). The Part D amounts follow 42 USC
1395w-113(a)(7)(B) on the Trustees' projected $43.81 base beneficiary premium,
which equals CMS's $41.33 for 2027 raised by the 6% that 1395w-113(a)(8)(A)(v)
allows at most. On 2.239.25 the 2028 single lines are $115,001, $144,001,
$180,001, $216,001 and $511,000, and the joint lines $230,001, $288,001,
$360,001, $432,001 and $766,500.
`medicare_surcharge.published_year` names the latest year of CMS's figures
PolicyEngine-US holds, read from its parameter files: 2027 on 2.239.25. While
that year comes before the premium year, the page and the caveat call the lines
and amounts PolicyEngine-US's projections and say Medicare's own figures can
differ.

Required minimum distributions come from the IRS Uniform Lifetime Table in
`api/eggnest/rmd.py`. From age 73, a person owes their traditional balance on
December 31, 2025 divided by the table's factor for their age at the end of
2026. The calculator figures that minimum as if the whole balance sat in the
person's own traditional IRAs and compares it with their other traditional
withdrawals plus any traditional draw from their own account, in whole cents.
That minimum can come from any traditional IRA the person owns, but not from a
Roth IRA, an inherited IRA or a workplace plan (26 CFR 1.408-8(e)). A 403(b)'s
minimum can come from any of the owner's own 403(b)s (26 CFR 1.403(b)-6(e)(7)),
and each 401(k) or other employer plan must pay out its own (26 CFR
1.401(a)(9)-1(a)(2)). One balance can't say what each plan owes, so when a
person's draw, even one of $0, or their other withdrawals come from a workplace
plan, the calculator leaves out their minimum, shortfall and excise tax, and a
caveat says so. The caveats name these rules. Someone still working for
the employer whose plan they're in, owning 5% or less of it, can, if the plan
allows, wait until April 1 after the year they retire to take that plan's
minimum (26 USC 401(a)(9)(C)); a caveat names this for anyone old enough to owe
a minimum who has earnings, whichever kind of account they draw from.

The first dollars out of a traditional account in a year are its minimum, and a
minimum can't go into a Roth IRA (26 CFR 1.408A-4 Q&A-6; 26 CFR
1.402(c)-2(f)(1) for a workplace plan). So the calculator refuses a Roth
conversion that leaves less of the balance than the minimum, unless other
withdrawals already cover it. It checks this whichever kind of account holds
the balance, since each plan divides its own by the same factor. Two people can owe less than
the calculator estimates: someone with earnings, whose employer's plan may let
them wait, and someone whose only beneficiary all year is a spouse more than 10
years younger, whose table can give a smaller minimum (26 CFR
1.401(a)(9)-5(c)(2)). The inputs can't settle either, so
the calculator holds them to the estimate too, and the refusal says why their
limit can be higher. Whatever it accepts leaves enough to take the 2026 minimum.
Someone who put off a 2025 minimum has to take that first too, so their limit can
be lower. The refusal and a caveat say so.
Where withdrawals fall short of the minimum, that much
of the conversion counts as the minimum (`conversion_as_minimum`) and leaves no
shortfall; a caveat says to take the minimum before converting.

A person must take an ongoing minimum by December 31, 2026. On a shortfall
they owe an excise tax of 25% (26 USC 4974(a)), or 10% if they take the missed
amount and file a return showing the tax before the correction window closes,
at the latest on December 31, 2028 (26 USC 4974(e)). The first minimum, for
someone who turns 73 in 2026, can wait until the required beginning date,
April 1, 2027 (26 USC 401(a)(9)(C)(i)), and the excise tax on it falls in 2027
(26 CFR 54.4974-1(f)). For that person `first_year` is true, `due_by` is
2027-04-01 and the excise tax on a 2026 shortfall is nothing; they then take
what remains of the 2026 minimum and all of the 2027 minimum in 2027. The
calculator reports the excise tax and leaves it out of taxes and money to spend.

## What each result holds

- `at_chosen_draw` and `with_no_draw`: the full year at the chosen draw and at
  none.
- `federal_income_tax`, `state_income_tax`, `other_taxes` and `benefits`: the
  chosen draw's amounts, each with the engine version and the law behind it.
- Three flags help select caveats across the draw range. `snap_possible`
  includes households that might qualify after deductions.
  `itemizes_state_tax` flags itemizers with federal and state tax on a taxable
  draw. `mi_medicaid_asset_gap` flags Michigan households that meet the income
  test and pass the Medicare Savings Program asset test but fail Medicaid's.
- `coverage_at_chosen_draw` and `coverage_with_no_draw`: whether PolicyEngine-US
  finds the household eligible for Medicaid, a Medicare Savings Program or
  CSFP food boxes (`csfp`).
- `coverage_notes`: caveats that qualify those results for this household,
  each naming the results it qualifies (`medicaid`, `msp`), the `figures` those
  results carry into (`snap`, `money_to_spend`) and the caveat word for word as
  the envelope's `caveats` give it, so a page can mark them without reading the
  caveats: California's rules for retirement accounts in payout, for a
  California household with a traditional or Roth balance, and the higher
  Medicare Savings Program limits of five places, for every household there.
- `sweep`: the same at every draw the calculator evaluates, from nothing to the
  larger of $250,000 and 125% of the draw, within what the account holds for
  the draw. A traditional draw can take the owner's balance less their other
  traditional withdrawals and Roth conversion, and a Roth draw their Roth
  balance plus that conversion (26 USC 408A(d)(3), (4)). `account_left` is what
  remains after the draw. A grid of at most 400 round intervals covers that
  range, and $250 steps fill it in up to $40,000, where
  benefits for older households end. The page reads between rows in a straight
  line, so it answers as the slider moves, and asks the API again 300 ms after
  the figures stop changing.
- `bands`: the ranges of draw where each extra dollar splits the same way
  between what the household keeps, pays in tax and loses in benefits. A second
  run cuts into 24 each grid interval that may hold a jump in a tax or benefit
  or a change of coverage, the one or two around each place the grid finds the
  rate changing, and each where a benefit reaches zero. A jump that shares an
  interval with a change of rate, or ends a phase-out, shows only on that
  closer look. Band edges then come from every draw evaluated, with each
  located jump cut out so no line runs through it. An edge that lands more
  than $1 from every draw evaluated gets a third run, and one closer moves to
  the nearest, so each band's rates come from the engine. A band with `jump`
  set is the 1/24 of an interval that holds a jump; its rates spread the jump
  over that width. Between that band's two rows the page reads the nearer
  row's side of the jump, not a line through it: the nearer row, carried to
  the draw at the rate of a line beside the jump. It takes that rate from
  rows $1 or more apart, since the API rounds each figure to the cent and can
  hold rows a cent apart, as where it evaluates a band edge beside a grid row,
  and two rows a cent apart can put a rate up to a dollar a dollar out. Such
  a pair sits beside a change of rate, so the dollar out can cross one; the
  line then carries the rate beyond the change, and the figures can miss by
  up to the change of rate times the distance carried, plus the rows'
  rounding: half a cent and a cent a dollar carried. Where the nearer
  row's side holds no row $1 away, at either end of the sweep or beside
  another jump, the page takes the other side's rate, or the wider side's
  where neither does. Either way it dims those figures until the API
  answers for the draw, since the jump may fall either side, and the chart's
  tooltip there says where the jump falls ("Between $7,291.67 and $7,302.08"), as
  the ladder does, and what changes, with no figure for the draw. It dims
  them too for a draw past the sweep's top.
- `markers`: the draws where a benefit ends (`benefit_ends`), where eligibility
  for Medicaid, a Medicare Savings Program or CSFP ends (`coverage_ends`), where 2026 income crosses a
  Medicare line and the 2028 premium steps up (`medicare_surcharge_step`), and
  where a traditional draw covers its owner's required minimum
  (`required_minimum_reached`). The second run also evaluates the draws where
  the grid puts Medicare income at each line and halfway between neighbouring
  lines, so no interval of the sweep spans two lines and each
  `medicare_surcharge_step` carries its own line's step.
- `medicare_surcharge`: the lines for this filing status, the latest year of
  CMS's figures PolicyEngine-US holds (`published_year`), the number of people
  on Medicare, and the yearly surcharge at the chosen draw and at none.
- `required_minimums`: each person's 2026 minimum, what they withdraw, what they
  convert to a Roth IRA and how much of that counts as the minimum, any
  shortfall, whether 2026 is their first year with one, the day it's due and
  the excise tax on a shortfall. It leaves out anyone whose draw, even one of
  $0, or other withdrawals come from a workplace plan.
- `next_1000`: where the next $1,000 of draw goes, a smaller step near the end
  of the account, and null once less than $1 is left, where rounding would
  swamp the rate, as it would a band's.

## What it leaves out

Filing statuses other than single and joint, anyone under 65 at the end of
2026, and any year but 2026. The calculator asks for no county, so
PolicyEngine-US places the household in its state's alphabetically first county
and applies that county's local taxes. It takes Social Security as entered,
without the retirement earnings test, and counts no value for Medicaid or the
Medicare Savings Programs. It treats every dividend as qualified, every gain as
long-term and every Roth withdrawal as a qualified distribution. The envelope's
`caveats` name the ones that concern the household: the dividend caveat needs
dividends, and the Medicare one a draw in the sweep that raises its premiums.

Some money the calculator can't tell apart, so caveats or the form's hints name
it for the households it can concern:

- Wages come from an employer. Eggnest doesn't calculate self-employment tax.
- We leave out mortgage interest and gifts to charity. Your federal tax can
  be lower if you pay either. Cash gifts can count even if you don't itemize.
  The mortgage payment alone doesn't identify deductible interest.
- New Jersey and Massachusetts can exclude IRA contributions already taxed
  by the state. Pennsylvania and Illinois may tax privately bought annuities.
  Michigan may tax workplace payments the model exempts.
- The page flags possible errors in Michigan Medicaid and investment deductions,
  New Mexico SNAP supplements, Georgia retirement exclusions and federal
  itemized deductions for state income tax. See #83 for the reported cases.
- Contributions never deducted. The calculator taxes all of a traditional
  withdrawal or conversion, though a return of them isn't income (26 USC
  408(d)(1), (2)).
- Gifts sent straight from an IRA to a charity once its owner is 70½, which, up
  to a yearly limit, count toward the minimum but aren't income. If someone
  leaves one out of their withdrawals, any balance shown left in their
  traditional accounts is too high, and so can be the shortfall and excise tax if
  a minimum is due (26 USC 408(d)(8); 26 CFR 1.408-8(g)(1)).
- A 2025 minimum that someone who turned 73 that year put off until 2026, which
  falls due on top of 2026's (26 CFR 54.4974-1(f)).
- Inherited IRAs, which can owe a minimum at any age (26 CFR
  1.401(a)(9)-5(d)(1)).
- Interest on Treasury securities, which many states don't tax, and on other
  states' bonds, which many do (N.C. Gen. Stat. 105-153.5(b)(1), (c)(1); N.Y. Tax
  Law 612(b)(1), (c)(1)).
- Railroad retirement benefits and, in North Carolina, Survivor Benefit Plan
  annuities (N.C. Gen. Stat. 105-153.5(b)(3), (5a)).

SNAP agencies count a one-off lump sum as a resource rather than income
(7 CFR 273.9(c)(8)), so a single large withdrawal may count as savings where
the calculator counts it as income. Someone whose sole beneficiary all year is a
spouse more than 10 years younger generally uses the IRS Joint and Last Survivor
Table, which can give a smaller minimum than the Uniform Lifetime Table the
calculator applies (26 CFR 1.401(a)(9)-5(c)(2)).

Some states pay the Medicare Savings Programs past the federal income limits of
100% of the federal poverty level for QMB, 120% for SLMB and 135% for QI, which
PolicyEngine-US applies everywhere:

| State | QMB | SLMB | QI | Source |
| --- | --- | --- | --- | --- |
| District of Columbia | 300% | | | Department of Health Care Finance |
| Maine | 185% | | 250% | 22 M.R.S. § 3174-LLL |
| Massachusetts | 190% | 210% | 225% | Mass. Gen. Laws c. 118E, § 25A; 130 CMR 519.010, 519.011 |
| New York | 138% | | below 186% | New York State Department of Health |
| Washington | 110% | 120% | 138% | WAC 182-517-0100(2)(c) |

So for a household in one of these whose countable income falls between 135% and
the state's highest limit, the page shows no Medicare Savings Program where the
state would pay one; a caveat and a mark on the Medicare Savings Program row say
so. Connecticut, Indiana, Rhode Island and Vermont may also go past the federal
limits; their rules haven't been read, and no caveat names them.

Military retired pay has no input of its own: it goes in
`government_pension_income`. PolicyEngine-US's rules for many states read its
`military_retirement_pay` apart from other pensions, and the calculator never
sets it, so those states' exclusions for it don't apply here. Minnesota exempts
it in full, for example, unless the person claims its credit for past military
service, but the calculator gives it only the subtraction for
public pensions, which is capped and shrinks as income rises. The form's hint
and a caveat say so in Minnesota.

## Deployment

The calculator needs `policyengine-us`, which `api/pyproject.toml` requires at
2.239.25 or later and `api/uv.lock` pins at 2.239.25, with policyengine-core
3.49.43. The Modal image in `api/modal_app.py` runs Python 3.11 and pins every
Python package it installs to its `api/uv.lock` version (the Debian packages it
adds, curl, git and xz-utils, aren't pinned): the project's dependencies
and everything they need on that Python, PolicyEngine-US's own
(policyengine-core, pandas, numpy, microdf-python, spm-calculator, tables,
h5py) among them, so a deploy runs the versions the tests ran.
`api/tests/test_modal_image.py` reads both files and fails when the image's
list and the lock differ, so a lock bump can't leave the image behind. The
page calls the API at `NEXT_PUBLIC_API_URL`, tells search engines not to index
it, and no other page links to it.

## Invariants and tests

`api/tests/test_drawdown_us.py` states these properties at its top and tests
them with Hypothesis on a stand-in engine, whose kinks and cliffs sit where its
rules put them:

- Each band and the next $1,000 split into kept, tax and benefits that add to
  1. That holds by construction, since kept is what tax and benefits leave of
  each dollar; what ties a band to the engine is the next check.
- Each band's and the next $1,000's rates, times its width, give the change in
  money to spend, taxes, benefits and taxable Social Security between the
  sweep's rows at its ends, to within those rows' rounding to the cent: a cent
  for a figure rounded once at each end, 3 cents for taxes, the sum of three
  figures each rounded. The tests take half their drawn households, and two
  pinned ones, from households whose benefits change with the draw (across
  the stand-in's SNAP cliff, or on SSI as a taxable draw's gain lowers it),
  so every run checks benefits shares too. CI's profile runs the two pinned
  households and 20 drawn examples, 7 of which (six distinct households)
  reach a band where benefits change at this writing, and a benefits share
  with its sign flipped fails it.
- Money to spend equals income entered plus the draw, less taxes, plus
  benefits, at every point of the sweep.
- Bands run from nothing to the top of the sweep, in order and without gaps.
- The chosen and no-draw outcomes fall on the sweep, and the account left
  equals what the source holds for the draw, less the draw. For a traditional
  draw, the owner's other traditional withdrawals and Roth conversion come out
  of the same balance first, and for a Roth draw the conversion goes in. So
  what is left in both accounts, the draw and the other withdrawals add up to
  the two starting balances, to the cent.
- Every conversion the calculator accepts leaves enough to take the required
  minimum, for any amounts in cents, wages or a much younger spouse included.
- Every marker lies inside the sweep.
- Each Medicare marker sits where Medicare income reaches its line and carries
  that line's step alone, so the steps add up to the surcharge at the top of
  the sweep.
- The same inputs give the same result.
- On a piecewise-linear series whose kinks sit four or more grid intervals
  apart, the grid's test for jumps never flags a change of rate. It flags any
  jump of $30 or more with no kink in its interval or the ones either side,
  and any two side by side of $60 or more.
- Over a whole run on such a series in the draw, changes of rate alone give no
  jump band, and each change of 5 cents a dollar or more lands on a band edge
  within $1 plus 25 cents divided by the change ($1.63 for 40 cents, $6 for 5
  cents), where the band's line misses the series by under the change times
  $1, plus 25 cents. The edge moves up to $1 to an evaluated draw, which takes
  the line up to the change times $1 off the series, so past a change of 75
  cents a dollar the line can miss by more than $1 (one case misses by $1.48
  at a change of $1.87), and a change too small for the bands to notice can
  tilt the line beside a larger one, which moves where the lines cross. A
  jump of $30 or more gets the one jump band, no wider than 1/24 of its grid
  interval, wherever it sits, unless it lies within 1/12 of an interval of a
  change of rate and is no larger than $25 plus that change times 1/24 of the
  interval. The reviewers' cases also hold: a change of rate keeps
  its own edge beside a jump or a change of coverage, kinks a $50,000 grid
  can't separate get their own edges, and a cliff where a phase-out ends gets
  its jump band.
- The band helpers both calculators share (`api/tests/test_drawdown_bands.py`),
  the search for jumps above included, place each change of rate that sits
  three or more grid intervals from the next within a cent.

`api/tests/test_drawdown_us_policyengine.py` runs the real engine. It checks
federal tax and taxable Social Security against hand calculations under 2026
law (Rev. Proc. 2025-32, 26 USC 86 and 151(d)(5)(C)), and the Medicare steps
against PolicyEngine-US's projected 2028 lines and amounts, worked from 42 USC
1395r(i)(5), 1395w-113(a)(7) and the Medicare Trustees' projected premiums. It
also ties money to spend to `household_net_income`, checks that one simulation
of many households gives each the result it gets alone, follows each kind of
draw to the programs that count it, and checks California's Medicare Savings
Program asset limits of $130,000 and $195,000 (DHCS ACWDL 25-27), with the
SNAP medical expense the Part B premium becomes past them. None of its checks
depends on the engine telling apart two draws a cent apart above $131,072.

`app/src/lib/us-drawdown.test.ts` tests the page's arithmetic with fast-check
and checks it against runs recorded from the real engine, and
`app/e2e/us-drawdown.spec.ts` drives the page in a browser on one of those runs.
To refresh the recorded runs:

```bash
cd api
uv run python scripts/record_us_drawdown_fixture.py
```

Each recorded run also holds the engine's year at draws between the sweep's
rows, where the page reads its figures off a line, and the page's tests check
it there: within 2.5 cents, or half the step between the rows for benefits,
which the engine gives in whole dollars, and other taxes, which move in
whole-dollar steps over part of their range. In the gap beside a band's edge,
which can hold the change of rate itself, they also allow what a line across
the change misses by, up to a quarter of the change times the gap. `TestFrontendFixture` fails when
any part of the recorded runs, those draws included, drifts from the engine.
