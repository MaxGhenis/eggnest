import main
from fastapi.testclient import TestClient
from eggnest.job_store import InMemorySnapshotStore
BASE={"initial_capital":500000,"annual_spending":40000,"current_age":65,"max_age":68,"state":"CA","n_simulations":100}
def test_order():
    main.configure_job_snapshot_store(InMemorySnapshotStore())
    main.configure_job_external_runners(comparison_runner=lambda *a: None)
    c=TestClient(main.app)
    p=lambda s:c.post("/compare-states/jobs",json={"base_input":BASE,"compare_states":s})
    a=p(["NY","TX"]).json(); d=p(["NY","TX"]).json(); b=p(["TX","NY"]).json()
    print("PROBE same order same id",a["job_id"]==d["job_id"],"; reversed same id",a["job_id"]==b["job_id"])
    print("PROBE two more:",p(["FL"]).status_code,p(["WA"]).status_code,"; next (4 used, one of them the reversed copy):",p(["NV"]).status_code)
