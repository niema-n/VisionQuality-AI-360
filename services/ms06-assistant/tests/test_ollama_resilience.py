"""Bound model latency and report an unavailable or slow model with distinct, retryable errors."""

import httpx
import pytest
from fastapi.testclient import TestClient
from vq360_jwt_contract import Audience

from ms06_assistant.api import create_app
from ms06_assistant.assistant import Ollama
from ms06_assistant.contracts import Problem
from ms06_assistant.settings import Settings
from tests.test_assistant import AUTH, components, new, send  # noqa: F401

DIGEST = "afc393e3572c07db0bc84aa460d928a16c75f3fbb9ca9e0dccc4fbd2dafb573e"
MODEL = "qwen3-vl:2b-instruct"
CHAT = {"model": MODEL, "done": True, "message": {"role": "assistant", "content": "ok"}}


def fake(resident, chat=None, *, calls):
    def transport(origin, path, **kwargs):
        calls.append((path, kwargs))
        if path == "/api/tags":
            return {"models": [{"name": MODEL, "digest": DIGEST}]}
        if path == "/api/ps":
            return {"models": [{"name": MODEL, "digest": DIGEST}] if resident else []}
        if isinstance(chat, Exception):
            raise chat
        return chat or CHAT

    return transport


def ask(resident, chat=None, **settings):
    calls = []
    model = Ollama(Settings(**settings), fake(resident, chat, calls=calls))
    return model.chat("system", [{"role": "user", "content": "hello"}]), calls


def chat_call(calls):
    return next(kwargs for path, kwargs in calls if path == "/api/chat")


def test_warm_model_uses_turn_budget_and_configured_keep_alive():
    _, calls = ask(True, keep_alive="2h", turn_seconds=20)
    sent = chat_call(calls)
    assert sent["seconds"] == 20 and sent["payload"]["keep_alive"] == "2h"


def test_cold_model_gets_the_load_budget():
    _, calls = ask(False, cold_start_seconds=200)
    assert chat_call(calls)["seconds"] == 200


def test_image_turns_keep_at_least_the_image_budget():
    calls = []
    model = Ollama(Settings(), fake(True, calls=calls))
    model.chat("s", [{"role": "user", "content": "x", "images": ["AAAA"]}])
    assert chat_call(calls)["seconds"] == 90


def test_default_keep_alive_outlives_the_previous_five_minutes():
    assert Settings().keep_alive == "30m"
    with pytest.raises(ValueError):
        Settings(keep_alive="forever")


def test_timeout_and_unreachable_server_are_different_errors():
    with pytest.raises(Problem) as slow:
        ask(False, httpx.ReadTimeout("slow"))
    assert (slow.value.status, slow.value.code) == (504, "model_timeout")
    with pytest.raises(Problem) as down:
        ask(True, httpx.ConnectError("refused"))
    assert (down.value.status, down.value.code) == (503, "model_unavailable")


def test_unreachable_process_list_is_treated_as_cold_not_as_failure():
    def transport(origin, path, **kwargs):
        if path == "/api/ps":
            raise httpx.ConnectError("refused")
        return {"models": [{"name": MODEL, "digest": DIGEST}]} if path == "/api/tags" else CHAT

    assert Ollama(Settings(), transport).loaded() is False


def test_unexpected_model_identity_is_rejected():
    with pytest.raises(Problem) as error:
        ask(True, {"model": "other", "done": True, "message": {}})
    assert error.value.code == "model_unavailable"


@pytest.mark.parametrize("status,code", [(503, "model_unavailable"), (504, "model_timeout")])
def test_model_failure_is_retryable_and_leaves_history_untouched(components, status, code):  # noqa: F811
    config, verifiers, business, model, _ = components
    model.error = Problem(status, code)
    with TestClient(create_app(config, verifiers=verifiers, model=model, business=business)) as client:
        path = new(client)
        reply = send(client, path, **{"X-ms04-Authorization": "Bearer access-" + Audience.MODELS})
        history = client.get(path, headers=AUTH)
    assert reply.status_code == status and reply.json() == {"code": code}
    assert reply.headers["Retry-After"] == "10"
    assert history.json()["turns"] == []
