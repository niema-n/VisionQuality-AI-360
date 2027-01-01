"""Process one authorized WebSocket frame at a time through the existing vision engine."""

import json
from asyncio import timeout

from fastapi import WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool
from vq360_jwt_contract import InvalidAccessToken, PrincipalType

from .domain import VisionError


def infer_frame(vision, frame):
    recognition = vision.recognize(frame)
    if recognition["product"] is None:
        return {"status": "unknown", "recognition": recognition}
    analysis = vision.analyze(recognition["product"], frame, False)
    return {"status": "result", "recognition": recognition, "analysis": analysis}


async def stream_frames(socket: WebSocket, config, tokens, active, streams):
    if socket.headers.get("origin") not in config.live_origins:
        await socket.close(code=4403)
        return
    if not streams.acquire(blocking=False):
        # The origin is allowed: the refusal is explained to the portal instead of a bare close.
        await socket.accept()
        await socket.send_json({"status": "error", "code": "stream_capacity_reached"})
        await socket.close(code=4403)
        return
    try:
        await socket.accept()
        async with timeout(5):
            handshake = await socket.receive_text()
        if len(handshake) > 8192:
            await socket.close(code=4401)
            return
        token = json.loads(handshake)["token"]
        if not isinstance(token, str):
            await socket.close(code=4401)
            return
        principal = await run_in_threadpool(tokens.verify, token)
        if principal.kind != PrincipalType.USER or "inspections:create" not in principal.permissions:
            await socket.close(code=4403)
            return
        await socket.send_json({"status": "ready"})
        while True:
            async with timeout(30):
                frame = await socket.receive_bytes()
            if not frame or len(frame) > min(config.max_bytes, 2 * 1024**2):
                await socket.close(code=1009)
                return
            await run_in_threadpool(tokens.verify, token)
            if not active.acquire(blocking=False):
                await socket.send_json({"status": "error", "code": "analysis_capacity_reached"})
                continue
            try:
                result = await run_in_threadpool(infer_frame, socket.app.state.vision, frame)
            except VisionError as exc:
                result = {"status": "error", "code": exc.code}
            finally:
                active.release()
            await socket.send_json(result)
    except WebSocketDisconnect:
        pass
    except InvalidAccessToken:
        await socket.close(code=4401)
    except (TimeoutError, ValueError, KeyError, TypeError, RecursionError):
        await socket.close(code=1003)
    finally:
        streams.release()
