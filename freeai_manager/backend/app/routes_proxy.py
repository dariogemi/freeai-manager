"""OpenAI-compatible (/v1/*) and Anthropic-compatible (/v1/messages) proxy routes."""

from __future__ import annotations

import hmac
import json
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse

from .db import Database
from .router_engine import (
    RouterEngine,
    RoutingError,
    anthropic_request_to_openai,
    openai_response_to_anthropic,
)

router = APIRouter(prefix="/v1", tags=["proxy"])


def verify_gateway_auth(request: Request) -> None:
    db: Database = request.app.state.db
    expected = str(db.get_setting("gateway_api_key", "") or "").strip()
    if not expected:
        return
    auth_header = request.headers.get("authorization", "")
    token = ""
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
    if not token:
        token = request.headers.get("x-api-key", "").strip()
    if not token or not hmac.compare_digest(token, expected):
        raise HTTPException(status_code=401, detail="Invalid or missing gateway API key")


@router.get("/models", dependencies=[Depends(verify_gateway_auth)])
async def list_models(request: Request) -> dict[str, Any]:
    db: Database = request.app.state.db
    now = int(time.time())
    data: list[dict[str, Any]] = []

    for pool in db.fetch_all("SELECT slug, name, description FROM pools WHERE enabled = 1 ORDER BY is_system DESC, slug ASC"):
        data.append(
            {
                "id": pool["slug"],
                "object": "model",
                "created": now,
                "owned_by": "freeai-manager-pool",
                "name": pool["name"],
                "description": pool["description"],
            }
        )

    for asst in db.fetch_all("SELECT slug, name, description FROM assistants WHERE enabled = 1 ORDER BY slug ASC"):
        data.append(
            {
                "id": f"assistant:{asst['slug']}",
                "object": "model",
                "created": now,
                "owned_by": "freeai-manager-assistant",
                "name": asst["name"],
                "description": asst["description"],
            }
        )

    for m in db.fetch_all(
        """
        SELECT DISTINCT m.provider_id, m.model_id, m.display_name
        FROM models m
        INNER JOIN api_keys k ON k.provider_id = m.provider_id
        WHERE m.enabled = 1 AND k.enabled = 1
        ORDER BY m.provider_id, m.model_id
        """
    ):
        data.append(
            {
                "id": f"{m['provider_id']}/{m['model_id']}",
                "object": "model",
                "created": now,
                "owned_by": m["provider_id"],
                "name": m["display_name"],
            }
        )

    return {"object": "list", "data": data}


@router.post("/chat/completions", dependencies=[Depends(verify_gateway_auth)])
async def chat_completions(request: Request):
    engine: RouterEngine = request.app.state.router_engine
    body = await request.json()
    if not isinstance(body, dict) or not isinstance(body.get("messages"), list):
        raise HTTPException(status_code=400, detail="Request body must include a 'messages' array")

    try:
        if body.get("stream"):
            cand, stream_iter = await engine.chat_completion_stream(body)
            headers = {
                "X-FreeAI-Provider": cand.provider_id,
                "X-FreeAI-Model": cand.model_id,
                "X-FreeAI-Key-Id": str(cand.key_id),
                "Cache-Control": "no-cache",
            }
            return StreamingResponse(stream_iter, media_type="text/event-stream", headers=headers)

        res = await engine.chat_completion(body)
        headers = {
            "X-FreeAI-Provider": res.provider_id,
            "X-FreeAI-Model": res.model_id,
            "X-FreeAI-Key-Id": str(res.key_id),
            "X-FreeAI-Latency-Ms": str(round(res.latency_ms, 1)),
            "X-FreeAI-Attempts": str(res.attempts),
            "X-FreeAI-Category": res.category,
            "X-FreeAI-Web-Search": "1" if res.web_search_used else "0",
        }
        return JSONResponse(content=res.payload, headers=headers)
    except RoutingError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"error": {"message": str(exc), "attempts": exc.attempts}})


@router.post("/embeddings", dependencies=[Depends(verify_gateway_auth)])
async def embeddings(request: Request):
    engine: RouterEngine = request.app.state.router_engine
    body = await request.json()
    try:
        res = await engine.embeddings(body)
        return JSONResponse(
            content=res.payload,
            headers={
                "X-FreeAI-Provider": res.provider_id,
                "X-FreeAI-Model": res.model_id,
                "X-FreeAI-Key-Id": str(res.key_id),
                "X-FreeAI-Latency-Ms": str(round(res.latency_ms, 1)),
            },
        )
    except RoutingError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"error": {"message": str(exc)}})


@router.post("/messages", dependencies=[Depends(verify_gateway_auth)])
async def anthropic_messages(request: Request):
    engine: RouterEngine = request.app.state.router_engine
    body = await request.json()
    if not isinstance(body, dict) or not isinstance(body.get("messages"), list):
        raise HTTPException(status_code=400, detail="Request body must include a 'messages' array")

    oai_body = anthropic_request_to_openai(body)
    try:
        res = await engine.chat_completion({**oai_body, "stream": False})
        anth = openai_response_to_anthropic(res.payload)
        headers = {
            "X-FreeAI-Provider": res.provider_id,
            "X-FreeAI-Model": res.model_id,
            "X-FreeAI-Key-Id": str(res.key_id),
            "X-FreeAI-Latency-Ms": str(round(res.latency_ms, 1)),
        }
        if body.get("stream"):
            async def _sse():
                yield f"event: message_start\ndata: {json.dumps({'type': 'message_start', 'message': {**anth, 'content': []}})}\n\n".encode("utf-8")
                for idx, block in enumerate(anth["content"]):
                    if block.get("type") == "text":
                        yield f"event: content_block_start\ndata: {json.dumps({'type': 'content_block_start', 'index': idx, 'content_block': {'type': 'text', 'text': ''}})}\n\n".encode("utf-8")
                        yield f"event: content_block_delta\ndata: {json.dumps({'type': 'content_block_delta', 'index': idx, 'delta': {'type': 'text_delta', 'text': block['text']}})}\n\n".encode("utf-8")
                        yield f"event: content_block_stop\ndata: {json.dumps({'type': 'content_block_stop', 'index': idx})}\n\n".encode("utf-8")
                yield f"event: message_delta\ndata: {json.dumps({'type': 'message_delta', 'delta': {'stop_reason': anth['stop_reason'], 'stop_sequence': None}, 'usage': {'output_tokens': anth['usage']['output_tokens']}})}\n\n".encode("utf-8")
                yield b"event: message_stop\ndata: {\"type\": \"message_stop\"}\n\n"

            return StreamingResponse(_sse(), media_type="text/event-stream", headers=headers)
        return JSONResponse(content=anth, headers=headers)
    except RoutingError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"type": "error", "error": {"type": "api_error", "message": str(exc)}},
        )
