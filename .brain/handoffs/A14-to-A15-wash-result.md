# Wash result available for controller integration

Import `wash_result` from `shared.library.science`. Supply the operator barcode, A07's 96 well-to-OD measurements, the protocol limit (0.005), and the read wavelength (492 nm). The return value is the official result dictionary. Log it once with `"RESULT " + json.dumps(result, allow_nan=False)` after teardown. Preserve the observed barcode, read parameters and raw reader response separately for independent verification.

The worktree test command `w01-hello-world/.venv/bin/python -m pytest -q tests/a14/test_plate.py` passed 8 cases. A local plate with 95 wells at 0.005 and H12 at 0.101 returned mean 0.006, above_threshold ["H12"] and passed false. All 96 wells at the limit passed. Ready for lead review from the A14 working tree.
