from policyengine_us import Simulation
Y=2026; F={"TX":48,"NY":36,"GA":13}
def tax(st, status, people, y=Y):
    ids=[f"p{i}" for i in range(len(people))]
    P={i:{k:{y:v} for k,v in p.items()} for i,p in zip(ids,people)}
    s=Simulation(situation=dict(people=P,households={"h":{"members":ids,"state_fips":{y:F[st]}}},tax_units={"t":{"members":ids,"filing_status":{y:status}}},families={"f":{"members":ids}},spm_units={"s":{"members":ids}},marital_units={"m":{"members":ids}}))
    return {x:round(float(s.calculate(x,y).sum()),2) for x in ("income_tax","state_income_tax","employee_payroll_tax")}
print("couple 68/68 80k IRA, TX, one record", tax("TX","JOINT",[dict(age=68,taxable_ira_distributions=80000.)]))
print("  two people", tax("TX","JOINT",[dict(age=68,taxable_ira_distributions=80000.),dict(age=68)]))
print("couple 68/68, 40k pension each, NY and GA")
for st in ("NY","GA"):
    print("  one", st, tax(st,"JOINT",[dict(age=68,taxable_private_pension_income=80000.)]))
    print("  two", st, tax(st,"JOINT",[dict(age=68,taxable_private_pension_income=40000.)]*2))
print("widow 75, 80k IRA: joint", tax("TX","JOINT",[dict(age=75,taxable_ira_distributions=80000.)]), "single", tax("TX","SINGLE",[dict(age=75,taxable_ira_distributions=80000.)]))
print("wages 100k single 50", tax("TX","SINGLE",[dict(age=50,employment_income=100000.)]))
print("wages 300k one vs 150k each", tax("TX","JOINT",[dict(age=50,employment_income=300000.)]), tax("TX","JOINT",[dict(age=50,employment_income=150000.)]*2))
print("2030 couple 68/68 80k IRA one", tax("TX","JOINT",[dict(age=68,taxable_ira_distributions=80000.)],2030), "two", tax("TX","JOINT",[dict(age=68,taxable_ira_distributions=80000.),dict(age=68)],2030))
