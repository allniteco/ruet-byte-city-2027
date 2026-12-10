"""HTTP layer: GET /health and POST /decide (Problem Statement §5)."""
from __future__ import annotations

import json

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from .sequencer import Registry, wait
from .validation import ApiError, fingerprint, load_json, parse_body, parse_envelope

app = FastAPI(title="Night Watch", docs_url=None, redoc_url=None, openapi_url=None)
registry = Registry()


def _json(status: int, body: dict) -> Response:
    # ensure_ascii=False keeps Unicode; Python ints keep full precision
    return Response(json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
                    status_code=status, media_type="application/json")


@app.exception_handler(StarletteHTTPException)
async def _http_error(_: Request, exc: StarletteHTTPException) -> Response:
    return JSONResponse({"error": "NOT_FOUND" if exc.status_code == 404 else "METHOD_NOT_ALLOWED"},
                        status_code=exc.status_code)


@app.get("/health")
async def health() -> Response:
    return _json(200, {"status": "ok"})


@app.post("/decide")
async def decide(request: Request) -> Response:
    raw = await request.body()
    try:
        obj = load_json(raw)
        sid, seq, etype = parse_envelope(obj)
        session = registry.get(sid)
        if session is None and etype != "SESSION_START":
            raise ApiError(400, "UNKNOWN_SESSION")
        event = parse_body(obj, etype)
        if etype == "SESSION_START" and session is None:
            if seq != 1:
                raise ApiError(400, "INVALID_FIELD")
        if etype not in ("SESSION_START",) and "account_id" in event:
            accounts = (session.night.available if session else {})
            if event["account_id"] not in accounts:
                raise ApiError(400, "UNKNOWN_ACCOUNT")
            if event.get("rail") == "INTERNAL" and event["counterparty"]["account_id"] not in accounts:
                raise ApiError(400, "UNKNOWN_ACCOUNT")
            # §7.4: account_id is always the event customer's account; INTERNAL pays another A- account
            if session.night.owner[event["account_id"]] != event["customer"]["id"]:
                raise ApiError(400, "INVALID_FIELD")
            if event.get("rail") == "INTERNAL" and event["counterparty"]["account_id"] == event["account_id"]:
                raise ApiError(400, "INVALID_FIELD")
    except ApiError as err:
        return _json(err.status, {"error": err.code})

    fp = fingerprint(event)  # normalized: unlisted fields are ignored (§7.2), received_at excluded
    if session is None:
        session = registry.start(sid, fp, event)
    status, body = await wait(session.submit(seq, fp, event))
    return _json(status, body)
