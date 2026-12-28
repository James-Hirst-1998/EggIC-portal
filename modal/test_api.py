"""The outside contract (docs/api.md), without Modal: python -m pytest modal/test_api.py"""

import io
import re
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

import api

KEY = "test-key"
BODY = {"file_id": 12345, "sighting_id": "125117", "image_url": "https://x.test/a.jpg"}


def photo(fmt="JPEG"):
    buf = io.BytesIO()
    Image.new("RGB", (32, 24)).save(buf, fmt)
    return buf.getvalue()


def case(top="ThornbackRay", confidence=0.97, n=1):
    return {"n": n, "top": top, "top_name": top, "confidence": confidence,
            "confident": confidence >= 0.95, "box": None, "outline": None,
            "ranked": [{"key": top, "name": top, "latin": "x", "prob": confidence}]}


def result(status="ok", *cases):
    return {"segmenter": {"status": status, "max_cases": 8}, "cases": list(cases),
            "model_version": "a+b", "threshold": 0.95}


@pytest.fixture
def served(monkeypatch):
    """client(link=(status, bytes), model=result or exception) -> a client; .sent holds submits."""
    def make(link=(200, photo()), model=result("ok", case())):
        real = httpx.Client
        monkeypatch.setattr(api.httpx, "stream", lambda m, url, **kw: real(
            transport=httpx.MockTransport(lambda _: httpx.Response(link[0], content=link[1]))
        ).stream(m, url))

        def identify(raw):
            if isinstance(model, Exception):
                raise model
            return model
        sent = []
        client = TestClient(api.create_app(KEY, identify, lambda *a: sent.append(a)))
        client.sent = sent
        return client
    return make


def post(client, body=BODY, key=KEY):
    return client.post("/v1/identify", json=body, headers={"X-API-Key": key})


def test_answer_carries_the_ids(served):
    r = post(served(model=result("ok", case(), case(confidence=0.6, n=2), case("SpottedRay", n=3))))
    d = r.json()
    assert r.status_code == 200 and (d["file_id"], d["sighting_id"]) == (12345, "125117")
    assert d["outcome"] == "ok" and d["advice"] is None and d["count"] == 3
    assert [(s["species"], s["count"], s["confidence"], s["confident"]) for s in d["species"]] == [
        ("ThornbackRay", 2, 0.6, False), ("SpottedRay", 1, 0.97, True)]


@pytest.mark.parametrize("res, kind, count, cases", [
    (result("ok", case()), "ok", 1, 1),
    (result("no_egg_case", case()), "ok", 1, 1),
    (result("no_egg_case", case(confidence=0.5)), "unsure", None, 1),
    (result("no_egg_case", case("NoEggCase", 0.5)), "no_egg_case", 0, 0),
    (result("ok", case("NoEggCase", 0.5)), "unsure", None, 1),
    (result("ok"), "no_egg_case", 0, 0),
    (result("unsure"), "no_egg_case", 0, 0),
    (result("unsure", case(confidence=0.5)), "unsure", None, 1),
    (result("too_many"), "too_many", None, 0),
])
def test_outcomes(served, res, kind, count, cases):
    d = post(served(model=res)).json()
    assert (d["outcome"], d["count"], len(d["cases"])) == (kind, count, cases)
    assert (d["advice"] is None) == (kind == "ok")
    if kind in ("unsure", "too_many"):
        assert "Lay them flat, not touching, 8 or fewer per photo." in d["advice"]
        assert all(s["count"] is None for s in d["species"])


@pytest.mark.parametrize("change, link, status, code", [
    ({"file_id": None}, (200, photo()), 400, "invalid_request"),
    ({"sighting_id": ""}, (200, photo()), 400, "invalid_request"),
    ({"image_url": "http://x.test/a.jpg"}, (200, photo()), 400, "invalid_request"),
    ({"callback_url": "ftp://x.test"}, (200, photo()), 400, "invalid_request"),
    ({}, (400, b"expired"), 422, "image_unavailable"),
    ({}, (200, b"x" * (api.MAX_MB * 1024 * 1024 + 1)), 413, "image_too_large"),
    ({}, (200, b"not a photo"), 415, "unsupported_image"),
    ({}, (200, photo("GIF")), 415, "unsupported_image"),
])
def test_bad_requests(served, change, link, status, code):
    r = post(served(link=link), {**BODY, **change})
    assert r.status_code == status and r.json()["error"]["code"] == code
    assert {"file_id", "sighting_id", "error"} == set(r.json())


def test_key_route_and_body(served):
    c = served()
    for r, status, code in [
        (post(c, key="wrong"), 401, "unauthorized"),
        (c.post("/v1/identify", json=BODY), 401, "unauthorized"),
        (c.post("/v1/identify", content="hi", headers={"X-API-Key": KEY}), 400, "invalid_request"),
        (c.get("/v1/identify"), 405, "method_not_allowed"),
        (c.get("/"), 404, "not_found"),
    ]:
        assert r.status_code == status and r.json()["error"]["code"] == code


def test_failures_hide_the_detail(served):
    r = post(served(model=RuntimeError("secret detail")))
    assert r.status_code == 500 and "secret" not in r.text
    r = post(served(model=api.ApiError(504, "timeout", "slow")))
    assert r.status_code == 504 and r.json()["error"]["code"] == "timeout"


def test_callback(served, monkeypatch):
    c = served()
    r = post(c, {**BODY, "callback_url": "https://y.test/in"})
    ids = {"file_id": 12345, "sighting_id": "125117"}
    assert r.status_code == 202 and r.json() == {**ids, "outcome": "accepted"}
    assert c.sent == [(photo(), ids, "https://y.test/in")]

    posts, codes = [], iter([500, 200, 200])

    def fake(url, json, headers, timeout):
        posts.append((json, headers))
        return httpx.Response(next(codes), request=httpx.Request("POST", url))
    monkeypatch.setattr(api.httpx, "post", fake)
    api.deliver(ids, "https://y.test/in", KEY, lambda: result("ok", case()), waits=(0,))
    assert len(posts) == 2 and posts[1][0]["outcome"] == "ok" and posts[1][1] == {"X-API-Key": KEY}

    def boom():
        raise RuntimeError("secret detail")
    api.deliver(ids, "https://y.test/in", KEY, boom, waits=())
    assert posts[2][0] == {**ids, **api.FAILED.body()}


def test_the_released_model_version_is_written_down():
    root = Path(__file__).resolve().parents[1]
    release = re.search(r'^MODEL_RELEASE = "(.+)"$', (root / "modal/app.py").read_text(), re.M)[1]
    rows = re.findall(r"^\| (\d+\.\d+) \|", (root / "docs/model-versions.md").read_text(), re.M)
    assert rows[0] == release
