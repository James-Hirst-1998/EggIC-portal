"""The outside API: a link to a photo in, its egg cases out. Contract: docs/api.md.

Plain FastAPI with nothing Modal in it, so test_api.py runs it without a GPU. It checks
the key, fetches the photo and rejects bad requests on a CPU; ``modal/app.py`` passes in
``identify`` (runs the model and waits) and ``submit`` (runs it, then posts the answer).
"""

from __future__ import annotations

import hmac
import io
import time
import traceback

import httpx
from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from PIL import Image, ImageFile
from starlette.exceptions import HTTPException

ImageFile.LOAD_TRUNCATED_IMAGES = True  # as inference.py: real phone photos sometimes are

MAX_MB = 30
FORMATS = ["JPEG", "PNG", "WEBP"]
IDS = ("file_id", "sighting_id")
RETAKE = "Lay them flat, not touching, {max_cases} or fewer per photo."
ADVICE = {
    "ok": None,
    "unsure": "The number of egg cases is not certain, so check this photo by eye. "
              "For a better photo: " + RETAKE,
    "too_many": "Too many egg cases to name one by one. " + RETAKE,
    "no_egg_case": "No egg case found. Try a closer, sharper photo of the egg case.",
}


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message

    def body(self) -> dict:
        return {"error": {"code": self.code, "message": self.message}}


FAILED = ApiError(500, "internal_error", "Something went wrong on our side. Try again.")


def fetch(url: str) -> bytes:
    """The photo behind a link, checked to be one the model can read."""
    raw = bytearray()
    try:
        with httpx.stream("GET", url, timeout=20) as resp:
            if resp.status_code != 200:
                raise ApiError(422, "image_unavailable",
                               f"The image link answered {resp.status_code}. It may have expired.")
            for chunk in resp.iter_bytes():
                raw += chunk
                if len(raw) > MAX_MB * 1024 * 1024:
                    raise ApiError(413, "image_too_large", f"The image is over {MAX_MB} MB.")
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        raise ApiError(422, "image_unavailable", "The image link could not be reached.") from exc
    check_image(bytes(raw))
    return bytes(raw)


def check_image(raw: bytes) -> None:
    try:
        Image.open(io.BytesIO(raw), formats=FORMATS).load()
    except Image.DecompressionBombError as exc:
        raise ApiError(413, "image_too_large", "The image has too many pixels.") from exc
    except Exception as exc:
        raise ApiError(415, "unsupported_image",
                       "The link did not return a readable JPEG, PNG or WebP image.") from exc


def outcome(result: dict) -> str:
    status, cases = result["segmenter"]["status"], result["cases"]
    if status == "too_many":
        return "too_many"
    if not cases:
        return "no_egg_case"
    if status == "unsure":
        return "unsure"
    if all(c["top"] == "NoEggCase" for c in cases):  # a weak "not an egg case"
        return "no_egg_case" if status == "no_egg_case" else "unsure"
    if status == "no_egg_case" and not cases[0]["confident"]:
        return "unsure"  # no outline found, and the species is only a guess
    return "ok"


def answer(ids: dict, result: dict) -> dict:
    """The model's reply (README, "What the API returns") as the outside contract."""
    kind = outcome(result)
    cases = [] if kind == "no_egg_case" else [{
        "n": c["n"],
        "species": c["top"],
        "name": c["top_name"],
        "latin": c["ranked"][0]["latin"],
        "confidence": round(c["confidence"], 4),
        "confident": c["confident"],
        "box": c["box"],
        "outline": c["outline"],
        "scores": {r["key"]: round(r["prob"], 4) for r in c["ranked"]},
    } for c in result["cases"]]

    species = {}
    for c in cases:
        s = species.setdefault(c["species"], {
            "species": c["species"], "name": c["name"], "latin": c["latin"],
            "count": 0, "confidence": 1.0, "confident": True})
        s["count"] += 1
        s["confidence"] = min(s["confidence"], c["confidence"])
        s["confident"] = s["confident"] and c["confident"]
    if kind == "unsure":
        for s in species.values():
            s["count"] = None

    advice = ADVICE[kind]
    return {
        **ids,
        "outcome": kind,
        "advice": advice and advice.format(max_cases=result["segmenter"]["max_cases"]),
        "count": len(cases) if kind in ("ok", "no_egg_case") else None,
        "species": list(species.values()),
        "cases": cases,
        "model": {"version": result["model_version"], "threshold": result["threshold"]},
    }


def deliver(ids: dict, url: str, key: str, identify, waits=(5, 30, 120)) -> None:
    """Run the model, then post the answer (or the error) to the caller's endpoint."""
    try:
        body = answer(ids, identify())
    except Exception as exc:
        traceback.print_exc()
        body = {**ids, **(exc if isinstance(exc, ApiError) else FAILED).body()}
    for wait in (*waits, None):
        try:
            httpx.post(url, json=body, headers={"X-API-Key": key}, timeout=30).raise_for_status()
            return
        except httpx.HTTPError as exc:
            print(f"callback for {ids} failed: {type(exc).__name__}: {exc}", flush=True)
            if wait is None:
                raise
            time.sleep(wait)


def create_app(key: str, identify, submit) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    def reply(err: ApiError, ids: dict | None = None) -> JSONResponse:
        return JSONResponse({**(ids or {}), **err.body()}, status_code=err.status)

    @app.exception_handler(HTTPException)
    async def http_error(_, exc):
        code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "invalid_request")
        return reply(ApiError(exc.status_code, code, "Use POST /v1/identify."))

    @app.post("/v1/identify")
    async def identify_photo(request: Request):
        given = request.headers.get("x-api-key", "")
        if not hmac.compare_digest(given.encode(), key.encode()):
            return reply(ApiError(401, "unauthorized", "Missing or wrong X-API-Key header."))
        try:
            req = await request.json()
        except ValueError:
            req = None
        if not isinstance(req, dict):
            return reply(ApiError(400, "invalid_request", "The body must be a JSON object."))
        ids = {k: req.get(k) for k in IDS}
        try:
            return await run_in_threadpool(handle, req, ids)
        except ApiError as err:
            return reply(err, ids)
        except Exception:
            traceback.print_exc()
            return reply(FAILED, ids)

    def handle(req: dict, ids: dict) -> JSONResponse:
        for name, value in ids.items():
            if type(value) not in (int, str) or value == "":
                raise ApiError(400, "invalid_request", f"{name} must be a string or a whole number.")
        callback = req.get("callback_url")
        for name, url in (("image_url", req.get("image_url")), ("callback_url", callback)):
            if name == "callback_url" and url is None:
                continue
            if not isinstance(url, str) or not url.startswith("https://"):
                raise ApiError(400, "invalid_request", f"{name} must be an https link.")
        raw = fetch(req["image_url"])
        if callback:
            submit(raw, ids, callback)
            return JSONResponse({**ids, "outcome": "accepted"}, status_code=202)
        return JSONResponse(answer(ids, identify(raw)))

    return app
