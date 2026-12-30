import json, os, traceback
from eggnest.core.uk_drawdown_year import run_uk_drawdown_year_scenario
E = dict(birth_date="1958-06-15", region="England", tax_year=2026, state_pension=9360.0,
 state_pension_deferred=False, other_pension_income=0.0, employment_income=0.0, employment_ends=None,
 savings_interest=0.0, dividend_income=0.0, sipp_balance=10000.0, isa_balance=0.0, gia_balance=0.0,
 cash_savings=0.0, draw_source="sipp", draw_amount=2500.0, sipp_draw_pattern="regular",
 sipp_tax_free_fraction=0.25, sipp_tax_free_cash_first=False, lump_sum_allowance_remaining=268275.0,
 gilt_yield_percent=5.25, annuity_income_per_1000=None)
S = {
 "example": {},
 "wfp_pc_oneoff_none": dict(state_pension=6000, sipp_balance=36000, draw_amount=35000, sipp_draw_pattern="one_off", sipp_tax_free_fraction=0),
 "wfp_pc_oneoff_quarter": dict(state_pension=9360, sipp_balance=40000, draw_amount=40000, sipp_draw_pattern="one_off"),
 "wfp_pc_oneoff_1945": dict(birth_date="1945-06-10", state_pension=9360, sipp_balance=40000, draw_amount=40000, sipp_draw_pattern="one_off"),
 "wfp_regular_from_pc": dict(sipp_balance=60000, draw_amount=36000),
 "born_1960_06_27": dict(birth_date="1960-06-27", state_pension=12547.6, other_pension_income=28000, sipp_balance=20000, draw_amount=12000),
 "born_1960_06_28": dict(birth_date="1960-06-28", state_pension=12547.6, other_pension_income=28000, sipp_balance=20000, draw_amount=12000),
 "born_1960_07_15": dict(birth_date="1960-07-15", state_pension=12547.6, other_pension_income=28000, sipp_balance=20000, draw_amount=12000),
 "born_1960_10_05": dict(birth_date="1960-10-05", state_pension=12547.6, other_pension_income=28000, sipp_balance=20000, draw_amount=12000),
 "born_1960_10_06": dict(birth_date="1960-10-06", state_pension=12547.6, other_pension_income=28000, sipp_balance=20000, draw_amount=12000),
 "exact_35000": dict(state_pension=12000, other_pension_income=20000, sipp_balance=20000, draw_amount=4000),
 "over_35000_1p": dict(state_pension=12000, other_pension_income=20000, sipp_balance=20000, draw_amount=4000.02),
 "isa_over": dict(state_pension=12000, other_pension_income=20000, sipp_balance=0, isa_balance=50000, draw_source="isa", draw_amount=20000),
 "sc_rich": dict(birth_date="1945-06-10", state_pension=10920, other_pension_income=60000, draw_amount=0),
 "sc_rich_isa": dict(birth_date="1945-06-10", state_pension=10920, other_pension_income=60000, isa_balance=20000, draw_source="isa", draw_amount=5000),
 "sc_issue_0": dict(birth_date="1945-06-10", state_pension=10920, sipp_balance=5000, draw_amount=0),
 "sc_issue_1400": dict(birth_date="1945-06-10", state_pension=10920, sipp_balance=5000, draw_amount=1400),
 "sc_only": dict(birth_date="1945-06-10", state_pension=12600, sipp_balance=5000, draw_amount=2500),
 "man_1952": dict(birth_date="1952-06-10"),
 "cut_0405": dict(birth_date="1953-04-05"), "cut_0406": dict(birth_date="1953-04-06"),
 "ni_gone": dict(region="Northern Ireland", draw_amount=3016), "wales_gone": dict(region="Wales", draw_amount=3016),
 "eng_gone": dict(draw_amount=3016),
 "young": dict(birth_date="1985-01-01", state_pension=0, employment_income=60000, draw_amount=0),
 "age58": dict(birth_date="1968-01-01", state_pension=0, employment_income=30000, sipp_balance=50000, draw_amount=20000),
 "ni_60000": dict(birth_date="1965-03-01", state_pension=0, employment_income=60000, draw_amount=0),
 "cash_first_edge": dict(sipp_balance=10000, draw_amount=2500, sipp_draw_pattern="one_off", sipp_tax_free_cash_first=True),
 "cash_first_over": dict(sipp_balance=10000, draw_amount=2500.01, sipp_draw_pattern="one_off", sipp_tax_free_cash_first=True),
 "cash_first_lsa0": dict(sipp_balance=10000, draw_amount=1, sipp_draw_pattern="one_off", sipp_tax_free_cash_first=True, lump_sum_allowance_remaining=0),
 "penny": dict(draw_amount=0.01),
}
out = {}
for k, ch in S.items():
    try:
        inp = {**E, **ch}
        r = run_uk_drawdown_year_scenario(inp).model_dump(mode="json")
        out[k] = {"inputs": inp, "envelope": r}
        d = r["outputs"]["uk_drawdown_year_result"]; c = " ".join(r["caveats"])
        a, n = d["at_chosen_draw"], d["with_no_draw"]
        print(k, "SPA", d["state_pension_age_date"], "sp_paid", d["state_pension_paid"], "| none PC", n["pension_credit"], "spend", n["money_to_spend"], "| chosen", a,
              "| emerg", "emergency" in c, "10k", "£10,000 a year" in c, "SC", "40p" in c, "NHS", "NHS" in c, "WHD", "Warm Home" in c)
    except Exception:
        print(k, "FAILED"); traceback.print_exc()
json.dump(out, open(os.environ["OUT"] + "/runs.json", "w"))
