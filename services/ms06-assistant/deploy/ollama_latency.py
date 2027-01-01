"""Measure cold (unloaded) and warm latency of the MS06 tool-planning call against the local Ollama."""

from __future__ import annotations

import argparse
import json
import statistics
import time
import urllib.request

SYSTEM = (
    "Sélectionne uniquement les outils métier nécessaires à la question actuelle. "
    "Si les droits ou des arguments manquent, ne demande aucune action. N'invente aucun identifiant."
)
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": n,
            "description": d,
            "parameters": {"additionalProperties": False, "properties": {}, "title": "Strict", "type": "object"},
        },
    }
    for n, d in (
        ("models", "Liste les versions de modèles du registre MS04"),
        ("products", "Liste les produits enregistrés dans le catalogue"),
    )
]
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def post(base, path, payload, timeout=300):
    request = urllib.request.Request(
        base + path, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}
    )
    with OPENER.open(request, timeout=timeout) as response:
        return json.loads(response.read())


def turn(base, model, keep_alive):
    payload = {
        "model": model,
        "stream": False,
        "think": False,
        "keep_alive": keep_alive,
        "options": {"num_gpu": 0, "num_ctx": 4096, "num_thread": 6, "num_predict": 128, "seed": 42, "temperature": 0},
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": "Liste les versions de modèles du registre MS04."},
        ],
        "tools": TOOLS,
    }
    began = time.monotonic()
    reply = post(base, "/api/chat", payload)
    return round(time.monotonic() - began, 2), bool(reply["message"].get("tool_calls"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:11434")
    parser.add_argument("--model", default="qwen3-vl:2b-instruct")
    parser.add_argument("--keep-alive", default="30m")
    parser.add_argument("--cold", type=int, default=2)
    parser.add_argument("--warm", type=int, default=5)
    args = parser.parse_args()
    cold, warm = [], []
    for _ in range(args.cold):
        post(args.url, "/api/generate", {"model": args.model, "keep_alive": 0})
        time.sleep(2)
        cold.append(turn(args.url, args.model, args.keep_alive))
    warm = [turn(args.url, args.model, args.keep_alive) for _ in range(args.warm)]
    seconds = lambda rows: [s for s, _ in rows]  # noqa: E731
    print(
        json.dumps(
            {
                "cold_seconds": seconds(cold),
                "warm_seconds": seconds(warm),
                "warm_median": statistics.median(seconds(warm)),
                "warm_max": max(seconds(warm)),
                "tool_call_every_time": all(ok for _, ok in cold + warm),
            }
        )
    )


if __name__ == "__main__":
    main()
