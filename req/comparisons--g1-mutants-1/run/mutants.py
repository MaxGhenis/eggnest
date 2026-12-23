"""Each deliberate fault must fail a test."""
import pathlib, subprocess, sys
J, C, X, M, A = ("eggnest/simulation_jobs.py", "eggnest/comparison_jobs.py", "eggnest/comparisons.py", "main.py", "modal_app.py")
T = "tests/test_comparison_jobs.py tests/test_simulation_jobs.py tests/test_modal_app.py tests/test_state_comparison.py tests/test_ss_timing_api.py tests/test_allocation_api.py"
MUT = [
    ("none", None, "", ""),
    ("silent worker never ends", J, 'if status == "running" and silence', 'if False and silence'),
    ("queued job never ends", J, 'if status == "queued" and silence', 'if False and silence'),
    ("failure told but not stored", J, "    store.put(key, ended)\n", ""),
    ("late worker may overwrite", J, "            if current.get(\"status\") in FINISHED_STATES:\n                raise _JobEnded\n", ""),
    ("no heartbeat", J, "        heartbeat.start()\n", ""),
    ("heartbeat outlives the worker", J, "        stopped.set()\n", "        pass\n"),
    ("interrupt recorded as failure", J, "    except Exception as exc:\n        with suppress(_JobEnded):", "    except BaseException as exc:\n        with suppress(_JobEnded):"),
    ("in-process jobs can be lost", J, "if data and self._external_runner is not None:", "if data:"),
    ("paths stored for options", J, "                if summary_only:", "                if False:"),
    ("repeat starts again", C, "            if earlier is not None:", "            if False:"),
    ("repeat returns a failed one", C, 'status.status not in {"partial", "failed"}', "True"),
    ("no caller limit", C, "            >= self._max_active_per_caller", "            >= 10**9"),
    ("no total limit", C, "            > self._max_active_options", "            > 10**9"),
    ("finished ones count toward limits", C, 'if entry["finished"] or self._is_finished(entry["job_id"])', 'if entry["finished"]'),
    ("address stored as is", C, "caller_key = _digest(caller.encode())", "caller_key = caller"),
    ("partial called succeeded", C, '    return "partial"', '    return "succeeded"'),
    ("missing option called queued", C, '                        status="failed",', '                        status="queued",'),
    ("parents never expire", C, "            PARENT_PREFIX,\n            now=now", "            'nothing',\n            now=now"),
    ("savings against zero without the base", X, "            else {}\n", "            else {row.state: -row.total_taxes_median for row in rows}\n"),
    ("break-even without 62 in the list", X, "or 62 not in comparison.claiming_ages", ""),
    ("paths not capped", M, "comparison_jobs.submit(comparison, _cap_comparison(params), caller)", "comparison_jobs.submit(comparison, params, caller)"),
    ("limit answered 500", M, "    except ComparisonLimitReached as exc:", "    except ZeroDivisionError as exc:"),
    ("Modal runs options in the API", A, "        comparison_runner=lambda job_id, params: run_comparison_option_worker.spawn(\n            job_id,\n            params.model_dump(mode=\"json\"),\n        ),\n", ""),
    ("Modal worker writes under the wrong name", A, "        snapshot_prefix=OPTION_PREFIX,\n", ""),
    ("no submit lock", C, "        with self._submit_lock:", "        if True:"),
    ("lost job not read again", J, "    snapshot = store.get(key) or snapshot\n    error", "    error"),
    ("list entries never expire", C, "> self._ttl_seconds", "> 10**9"),
    ("options not validated", C, "SimulationInput.model_validate(params.model_dump())", "params"),
    ("submit writes back the old list", C, "            self._change_recent(lambda recent: recent.update({fingerprint: entry}))", "            self._store.put(RECENT_KEY, {**stale, fingerprint: entry})", "            earlier = self._recent().get(fingerprint)", "            stale = self._recent()\n            earlier = stale.get(fingerprint)"),
    ("limit check writes back the old list", C, "        recent = self._change_recent(mark_finished)", "        mark_finished(recent)\n        self._store.put(RECENT_KEY, recent)"),
    ("no lock on the list", C, "        with self._recent_lock:", "        if True:"),
    ("sweep leaves the list", C, "            self._change_recent(lambda recent: None)", "            pass"),
    ("sweep leaves the options", C, "        self._options.sweep()\n", ""),
    ("simulation submit does not sweep", M, "    comparison_jobs.sweep()\n    return simulation_jobs", "    return simulation_jobs"),
    ("simulation poll does not sweep", M, "    comparison_jobs.sweep()\n    job = simulation_jobs", "    job = simulation_jobs"),
    ("core submit does not sweep", M, "    comparison_jobs.sweep()\n    return core_jobs", "    return core_jobs"),
    ("core poll does not sweep", M, "    comparison_jobs.sweep()\n    job = core_jobs", "    job = core_jobs"),
]
MUT = MUT[:1] + MUT[1:][int(sys.argv[1])::3]
rc = 0
for name, f, *changes in MUT:
    if f:
        src = new = pathlib.Path(f).read_text()
        missing = [a for a in changes[::2] if a not in new]
        for a, b in zip(changes[::2], changes[1::2]): new = new.replace(a, b)
        if missing: print("CANNOT APPLY", name); rc = 1; continue
        pathlib.Path(f).write_text(new)
    r = subprocess.run(["python", "-m", "pytest", *T.split(), "-n", "4", "-q", "--tb=no", "-p", "no:cacheprovider"], capture_output=True, text=True)
    lines = r.stdout.strip().splitlines(); survived = (r.returncode == 0) == bool(f); rc |= survived
    print("SURVIVED" if survived and f else "ok      ", name, "=>", lines[-1] if lines else r.stderr[-200:], flush=True)
    for x in [x for x in lines if x.startswith("FAILED")][:3]: print("           ", x[:150], flush=True)
    if f: pathlib.Path(f).write_text(src)
sys.exit(rc)
