import main, pytest
from fastapi.testclient import TestClient
from eggnest.job_store import InMemorySnapshotStore
BASE={"initial_capital":500000,"annual_spending":40000,"current_age":65,"max_age":68,"state":"CA","n_simulations":100}
@pytest.fixture
def c():
    main.configure_job_snapshot_store(InMemorySnapshotStore())
    main.configure_job_external_runners(comparison_runner=lambda *a: None)
    return TestClient(main.app, headers={"Origin":"https://app.eggnest.co"}, raise_server_exceptions=False)
def show(n,r): print("PROBE",n,r.status_code,r.headers.get("access-control-allow-origin"),r.text[:420])
def test_order(c):
    p=lambda s,b=BASE:c.post("/compare-states/jobs",json={"base_input":b,"compare_states":s})
    a=p(["NY","TX"]); b=p(["TX","NY"]); d=p(["NY","TX"]); show("first",a)
    print("PROBE ids: same order same id",a.json()["job_id"]==d.json()["job_id"],"; other order same id",a.json()["job_id"]==b.json()["job_id"])
    p(["FL"]); p(["WA"]); show("fifth",p(["NV"]))
def test_other_ip():
    main.configure_job_snapshot_store(InMemorySnapshotStore())
    main.configure_job_external_runners(comparison_runner=lambda *a: None)
    x=TestClient(main.app,client=("1.1.1.1",1)); y=TestClient(main.app,client=("2.2.2.2",1))
    j={"base_input":BASE,"compare_states":["TX"]}
    print("PROBE other address same id",x.post("/compare-states/jobs",json=j).json()["job_id"]==y.post("/compare-states/jobs",json=j).json()["job_id"])
def test_bad(c):
    s=lambda **k:c.post("/compare-ss-timing/jobs",json={"base_input":BASE,"birth_year":1960,"pia_monthly":2000,**k})
    show("birth 196",s(birth_year=196)); show("pia 20000",s(pia_monthly=20000)); show("ages 71",s(claiming_ages=[62,71]))
    show("birth 2005",s(birth_year=2005))
    show("holdings",c.post("/compare-allocations/jobs",json={"base_input":{**BASE,"holdings":[{"account_type":"taxable","fund":"vt","balance":1000}]},"allocations":[0,1]}))
    show("unknown",c.get("/comparison-jobs/x")); show("old-style 404",c.post("/compare-nothing/jobs",json={}))
def test_500(c,monkeypatch):
    monkeypatch.setattr(main.comparison_jobs,"get",lambda i:1/0)
    show("500",c.get("/comparison-jobs/x"))
