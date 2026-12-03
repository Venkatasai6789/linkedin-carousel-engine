"""OAuth 2.0 + OpenID Connect helpers for personal LinkedIn profile authorization."""

from __future__ import annotations

import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import secrets
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

LINKEDIN_AUTH_URL = "https://www.linkedin.com/oauth/v2/authorization"
LINKEDIN_TOKEN_URL = "https://www.linkedin.com/oauth/v2/accessToken"
DEFAULT_LINKEDIN_SCOPES = ("openid", "profile", "w_member_social")


class LinkedInOAuthError(RuntimeError):
    """Raised when LinkedIn OAuth authorization or token exchange fails."""


def build_linkedin_auth_url(
    client_id: str,
    redirect_uri: str = "http://127.0.0.1:8765/callback",
    state: str | None = None,
    scopes: tuple[str, ...] = DEFAULT_LINKEDIN_SCOPES,
) -> str:
    """Build the LinkedIn OAuth 2.0 authorization URL with OIDC + posting scopes."""
    query = urlencode(
        {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "state": state or secrets.token_urlsafe(16),
            "scope": " ".join(scopes),
        }
    )
    return f"{LINKEDIN_AUTH_URL}?{query}"


def exchange_linkedin_code(
    client_id: str,
    client_secret: str,
    code: str,
    redirect_uri: str = "http://127.0.0.1:8765/callback",
    http_client: httpx.Client | None = None,
) -> dict:
    """Exchange a LinkedIn authorization code for an access token payload."""
    client = http_client or httpx.Client(timeout=20.0)
    close_client = http_client is None
    try:
        resp = client.post(
            LINKEDIN_TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "client_id": client_id,
                "client_secret": client_secret,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        if resp.status_code >= 400:
            raise LinkedInOAuthError(f"LinkedIn token exchange failed ({resp.status_code}): {resp.text}")
        payload = resp.json()
        if "access_token" not in payload:
            raise LinkedInOAuthError("LinkedIn token response omitted access_token")
        return payload
    finally:
        if close_client:
            client.close()


def capture_linkedin_callback(
    port: int = 8765,
    expected_state: str | None = None,
    timeout_seconds: int = 180,
) -> str:
    """Listen locally on 127.0.0.1:<port>/callback for the LinkedIn OAuth code."""
    captured: dict[str, str | None] = {"code": None, "state": None, "error": None}

    class _CallbackHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path != "/callback":
                self.send_response(404)
                self.end_headers()
                return
            params = parse_qs(parsed.query)
            captured["code"] = (params.get("code") or [None])[0]
            captured["state"] = (params.get("state") or [None])[0]
            captured["error"] = (params.get("error_description") or params.get("error") or [None])[0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            body = (
                "<html><body><h2>LinkedIn authorization captured.</h2>"
                "<p>You can close this tab and return to your terminal.</p></body></html>"
            )
            self.wfile.write(body.encode("utf-8"))

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

    server = HTTPServer(("127.0.0.1", port), _CallbackHandler)
    server.timeout = timeout_seconds
    try:
        server.handle_request()
    finally:
        server.server_close()

    if captured["error"]:
        raise LinkedInOAuthError(f"LinkedIn OAuth denied: {captured['error']}")
    if not captured["code"]:
        raise LinkedInOAuthError("Timed out or did not receive an authorization code on localhost callback")
    if expected_state is not None:
        got_state = captured["state"] or ""
        if not hmac.compare_digest(got_state, expected_state):
            raise LinkedInOAuthError("LinkedIn OAuth callback state mismatch")
    return captured["code"]
