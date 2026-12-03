"""Pinterest OAuth 2.0 helper for reading personal Business boards."""

from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse
import webbrowser

import httpx

PINTEREST_AUTH_ENDPOINT = "https://www.pinterest.com/oauth/"
PINTEREST_TOKEN_ENDPOINT = "https://api.pinterest.com/v5/oauth/token"


def build_pinterest_auth_url(
    client_id: str,
    redirect_uri: str,
    state: str,
    scopes: tuple[str, ...] = ("boards:read", "pins:read"),
) -> str:
    query = urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": ",".join(scopes),
            "state": state,
        }
    )
    return f"{PINTEREST_AUTH_ENDPOINT}?{query}"


def exchange_pinterest_code(
    client_id: str,
    client_secret: str,
    code: str,
    redirect_uri: str,
    http_client: httpx.Client | None = None,
) -> dict[str, Any]:
    client = http_client or httpx.Client(timeout=30.0)
    close_after = http_client is None
    try:
        resp = client.post(
            PINTEREST_TOKEN_ENDPOINT,
            auth=(client_id, client_secret),
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
            },
        )
    finally:
        if close_after:
            client.close()

    resp.raise_for_status()
    payload = dict(resp.json())
    expires_in = int(payload.get("expires_in", 2592000))
    payload["expires_at"] = (
        datetime.now(timezone.utc) + timedelta(seconds=expires_in)
    ).isoformat()
    return payload


def run_local_oauth_flow(
    client_id: str,
    client_secret: str,
    token_out_path: Path,
    port: int = 8765,
    state: str = "carousel_engine",
) -> dict[str, Any]:
    redirect_uri = f"http://127.0.0.1:{port}/callback"
    captured: dict[str, str] = {}

    class CallbackHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            params = parse_qs(parsed.query)
            captured["code"] = (params.get("code") or [""])[0]
            captured["state"] = (params.get("state") or [""])[0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<h1>Pinterest connected. You may close this tab.</h1>")

        def log_message(self, format: str, *args: Any) -> None:
            return

    auth_url = build_pinterest_auth_url(client_id, redirect_uri, state=state)
    webbrowser.open(auth_url)
    server = HTTPServer(("127.0.0.1", port), CallbackHandler)
    server.handle_request()
    server.server_close()

    if captured.get("state") != state or not captured.get("code"):
        raise RuntimeError("Invalid or incomplete Pinterest OAuth callback.")

    token_data = exchange_pinterest_code(
        client_id=client_id,
        client_secret=client_secret,
        code=captured["code"],
        redirect_uri=redirect_uri,
    )
    token_out_path.parent.mkdir(parents=True, exist_ok=True)
    token_out_path.write_text(json.dumps(token_data, indent=2), encoding="utf-8")
    return token_data
