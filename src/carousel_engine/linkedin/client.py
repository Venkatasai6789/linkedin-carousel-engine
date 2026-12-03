"""Official LinkedIn REST API client for documents, images, posts, and comments."""

from __future__ import annotations

import mimetypes
import os
from pathlib import Path
import time
from urllib.parse import quote, urlparse

import httpx

from carousel_engine.models import LinkedInPostDraft, PublishResult

DEFAULT_LINKEDIN_API_VERSION = os.getenv("LINKEDIN_API_VERSION", "202611")
LINKEDIN_API_BASE = "https://api.linkedin.com"


class LinkedInAPIError(RuntimeError):
    """Raised on non-auth LinkedIn REST API failures."""


class LinkedInAuthError(LinkedInAPIError):
    """Raised when LinkedIn rejects credentials or scopes (HTTP 401/403)."""


class LinkedInPartialPublishError(LinkedInAPIError):
    """Raised when the main post succeeded live on LinkedIn, but attaching the first comment failed."""

    def __init__(self, post_urn: str, asset_urn: str | None, message: str) -> None:
        super().__init__(message)
        self.post_urn = post_urn
        self.asset_urn = asset_urn


def _redact_url(url: str) -> str:
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path}"


class LinkedInClient:
    """Thin typed wrapper over LinkedIn's versioned REST API (/rest/* and /v2/userinfo)."""

    def __init__(
        self,
        access_token: str,
        author_urn: str | None = None,
        api_version: str = DEFAULT_LINKEDIN_API_VERSION,
        http_client: httpx.Client | None = None,
        poll_media_status: bool = False,
        poll_interval_seconds: float = 2.0,
        max_poll_attempts: int = 8,
    ) -> None:
        if not access_token.strip():
            raise LinkedInAuthError("LINKEDIN_ACCESS_TOKEN is empty or unset")
        self._access_token = access_token.strip()
        self.author_urn = author_urn
        self.api_version = api_version
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(timeout=30.0)
        self.poll_media_status = poll_media_status
        self.poll_interval_seconds = poll_interval_seconds
        self.max_poll_attempts = max_poll_attempts

    def __enter__(self) -> "LinkedInClient":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def _headers(self, json_body: bool = True) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self._access_token}",
            "X-Restli-Protocol-Version": "2.0.0",
            "Linkedin-Version": self.api_version,
        }
        if json_body:
            headers["Content-Type"] = "application/json"
        return headers

    @staticmethod
    def _raise_for_status(resp: httpx.Response, action: str) -> None:
        if resp.status_code in {401, 403}:
            raise LinkedInAuthError(
                f"LinkedIn auth/scope error during {action} (HTTP {resp.status_code}): {resp.text[:300]}"
            )
        if resp.status_code >= 400:
            raise LinkedInAPIError(
                f"LinkedIn API error during {action} (HTTP {resp.status_code}): {resp.text[:300]}"
            )

    def _send(self, method: str, url: str, action: str, **kwargs) -> httpx.Response:
        try:
            resp = self._client.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            raise LinkedInAPIError(
                f"Network error during {action} ({_redact_url(url)}): {type(exc).__name__}"
            ) from exc
        self._raise_for_status(resp, action)
        return resp

    def get_member_urn(self) -> str:
        """Resolve `urn:li:person:<sub>` via OpenID /v2/userinfo."""
        resp = self._send(
            "GET",
            f"{LINKEDIN_API_BASE}/v2/userinfo",
            "GET /v2/userinfo",
            headers={"Authorization": f"Bearer {self._access_token}"},
        )
        data = resp.json()
        sub = str(data.get("sub", "")).strip()
        if not sub:
            raise LinkedInAPIError("LinkedIn /v2/userinfo response missing 'sub' member identifier")
        urn = f"urn:li:person:{sub}"
        self.author_urn = urn
        return urn

    def _wait_for_media_available(self, resource_path: str, asset_urn: str) -> None:
        encoded = quote(asset_urn, safe="")
        url = f"{LINKEDIN_API_BASE}{resource_path}/{encoded}"
        for attempt in range(self.max_poll_attempts):
            resp = self._send(
                "GET",
                url,
                f"GET {resource_path}/{{urn}}",
                headers=self._headers(json_body=False),
            )
            status = str(resp.json().get("status", "")).upper()
            if status == "AVAILABLE":
                return
            if status == "PROCESSING_FAILED":
                raise LinkedInAPIError(f"LinkedIn rejected uploaded asset {asset_urn}: status=PROCESSING_FAILED")
            if attempt + 1 < self.max_poll_attempts:
                time.sleep(self.poll_interval_seconds)
        raise LinkedInAPIError(f"Timed out waiting for LinkedIn asset processing: {asset_urn}")

    def _upload_media(
        self,
        init_path: str,
        status_resource_path: str,
        owner_urn: str,
        file_path: Path,
        urn_field: str,
        default_mime: str,
    ) -> str:
        """Initialize a LinkedIn media upload, PUT raw bytes, and optionally wait until AVAILABLE."""
        init_resp = self._send(
            "POST",
            f"{LINKEDIN_API_BASE}{init_path}",
            f"POST {init_path}",
            headers=self._headers(json_body=True),
            json={"initializeUploadRequest": {"owner": owner_urn}},
        )
        value = init_resp.json().get("value", {})
        upload_url = str(value.get("uploadUrl", "")).strip()
        asset_urn = str(value.get(urn_field, "")).strip()
        if not upload_url or not asset_urn:
            raise LinkedInAPIError(f"Malformed initializeUpload response for {urn_field}: {value}")

        guessed_mime, _ = mimetypes.guess_type(file_path.name)
        mime_type = guessed_mime or default_mime
        raw_bytes = file_path.read_bytes()
        self._send(
            "PUT",
            upload_url,
            f"PUT upload {urn_field}",
            content=raw_bytes,
            headers={"Content-Type": mime_type},
        )
        if self.poll_media_status:
            self._wait_for_media_available(status_resource_path, asset_urn)
        return asset_urn

    def upload_document_pdf(self, owner_urn: str, pdf_path: Path) -> str:
        """Upload a carousel PDF via /rest/documents?action=initializeUpload."""
        return self._upload_media(
            init_path="/rest/documents?action=initializeUpload",
            status_resource_path="/rest/documents",
            owner_urn=owner_urn,
            file_path=pdf_path,
            urn_field="document",
            default_mime="application/pdf",
        )

    def upload_image(self, owner_urn: str, image_path: Path) -> str:
        """Upload a single visual PNG/JPEG via /rest/images?action=initializeUpload."""
        return self._upload_media(
            init_path="/rest/images?action=initializeUpload",
            status_resource_path="/rest/images",
            owner_urn=owner_urn,
            file_path=image_path,
            urn_field="image",
            default_mime="image/png",
        )

    def create_post(
        self,
        author_urn: str,
        draft: LinkedInPostDraft,
        asset_urn: str | None = None,
    ) -> str:
        """Publish a post via POST /rest/posts and return its URN."""
        commentary = draft.post_body.strip()
        missing_tags = [tag for tag in draft.hashtags if tag.lower() not in commentary.lower()]
        if missing_tags:
            commentary = f"{commentary}\n\n{' '.join(missing_tags)}"

        payload: dict = {
            "author": author_urn,
            "commentary": commentary,
            "visibility": "PUBLIC",
            "distribution": {
                "feedDistribution": "MAIN_FEED",
                "targetEntities": [],
                "thirdPartyDistributionChannels": [],
            },
            "lifecycleState": "PUBLISHED",
            "isReshareDisabledByAuthor": False,
        }
        if asset_urn:
            media_block: dict[str, str] = {"id": asset_urn}
            if asset_urn.startswith("urn:li:document:"):
                media_block["title"] = draft.topic[:120]
            payload["content"] = {"media": media_block}

        resp = self._send(
            "POST",
            f"{LINKEDIN_API_BASE}/rest/posts",
            "POST /rest/posts",
            headers=self._headers(json_body=True),
            json=payload,
        )
        post_urn = resp.headers.get("x-restli-id") or resp.headers.get("X-RestLi-Id")
        if not post_urn and resp.content:
            post_urn = resp.json().get("id")
        if not post_urn:
            raise LinkedInAPIError("POST /rest/posts succeeded without returning post URN")
        return str(post_urn)

    def create_first_comment(self, author_urn: str, post_urn: str, comment_text: str) -> str:
        """Attach source URLs in the first comment so the main post stays link-free."""
        encoded_urn = quote(post_urn, safe="")
        resp = self._send(
            "POST",
            f"{LINKEDIN_API_BASE}/rest/socialActions/{encoded_urn}/comments",
            "POST /rest/socialActions/{urn}/comments",
            headers=self._headers(json_body=True),
            json={
                "actor": author_urn,
                "object": post_urn,
                "message": {"text": comment_text},
            },
        )
        comment_urn = resp.headers.get("x-restli-id") or resp.headers.get("X-RestLi-Id")
        if not comment_urn and resp.content:
            comment_urn = resp.json().get("id")
        return str(comment_urn or "")

    def publish_bundle(self, draft: LinkedInPostDraft, dry_run: bool = False) -> PublishResult:
        """Upload attached media (if any), publish post, and post first source comment."""
        if dry_run:
            return PublishResult(
                published=False,
                dry_run=True,
                date_ist=draft.date_ist,
                message="Dry run only; no LinkedIn API requests executed.",
            )

        owner_urn = self.author_urn or self.get_member_urn()
        asset_urn: str | None = None
        if draft.pdf_path is not None:
            asset_urn = self.upload_document_pdf(owner_urn, draft.pdf_path)
        elif draft.image_path is not None:
            asset_urn = self.upload_image(owner_urn, draft.image_path)

        post_urn = self.create_post(owner_urn, draft, asset_urn=asset_urn)
        comment_urn: str | None = None
        if draft.first_comment.strip():
            try:
                comment_urn = self.create_first_comment(owner_urn, post_urn, draft.first_comment.strip()) or None
            except LinkedInAPIError as exc:
                raise LinkedInPartialPublishError(
                    post_urn=post_urn,
                    asset_urn=asset_urn,
                    message=f"Main post {post_urn} is LIVE, but first_comment failed: {exc}",
                ) from exc

        return PublishResult(
            published=True,
            dry_run=False,
            post_urn=post_urn,
            comment_urn=comment_urn,
            asset_urn=asset_urn,
            date_ist=draft.date_ist,
            message="Published post and source comment cleanly via LinkedIn REST API.",
        )
