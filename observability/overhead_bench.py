"""Per-request overhead of the vq360_observability middleware (L16.1). Run inside any service image (FastAPI + httpx).

Drives a trivial FastAPI route in-process through the ASGI interface (no network, no server) three ways:
no instrumentation, VQ360_METRICS_ENABLED=false (kill switch), and enabled. Modes are interleaved round by round to cancel machine drift; the MINIMUM per mode over the rounds is the robust
estimate (noise only adds time). The route is async so the thread pool does not dominate the measurement.
"""
# ruff: noqa: E501
import asyncio
import json
import os
import statistics
import time

import httpx
from fastapi import FastAPI
from vq360_observability import install_metrics, new_registry

N, ROUNDS = 2000, 9


def build(mode: str) -> FastAPI:
    app = FastAPI()

    @app.get("/work/{item}")
    async def work(item: str) -> dict:
        return {"item": item, "sum": sum(range(200))}  # a small, fixed amount of real work

    if mode != "none":
        os.environ["VQ360_METRICS_ENABLED"] = "true" if mode == "enabled" else "false"
        install_metrics(app, version="bench", registry=new_registry())
    return app


async def measure(app: FastAPI) -> float:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
        for _ in range(300):  # warm-up
            await client.get("/work/a")
        start = time.perf_counter()
        for _ in range(N):
            await client.get("/work/a")
        return (time.perf_counter() - start) / N * 1e6


runs: dict[str, list[float]] = {"none": [], "disabled": [], "enabled": []}
for _ in range(ROUNDS):
    for mode in runs:
        runs[mode].append(asyncio.run(measure(build(mode))))
result = {mode: round(min(values), 1) for mode, values in runs.items()}
result["median"] = {mode: round(statistics.median(values), 1) for mode, values in runs.items()}
result["overhead_enabled_us"] = round(result["enabled"] - result["none"], 1)
result["overhead_enabled_pct"] = round(100 * (result["enabled"] - result["none"]) / result["none"], 1)
result["overhead_disabled_us"] = round(result["disabled"] - result["none"], 1)
print(json.dumps(result))
