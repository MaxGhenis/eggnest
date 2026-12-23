import json, main
import eggnest; print(eggnest.__file__)
from fastapi.testclient import TestClient
c = TestClient(main.app, raise_server_exceptions=False)
def post(p, b, raw=None):
    r = c.post(p, content=raw or json.dumps(b), headers={"content-type": "application/json"})
    bad = []
    try:
        for l in r.text.splitlines():
            l = l[6:] if l.startswith("data: ") else l
            if l.strip(): json.loads(l, parse_constant=bad.append)
        js = "json" if not bad else "BAD " + bad[0]
    except ValueError: js = "notjson"
    return r.status_code, js, len(r.text), r.text[:230].replace("\n", " ")
S = {"initial_capital": 5e5, "annual_spending": 4e4, "current_age": 65, "max_age": 67, "n_simulations": 100, "random_seed": 1, "state": "TX"}
H = {k: v for k, v in S.items() if k != "initial_capital"}
U = {"current_age": 65, "max_age": 67, "annual_spending": 2e4, "isa_balance": 1e5, "n_simulations": 100}
nan, inf = float("nan"), float("inf")
print("## US")
for n, b in {
    "boot vol -0.1": {**S, "return_volatility": -.1}, "boot vol nan": {**S, "return_volatility": nan}, "boot er inf": {**S, "expected_return": inf},
    "boot er 7": {**S, "expected_return": 7}, "normal vol 1.5": {**S, "return_model": "normal", "return_volatility": 1.5},
    "home inf": {**S, "home_value": inf}, "home 1e13": {**S, "home_value": 1e13},
    "hold0": {**H, "holdings": [{"account_type": "roth_ira", "fund": "vt", "balance": 0}]},
    "hold empty+cap": {**S, "holdings": []}, "string inf": {**S, "initial_capital": "inf"}, "bool": {**S, "initial_capital": True},
    "str num": {**S, "initial_capital": "500000"}, "neg zero pension": {**S, "pension_annual": -0.0},
    "spouse growth nan": {**S, "has_spouse": True, "spouse": {"age": 65, "employment_growth_rate": nan}},
    "spouse ss 1e39": {**S, "has_spouse": True, "spouse": {"age": 65, "social_security_monthly": 1e39}},
    "annuity 1e-310": {**S, "has_annuity": True, "annuity": {"monthly_payment": 1e-310}},
    "one cent": {**S, "initial_capital": .01, "annual_spending": .01},
    "vol tiny er -1": {**S, "return_model": "normal", "expected_return": -1, "return_volatility": 0},
    "extra nan field": {**S, "nonsense": nan},
}.items():
    for p in ("/simulate", "/simulate/stream"): print(n, p, post(p, b))
print("bigint", post("/simulate", None, json.dumps(S).replace("500000.0", "1" + "0" * 400)))
print("bigint age", post("/simulate", None, json.dumps(S).replace('"current_age": 65', '"current_age": 1' + "0" * 400)))
print("1e400", post("/simulate/stream", None, json.dumps(S).replace("500000.0", "1e400")))
print("notjson", post("/simulate-uk", None, "{")); print("list", post("/simulate-uk/stream", [1]))
print("## UK")
for n, b in {"seed float nan": {**U, "random_seed": nan}, "seed 1e30": {**U, "random_seed": 10**30}, "seed null": {**U, "random_seed": None}, "max<cur": {**U, "max_age": 60},
    "n 60000": {**U, "n_simulations": 60000}, "string nan": {**U, "sipp_balance": "nan"}, "extra": {**U, "x": nan}, "age 65.5": {**U, "current_age": 65.5}, "age '65'": {**U, "current_age": "65"},
    "zero": {**U, "isa_balance": 0, "annual_spending": 0}}.items():
    for p in ("/simulate-uk", "/simulate-uk/stream"): print(n, p, post(p, b))
print("## core")
for e, b in (("us_retirement", {**S, "initial_capital": inf}), ("uk_retirement", {**U, "isa_balance": inf}), ("us_retirement", {**S, "return_volatility": -1}), ("uk_retirement", {**U, "random_seed": -1})):
    for p in ("/core/simulate", "/core/jobs"): print(e, p, post(p, {"engine": e, "country": e[:2], "inputs": b}))
print("## saved list")
main.app.dependency_overrides[main.require_user] = lambda: {"id": "u"}
good = {"id": "1", "user_id": "u", "name": "a", "input_params": S}
for n, p in {"good": S, "er .6 (historical model)": {**S, "expected_return": .6}, "vol 1.2": {**S, "return_volatility": 1.2}, "vol -.1": {**S, "return_volatility": -.1}, "2 trillion": {**S, "home_value": 2e12}}.items():
    async def rows(_, p=p): return [good, {**good, "id": "2", "input_params": p}]
    main.get_user_simulations = rows
    r = c.get("/simulations"); print(n, r.status_code, r.text[:80])
print("## household")
A = {"age": 40, "employment_income": 30000}; B = {"age": 45, "self_employment_income": 9000, "pension_income": 50000}
D = "is_tax_unit_dependent"; Hd = "is_tax_unit_head"; Sp = "is_tax_unit_spouse"
def hh(st, ps, **k):
    r = c.post("/calculate-household", json={"state": st, "people": ps, **k}); return r.json().get("net_income") if r.status_code == 200 else (r.status_code, r.text[:150])
for n, fa, fb in (("both dep", {D: True}, {D: True}), ("two heads", {Hd: True}, {Hd: True}), ("two spouses", {Sp: True}, {Sp: True}), ("no flags", {}, {}), ("spouse+dep", {Sp: True, D: True}, {D: True}), ("spouse only", {Sp: True}, {D: True})):
    for st in ("TX", "NY", "CA"):
        x, y = {**A, **fa}, {**B, **fb}; print(n, st, hh(st, [x, y]), hh(st, [y, x]))
print("NY pair", hh("NY", [{"age": 18, "employment_income": 2e4}, {"age": 18, "self_employment_income": 2e4}]), hh("NY", [{"age": 18, "self_employment_income": 2e4}, {"age": 18, "employment_income": 2e4}]))
for x, y in (({"pension_income": 2e4}, {"investment_income": 2e4}), ({"social_security": 2e4}, {"capital_gains": 2e4}), ({"investment_income": 2e4}, {"capital_gains": 2e4})):
    print("tie", x, y, hh("NY", [{"age": 18, **x}, {"age": 18, **y}]), hh("NY", [{"age": 18, **y}, {"age": 18, **x}]))
print("teen spouse", hh("TX", [{"age": 18, Hd: True, "employment_income": 2e4}, {"age": 18, Sp: True}]))
print("validate", c.post("/household/validate", json={"state": "TX", "people": [{**A, Sp: True, D: True}]}).json())
print("ctc", *(hh("TX", [{"age": 40, "employment_income": w, Hd: True}, {"age": 40, Sp: True}, {"age": 5}], filing_status="married_filing_jointly") for w in (400000, 400000.01, 400000.02)))
