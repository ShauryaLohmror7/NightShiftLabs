"""Exercise the starter workflow against an in-process Prefect server in restricted worktrees."""

import pytest
from prefect.client.orchestration import PrefectClient
from prefect.context import AsyncClientContext
from prefect.server.api.server import create_app
from prefect.settings import PREFECT_API_DATABASE_CONNECTION_URL, PREFECT_LOGGING_TO_API_ENABLED, temporary_settings
from w01_hello_world.workflow import hello_world


@pytest.mark.asyncio
async def test_official_hello_world(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PREFECT_SERVER_ANALYTICS_ENABLED", "false")
    with temporary_settings(
        updates={
            PREFECT_API_DATABASE_CONNECTION_URL: f"sqlite+aiosqlite:///{tmp_path}/prefect.db",
            PREFECT_LOGGING_TO_API_ENABLED: False,
        }
    ):
        app = create_app(ephemeral=True, ignore_cache=True)
        client = PrefectClient(app)
        monkeypatch.setattr("prefect.context.get_client", lambda **_: client)
        async with AsyncClientContext():
            state = await hello_world(return_state=True)
            assert state.is_completed()
            run = await client.read_flow_run(state.state_details.flow_run_id)
            assert run.state.is_completed()
