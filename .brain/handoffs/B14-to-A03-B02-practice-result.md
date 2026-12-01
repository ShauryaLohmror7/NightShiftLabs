# Independent practice request

B14 ran the unchanged request in `tests/platform/practice_request.py` against B02 with A09's `local_mock_services` at af568d1 and a temporary in-memory SQLite store. Intake created the experiment. Planning returned HTTP 422 with rule `planning.ambiguity`, asking which exact top-level keys the result should contain. The request ends with “Return the entered asset_tag as the only result key.” Direct A03 extraction at b51595c returned an empty output-key tuple and that ambiguity. No model or device requests were made. The independent oracle still requires the original text, typed tag, empty reader carrier actions in order, and a passing validation.

A03 can address free-text single-output declarations. B02 can rerun the same gate after integrating the fix. In an integrated checkout with the locked dependencies:

```sh
PYTHONPATH=.:shared/src:tests/platform w01-hello-world/.venv/bin/python - <<'PY'
from fastapi.testclient import TestClient
from nightshift.api import create_app
from nightshift.integration import local_mock_services
from practice_request import probe

app = create_app(db_path=":memory:", services=local_mock_services(device_set="sim-1"))
with TestClient(app, base_url="http://127.0.0.1") as client:
    print(probe(client))
PY
```
