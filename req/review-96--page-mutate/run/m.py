"""Break one thing at a time and see whether the change's own tests notice."""
import subprocess, shutil, pathlib
P, L = "src/app/life-event/page.tsx", "src/lib/life-event.ts"
def t():
    r = subprocess.run("bunx vitest run src/app/life-event src/lib/life-event.test.ts src/lib/validation.test.ts src/lib/household.test.ts", shell=True, capture_output=True, text=True)
    return "tests pass" if r.returncode == 0 else "caught: " + "; ".join(x.strip()[:110] for x in r.stdout.splitlines() if "FAIL" in x or "×" in x)[:300]
print("unchanged ->", t(), flush=True)
M = [
 ("marriage never adds the partner's return", P, "if (partner) {", "if (false && partner) {"),
 ("marriage change figures not recomputed", P, "result.net_income_change = result.after_result.net_income - result.before_result.net_income;", ""),
 ("partner's pay sent as 80% of yours", P, 'pay: Number(data.get("pay"))', "pay: 0.8 * (baseHousehold.people[0].employment_income ?? 0)"),
 ("no assumption beside the result", P, "{assumption}</p>", "</p>"),
 ("no year on the result", P, "{selectedScenario.name} · Tax year {year}", "{selectedScenario.name}"),
 ("no year in the set-up heading", P, "{year && `· Tax year ${year}`}", ""),
 ("raise field ignored, always 25", P, 'percent: Number(data.get("percent"))', "percent: 25"),
 ("retirement amounts swapped", P, 'social: Number(data.get("social")), pension: Number(data.get("pension"))', 'social: Number(data.get("pension")), pension: Number(data.get("social"))'),
 ("retirement amounts invented again", P, 'social: Number(data.get("social")), pension: Number(data.get("pension"))', "social: 30000, pension: 24000"),
 ("head-of-household tick ignored", P, 'data.has("qualifies")', "true"),
 ("$0 pay becomes $50,000 on the page", P, "if (!joint) return baseHousehold;", "if (!joint) return { ...baseHousehold, people: baseHousehold.people.map(p => ({ ...p, employment_income: p.employment_income || 50000 })) };"),
 ("spouse left out", P, "people: [...baseHousehold.people, {", "people: [{"),
 ("wrong words: child", L, "You claim the newborn as a dependent and keep your filing status.", "x"),
 ("wrong words: raise", L, "Only your annual pay changes by", "x"),
 ("wrong words: marriage", L, "We add your return and", "x"),
 ("raise adds to the wrong side: before", L, "return { before, after, partner, assumption };", "return { before: event.id === 'income-change' ? after : before, after, partner, assumption };"),
 ("year not sent", P, "setBaseHousehold(base => ({ ...base, year: safe_defaults_used.year }));", "setBaseHousehold(base => ({ ...base, year: 2025 }));"),
]
for name, f, a, b in M:
    s = pathlib.Path(f); text = s.read_text(); assert text.count(a) == 1, (name, text.count(a))
    s.write_text(text.replace(a, b)); print(name, "->", t(), flush=True); s.write_text(text)
