import json

import httpx
import pytest

from mcp_analyzer.client import Blocked, ShopMcpClient


def ok_body(products):
    return {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": json.dumps({"products": products})}]}}


def make(handler, **kw):
    sleeps = []
    t = [0.0]
    c = ShopMcpClient(http=httpx.Client(transport=httpx.MockTransport(handler)),
                      sleep=lambda s: (sleeps.append(s), t.__setitem__(0, t[0] + s)),
                      clock=lambda: t[0], **kw)
    return c, sleeps


def test_request_shape():
    seen = {}

    def h(req):
        seen["h"] = req.headers
        seen["b"] = json.loads(req.content)
        return httpx.Response(200, json=ok_body([{"id": "gid://shopify/p/1"}]))

    c, _ = make(h)
    out = c.search_catalog("quiet keyboard")
    assert out["products"][0]["id"] == "gid://shopify/p/1"
    assert seen["h"]["mcp-method"] == "tools/call" and seen["h"]["mcp-name"] == "search_catalog"
    args = seen["b"]["params"]["arguments"]["catalog"]
    assert args["context"]["address_country"] == "US" and args["pagination"]["limit"] == 50
    assert seen["b"]["params"]["_meta"]["io.modelcontextprotocol/protocolVersion"] == "2026-07-28"


def test_pacing():
    c, sleeps = make(lambda r: httpx.Response(200, json=ok_body([])), min_interval_s=20)
    c.search_catalog("a"); c.search_catalog("b")
    assert sleeps == [20]


def test_retry_after_once_then_ok():
    calls = []

    def h(req):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "30"})
        return httpx.Response(200, json=ok_body([]))

    c, sleeps = make(h, min_interval_s=0)
    c.search_catalog("a")
    assert 30 in sleeps and len(calls) == 2


@pytest.mark.parametrize("responses", [
    [httpx.Response(429, headers={"Retry-After": "1"}), httpx.Response(429, headers={"Retry-After": "1"})],
    [httpx.Response(429)],
    [httpx.Response(403)],
])
def test_blocked_stops(responses):
    it = iter(responses)
    c, _ = make(lambda r: next(it), min_interval_s=0)
    with pytest.raises(Blocked):
        c.search_catalog("a")


def test_sse_response():
    sse = "event: message\ndata: " + json.dumps(ok_body([{"id": "x"}])) + "\n\n"
    c, _ = make(lambda r: httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"}))
    assert c.search_catalog("a")["products"][0]["id"] == "x"
