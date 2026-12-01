"""Run the real local Prefect API over HTTPX's in-process transport, without a listener."""

from contextlib import asynccontextmanager

import httpx
from fastapi.testclient import TestClient
from prefect.client.orchestration import PrefectClient, SyncPrefectClient
from prefect.events.clients import NullEventsClient
from prefect.events.worker import EventsWorker
from prefect.server.api.server import create_app
from prefect.settings import (
    PREFECT_API_BLOCKS_REGISTER_ON_START,
    PREFECT_API_URL,
    PREFECT_HOME,
    PREFECT_MEMO_STORE_PATH,
    PREFECT_LOCAL_STORAGE_PATH,
    PREFECT_LOGGING_TO_API_ENABLED,
    PREFECT_SERVER_ANALYTICS_ENABLED,
    PREFECT_SERVER_DATABASE_CONNECTION_URL,
    temporary_settings,
)


@asynccontextmanager
async def local_prefect_api(tmp_path, monkeypatch):
    settings = {
        PREFECT_HOME: tmp_path,
        PREFECT_API_BLOCKS_REGISTER_ON_START: False,
        PREFECT_MEMO_STORE_PATH: tmp_path / "memo.toml",
        PREFECT_LOCAL_STORAGE_PATH: tmp_path / "storage",
        PREFECT_API_URL: "http://prefect.test/api",
        PREFECT_SERVER_DATABASE_CONNECTION_URL: f"sqlite+aiosqlite:///{tmp_path / 'prefect.db'}",
        PREFECT_SERVER_ANALYTICS_ENABLED: False,
        PREFECT_LOGGING_TO_API_ENABLED: False,
    }
    with (
        temporary_settings(updates=settings),
        TestClient(create_app(ephemeral=True, ignore_cache=True), raise_server_exceptions=False) as server,
    ):

        def route(request):
            assert request.url.host == "prefect.test"
            reply = server.request(request.method, str(request.url), headers=request.headers, content=request.content)
            return httpx.Response(
                reply.status_code,
                content=reply.content,
                headers={"content-type": reply.headers.get("content-type", "")},
            )

        transport = httpx.MockTransport(route)

        def wrap(factory):
            def init(self, api, **kwargs):
                assert api == "http://prefect.test/api"
                options = {**(kwargs.pop("httpx_settings", None) or {}), "transport": transport}
                factory(self, api, httpx_settings=options, **kwargs)

            return init

        for cls in (PrefectClient, SyncPrefectClient):
            monkeypatch.setattr(cls, "__init__", wrap(cls.__init__))
        EventsWorker.set_client_override(NullEventsClient)
        try:
            yield
        finally:
            await EventsWorker.instance().drain()
            EventsWorker.set_client_override(None)
