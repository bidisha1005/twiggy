"""Public boundary smoke check. Creates two simulated users. No token output."""
import json
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def check(condition, message):
    if not condition:
        raise ValueError(message)


def run(base):
    url = urlsplit(base)
    check(url.hostname and not url.username and not url.password and not url.query
          and not url.fragment and url.path in ("", "/")
          and (url.scheme == "https" or (url.scheme == "http"
          and url.hostname in ("localhost", "127.0.0.1", "::1"))),
          "Use an HTTPS origin or local HTTP origin without credentials")
    client = build_opener(NoRedirect)

    def request(path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = Request(base.rstrip("/") + path, data=data, headers={
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream" if path == "/mcp" else "*/*"})
        try:
            with client.open(req, timeout=45) as res:
                return res.status, res.headers.get_content_type(), res.read(200000)
        except HTTPError as exc:
            exc.close()
            return exc.code, "", b""

    code, mime, body = request("/")
    check(code == 200 and mime == "text/html" and body, "Root HTML failed")
    check(request("/healthz")[0] == 200, "Readiness failed")
    profile = dict(diet="veg", allergens=["peanut"], city="Bengaluru", budget=500)
    tokens = set()
    for _ in range(2):
        code, mime, body = request("/api/eval/token", profile)
        check(code == 200 and mime == "application/json", "Token HTTP contract failed")
        result = json.loads(body)
        check(isinstance(result, dict) and set(result) == {"token"}
              and isinstance(result["token"], str) and result["token"].strip(),
              "Token JSON contract failed")
        tokens.add(result["token"])
    check(len(tokens) == 2, "Repeated token")
    code, _, _ = request("/mcp", dict(jsonrpc="2.0", id=1, method="tools/list"))
    check(code == 401, "Missing bearer must return 401 without redirect")
    print("PASS root, readiness, two distinct tokens, MCP missing-bearer rejection")
    print("Still check identity isolation, authenticated Inspector and incognito UI.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python scripts/smoke.py https://YOUR-HOST")
    try:
        run(sys.argv[1])
    except (URLError, OSError, ValueError) as exc:
        sys.exit("FAIL " + (str(exc) if type(exc) is ValueError else type(exc).__name__))
