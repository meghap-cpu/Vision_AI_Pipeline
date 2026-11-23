"""A slow or stuck database never freezes the hub: the handlers that touch the database run on worker threads, so
the event loop (every other request, /health included) keeps going. No database needed: the pool is faked.
Run in the hub container: python -m tests.test_not_blocking"""
import asyncio
import contextlib
import inspect
import time

from app import main

STALL_S = 1.0


@contextlib.contextmanager
def stuck_db():
    time.sleep(STALL_S)  # like a pool with no free connection, or Postgres stalled
    raise RuntimeError("database stalled")
    yield


async def call(route, **kw):
    """Calls a route the way FastAPI does: its dependencies awaited, a plain def on a worker thread."""
    from fastapi.dependencies.utils import solve_dependencies  # noqa: F401 (only to be sure FastAPI is there)
    from starlette.concurrency import run_in_threadpool
    if inspect.iscoroutinefunction(route.endpoint):
        return await route.endpoint(**kw)
    return await run_in_threadpool(route.endpoint, **kw)


class Req:
    def __init__(self, body):
        self._b = body
    async def json(self):
        import json; return json.loads(self._b)
    async def body(self):
        return self._b


async def loop_delay_during(coro):
    """How late a 10 ms timer fires while coro runs: the event loop's freeze."""
    t = time.perf_counter()
    task = asyncio.ensure_future(coro)  # starts at the next await, like a request arriving
    await asyncio.sleep(0.01)
    late = time.perf_counter() - t - 0.01
    with contextlib.suppress(Exception):
        await task
    return late


def run():
    main.pool.connection = stuck_db
    routes = {r.path: r for r in main.app.routes if getattr(r, "methods", None) and "POST" in r.methods}
    eid = "12345678-1234-1234-1234-123456789abc"
    cases = {"/api/v1/events": dict(body=b'[{"event_id": "x"}]'),
             "/api/v1/evidence/{event_id}": dict(event_id=eid, body=b"\xff\xd8 jpeg"),
             "/api/v1/nodes/{node_id}/health": dict(node_id="n1", body=b'{"uptime_s": 1}'),
             "/api/v1/incidents/{incident_id}/close": dict(incident_id="i1", body=b'{"by": "me"}')}
    for path, kw in cases.items():
        route, body = routes[path], kw.pop("body")
        params = inspect.signature(route.endpoint).parameters
        if "request" in params:  # old shape: reads the body itself
            kw["request"] = Req(body)
        else:  # new shape: the body comes from an async dependency
            name = next(n for n in params if n not in kw)
            kw[name] = asyncio.run(params[name].default.dependency(Req(body)))
        late = asyncio.run(loop_delay_during(call(route, **kw)))
        assert late < 0.3, f"{path}: the event loop froze {late:.2f} s while the database stalled {STALL_S} s"
    print(f"ok  a database stalled {STALL_S:g} s freezes none of the {len(cases)} handlers' event loop")
    print("PASS: a slow database never freezes the hub")


if __name__ == "__main__":
    run()
