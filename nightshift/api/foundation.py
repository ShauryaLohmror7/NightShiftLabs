"""Read-only local API for the committed A01 contract examples."""

import json
from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException, Response

CONTRACT_ROOT = Path(__file__).resolve().parents[2] / "contracts" / "v1"


def fixture_router(root: Path = CONTRACT_ROOT) -> APIRouter:
    router = APIRouter(prefix="/api/fixtures", tags=["Development fixtures"])

    def available() -> list[str]:
        try:
            catalog = json.loads((root / "schema.json").read_text(encoding="utf-8"))
            return sorted(
                name for name in catalog["$defs"]
                if name.isidentifier() and (root / "fixtures" / f"{name}.json").is_file()
            )
        except (OSError, ValueError, KeyError) as error:
            raise HTTPException(503, "The contract catalog is unavailable") from error

    @router.get("")
    def list_fixtures() -> dict:
        return {"source": "fixture", "models": available()}

    @router.get("/{model}")
    def get_fixture(model: str, response: Response):
        if model not in available():
            raise HTTPException(404, "Unknown fixture model")
        try:
            value = json.loads((root / "fixtures" / f"{model}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise HTTPException(503, "The contract fixture is unavailable") from error
        response.headers["X-Nightshift-Source"] = "fixture"
        response.headers["Cache-Control"] = "no-store"
        return value

    return router


def create_app(root: Path = CONTRACT_ROOT) -> FastAPI:
    app = FastAPI(title="Nightshift Labs", version="1", docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.include_router(fixture_router(root))
    return app


app = create_app()
