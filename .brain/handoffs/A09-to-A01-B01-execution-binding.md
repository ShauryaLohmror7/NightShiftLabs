# A09 local execution binding

Ready for A01 review on `nightshift/A09`, base `d54cc1c`. Changed `nightshift/integration/services.py`, `tests/a09/integration_services_test.py` and A09 records.

The local service factory now binds A10's `start_mock` to the same copied LabState and device set as Guardian and uses A10's `respond_mock` for the stored form. With B04 or A10 missing it leaves both execution callbacks unset and preserves analysis. Creating, planning, and validating the experiment do not start a run.

The crosscheck used B01's mode-aware `create_app(services=local_mock_services())` with actual B02/B04 from `NightShiftLabs-crosscheck` (verified HEAD `28f3c14`). A local HTTP test created an experiment, planned it, validated its version, explicitly started it, read the pending lot form, submitted the answer, and retrieved the persisted verified scientific report. A custom loaded-reader fixture in sim-6 was preserved in the stored events. Its synthetic A1 and H12 readings were 0.0001 and 0.0096 OD. The report contained the submitted lot and the independently recomputed mean. Requirement evidence IDs resolved to events for that run. With platform mode, the B01 default adapter left planning unavailable, denied execute with HTTP 403, and stored zero runs. No frontend or live device calls were involved.

**B01 wiring after receiving A01's SHA:** in the local_mock branch of `installed_services(mode)`, return `nightshift.integration.local_mock_services()`. The reviewed crosscheck discovery still imports the bare A10 callbacks there. Use the existing separate platform branch. This factory owns the B04 availability check and the shared validation/execution fixture. No API or storage files were edited here.

From the A09 worktree, these exact commands ran the composed tests:

```sh
w01-hello-world/.venv/bin/python -B -c 'import nightshift, pytest; nightshift.__path__.append("/Users/shaur/NightShiftLabs-crosscheck/nightshift"); raise SystemExit(pytest.main(["--import-mode=importlib", "-q", "--color=no", "--tb=short", "tests/a09/integration_services_test.py"]))'
w01-hello-world/.venv/bin/python -B -c 'import nightshift, pytest; nightshift.__path__.append("/Users/shaur/NightShiftLabs-crosscheck/nightshift"); raise SystemExit(pytest.main(["--import-mode=importlib", "-q", "--color=no", "-rs", "tests/a09", "tests/a10/local_execution_test.py", "tests/a14", "tests/foundation", "/Users/shaur/NightShiftLabs-crosscheck/nightshift/api/tests", "/Users/shaur/NightShiftLabs-crosscheck/nightshift/storage/tests"]))'
w01-hello-world/.venv/bin/python -B -c 'import nightshift, pytest; nightshift.__path__.extend(["/Users/shaur/NightShiftLabs-crosscheck/nightshift", "../A13/nightshift"]); raise SystemExit(pytest.main(["--import-mode=importlib", "-q", "--color=no", "-rs", "tests/a09/integration_services_test.py::test_real_schedule_of_bounded_wait_when_worker_installed"]))'
```

The focused suite reported 17 passed and one skip. Regression reported 175 passed, 34 subtests passed and one skip. Both skipped the A13 real-scheduler case because that module was absent from crosscheck. The third command ran that exact case against A13's sibling implementation and passed. Scoped Ruff, whitespace and protected-file checks passed. The managed worker has read-only Git metadata; A01 owns the commit and SHA handoff to B01.
