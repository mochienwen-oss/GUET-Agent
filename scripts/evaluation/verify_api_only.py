"""Check that the shipped FastAPI app never serves a legacy Web build.

Run using server dependencies. With the portable runtime only, --routing-and-auth
uses lightweight adapters for unrelated optional sidecars while importing the
actual application, auth, timetable and classroom routers. No lifespan runs,
no live providers are reachable, and all local state is disposable.
"""
from argparse import ArgumentParser
import asyncio
from contextlib import asynccontextmanager
from importlib import import_module
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import ModuleType
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[2]


def router_stub(name):
    from fastapi import APIRouter

    parent, attr = name.rsplit(".", 1)
    module = ModuleType(name)
    module.router = APIRouter()
    sys.modules[name] = module
    setattr(import_module(parent), attr, module)


def isolate_optional_routes():
    modules = (
        "artifacts.routes", "campus.task_routes", "campus.portal.routes",
        "conversations.routes", "knowledge.routes.catalog", "knowledge.routes.review",
        "memory.routes", "notifications.routes", "presentations.routes",
    )
    for name in modules:
        router_stub(name)

    @asynccontextmanager
    async def no_startup(_app):
        yield

    lifespan = ModuleType("application.lifespan")
    lifespan.lifespan = no_startup
    sys.modules[lifespan.__name__] = lifespan
    return modules


async def smoke(app, routing_and_auth):
    from httpx import ASGITransport, AsyncClient

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test.invalid") as client:
        retired = ["/", "/index.html", "/login", "/profile", "/admin", "/assets/old.js", "/missing"]
        for path in retired:
            res = await client.get(path, headers={"Accept": "text/html"})
            assert res.status_code == 404 and "text/html" not in res.headers["content-type"], path
            assert "LEGACY_WEB_MUST_NOT_BE_SERVED" not in res.text, path
        res = await client.get("/api/health")
        assert res.status_code == 200 and res.json() == {"status": "ok"}
        assert (await client.get("/api/missing")).status_code == 404
        protected = ["/api/auth/me", "/api/campus/course-table"]
        if not routing_and_auth:
            protected += ["/api/portal/overview", "/api/profile/email-notifications"]
        for path in protected:
            res = await client.get(path)
            assert res.status_code in (401, 403), (path, res.status_code)
    return {"retired": retired, "protected": protected}


def main():
    args = ArgumentParser(description=__doc__)
    args.add_argument("--routing-and-auth", action="store_true")
    opts = args.parse_args()
    with TemporaryDirectory(prefix="guet-api-only-") as td:
        fixture = Path(td)
        dist = fixture / "frontend" / "dist"
        dist.mkdir(parents=True)
        old = dist / "index.html"
        old.write_text("<title>LEGACY_WEB_MUST_NOT_BE_SERVED</title>", encoding="utf-8")
        sys.path.insert(0, str(REPO / "backend"))
        from core import paths
        from core import platform_boot  # noqa: F401

        keep = ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "HOME", "USERPROFILE")
        env = {k: v for k, v in os.environ.items() if k.upper() in keep}
        env["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"
        env["ADMIN_PASSWORD"] = "test-api-sentinel-no-creation"
        blocked = AssertionError("External socket disabled in API-only acceptance")
        # Build asyncio's internal wakeup socketpair before blocking connects
        # (Windows implements it with a local loopback pair). ASGI calls below
        # go through transport directly, not through any listening server.
        with asyncio.Runner() as runner:
            runner.get_loop()
            with (patch.dict(os.environ, env, clear=True), patch.object(paths, "PROJECT_ROOT", fixture),
                  patch("socket.create_connection", side_effect=blocked),
                  patch("socket.socket.connect", side_effect=blocked),
                  patch("socket.socket.connect_ex", side_effect=blocked)):
                mocked = isolate_optional_routes() if opts.routing_and_auth else ()
                from application.app import app

                result = runner.run(smoke(app, opts.routing_and_auth))
                assert not any(getattr(r, "name", None) == "static" for r in app.routes)
        print(json.dumps({"status": "PASS", "scope": "actual app, local auth/campus" if mocked else "full API router set",
                          "optional_route_adapters": list(mocked), "sentinel_present": old.is_file(), **result}))


if __name__ == "__main__":
    main()
