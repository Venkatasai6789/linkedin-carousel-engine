from pathlib import Path
from PIL import Image
import httpx
import pytest
import respx

from carousel_engine.linkedin.client import (
    LinkedInAPIError,
    LinkedInAuthError,
    LinkedInClient,
    LinkedInPartialPublishError,
)
from carousel_engine.linkedin.oauth import (
    build_linkedin_auth_url,
    exchange_linkedin_code,
)
from carousel_engine.models import (
    DaySlotKind,
    LinkedInPostDraft,
    PillarId,
    PublishResult,
    TrendDomain,
)


def _make_pdf(path: Path, pages: int = 2) -> Path:
    imgs = [Image.new("RGB", (1080, 1350), color=(30, 40, 50)) for _ in range(pages)]
    imgs[0].save(path, format="PDF", save_all=True, append_images=imgs[1:])
    return path


def _make_png(path: Path) -> Path:
    Image.new("RGB", (1080, 1350), color=(15, 25, 45)).save(path, format="PNG")
    return path


def _draft(pdf_path: Path | None = None, image_path: Path | None = None) -> LinkedInPostDraft:
    return LinkedInPostDraft(
        date_ist="2026-12-07",
        slot_kind=DaySlotKind.KNOWLEDGE_CAROUSEL if pdf_path else DaySlotKind.RICH_TREND,
        topic="Connection Pooling Fundamentals",
        pillar=PillarId.BACKEND,
        domain=TrendDomain.FULL_STACK,
        hook_line="Most connection storms start in your web tier.",
        post_body=(
            "Most connection storms start in your web tier.\n\n"
            "Use transaction pooling to keep worker concurrency predictable under burst load.\n\n"
            "#PostgreSQL #Backend"
        ),
        first_comment="Primary docs: https://www.postgresql.org/docs/current/",
        source_urls=["https://www.postgresql.org/docs/current/"],
        hashtags=["#PostgreSQL", "#Backend"],
        pdf_path=pdf_path,
        image_path=image_path,
    )


def test_oauth_url_and_code_exchange():
    url = build_linkedin_auth_url(
        client_id="client_xyz",
        redirect_uri="http://127.0.0.1:8765/callback",
        state="csrf-state-123",
    )
    assert url.startswith("https://www.linkedin.com/oauth/v2/authorization?")
    assert "client_id=client_xyz" in url
    assert "state=csrf-state-123" in url
    assert "w_member_social" in url
    assert "openid" in url

    with respx.mock(assert_all_called=True) as mock_http:
        mock_http.post("https://www.linkedin.com/oauth/v2/accessToken").mock(
            return_value=httpx.Response(
                200,
                json={"access_token": "tok_abc", "expires_in": 5184000, "scope": "openid profile w_member_social"},
            )
        )
        token_data = exchange_linkedin_code(
            client_id="client_xyz",
            client_secret="sec_456",
            code="auth_code_1",
            redirect_uri="http://127.0.0.1:8765/callback",
            http_client=httpx.Client(),
        )
    assert token_data["access_token"] == "tok_abc"
    assert token_data["expires_in"] == 5184000


def test_linkedin_client_publish_carousel_pdf_and_first_comment(tmp_path: Path):
    pdf_file = _make_pdf(tmp_path / "carousel.pdf", pages=2)
    draft = _draft(pdf_path=pdf_file)

    with respx.mock(assert_all_called=True) as mock_http:
        mock_http.get("https://api.linkedin.com/v2/userinfo").mock(
            return_value=httpx.Response(200, json={"sub": "member42", "name": "Full-Stack Builder"})
        )
        init_doc = mock_http.post("https://api.linkedin.com/rest/documents?action=initializeUpload").mock(
            return_value=httpx.Response(
                200,
                json={
                    "value": {
                        "uploadUrl": "https://upload.linkedin.example/doc-put",
                        "document": "urn:li:document:doc99",
                    }
                },
            )
        )
        put_doc = mock_http.put("https://upload.linkedin.example/doc-put").mock(return_value=httpx.Response(201))
        create_post = mock_http.post("https://api.linkedin.com/rest/posts").mock(
            return_value=httpx.Response(201, headers={"x-restli-id": "urn:li:share:post777"})
        )
        create_comment = mock_http.post(
            "https://api.linkedin.com/rest/socialActions/urn%3Ali%3Ashare%3Apost777/comments"
        ).mock(return_value=httpx.Response(201, json={"id": "comment888"}))

        client = LinkedInClient(access_token="secret-token", http_client=httpx.Client())
        result = client.publish_bundle(draft, dry_run=False)

    assert isinstance(result, PublishResult)
    assert result.published is True
    assert result.asset_urn == "urn:li:document:doc99"
    assert result.post_urn == "urn:li:share:post777"
    assert result.comment_urn == "comment888"
    assert init_doc.calls[0].request.headers["X-Restli-Protocol-Version"] == "2.0.0"
    assert init_doc.calls[0].request.headers["Linkedin-Version"] == "202611"
    assert put_doc.called
    assert create_post.called
    assert create_comment.called


def test_linkedin_client_publish_single_image_post(tmp_path: Path):
    png_file = _make_png(tmp_path / "visual.png")
    draft = _draft(image_path=png_file)

    with respx.mock(assert_all_called=True) as mock_http:
        mock_http.get("https://api.linkedin.com/v2/userinfo").mock(
            return_value=httpx.Response(200, json={"sub": "member42"})
        )
        mock_http.post("https://api.linkedin.com/rest/images?action=initializeUpload").mock(
            return_value=httpx.Response(
                200,
                json={
                    "value": {
                        "uploadUrl": "https://upload.linkedin.example/img-put",
                        "image": "urn:li:image:img55",
                    }
                },
            )
        )
        mock_http.put("https://upload.linkedin.example/img-put").mock(return_value=httpx.Response(201))
        mock_http.post("https://api.linkedin.com/rest/posts").mock(
            return_value=httpx.Response(201, headers={"x-restli-id": "urn:li:ugcPost:post888"})
        )
        mock_http.post(
            "https://api.linkedin.com/rest/socialActions/urn%3Ali%3AugcPost%3Apost888/comments"
        ).mock(return_value=httpx.Response(201, headers={"x-restli-id": "comment999"}))

        client = LinkedInClient(access_token="secret-token", http_client=httpx.Client())
        result = client.publish_bundle(draft, dry_run=False)

    assert result.published is True
    assert result.asset_urn == "urn:li:image:img55"
    assert result.post_urn == "urn:li:ugcPost:post888"
    assert result.comment_urn == "comment999"


def test_linkedin_client_raises_auth_error_on_401_and_403():
    with respx.mock(assert_all_called=True) as mock_http:
        mock_http.get("https://api.linkedin.com/v2/userinfo").mock(
            return_value=httpx.Response(401, json={"message": "Expired access token"})
        )
        client = LinkedInClient(access_token="expired", http_client=httpx.Client())
        with pytest.raises(LinkedInAuthError):
            client.get_member_urn()

    with respx.mock(assert_all_called=True) as mock_http:
        mock_http.get("https://api.linkedin.com/v2/userinfo").mock(
            return_value=httpx.Response(200, json={"sub": "member42"})
        )
        mock_http.post("https://api.linkedin.com/rest/posts").mock(
            return_value=httpx.Response(403, json={"message": "Insufficient w_member_social scope"})
        )
        client = LinkedInClient(access_token="missing-scope", http_client=httpx.Client())
        with pytest.raises(LinkedInAuthError):
            client.publish_bundle(_draft(), dry_run=False)

    with respx.mock(assert_all_called=True) as mock_http:
        mock_http.get("https://api.linkedin.com/v2/userinfo").mock(
            return_value=httpx.Response(503, text="Upstream unavailable")
        )
        client = LinkedInClient(access_token="valid-token", http_client=httpx.Client())
        with pytest.raises(LinkedInAPIError):
            client.get_member_urn()


def test_linkedin_client_polls_document_status_and_reports_partial_publish_on_comment_failure(tmp_path: Path):
    pdf_file = _make_pdf(tmp_path / "carousel.pdf", pages=2)
    draft = _draft(pdf_path=pdf_file)

    with respx.mock(assert_all_called=True) as mock_http:
        mock_http.get("https://api.linkedin.com/v2/userinfo").mock(
            return_value=httpx.Response(200, json={"sub": "member42"})
        )
        mock_http.post("https://api.linkedin.com/rest/documents?action=initializeUpload").mock(
            return_value=httpx.Response(
                200,
                json={"value": {"uploadUrl": "https://upload.linkedin.example/put", "document": "urn:li:document:d1"}},
            )
        )
        mock_http.put("https://upload.linkedin.example/put").mock(return_value=httpx.Response(201))
        mock_http.get("https://api.linkedin.com/rest/documents/urn%3Ali%3Adocument%3Ad1").mock(
            side_effect=[
                httpx.Response(200, json={"status": "PROCESSING"}),
                httpx.Response(200, json={"status": "AVAILABLE"}),
            ]
        )
        mock_http.post("https://api.linkedin.com/rest/posts").mock(
            return_value=httpx.Response(201, headers={"x-restli-id": "urn:li:share:live1"})
        )
        mock_http.post("https://api.linkedin.com/rest/socialActions/urn%3Ali%3Ashare%3Alive1/comments").mock(
            return_value=httpx.Response(500, text="Comment service unavailable")
        )

        client = LinkedInClient(
            access_token="valid-token",
            http_client=httpx.Client(),
            poll_media_status=True,
            poll_interval_seconds=0.0,
        )
        with pytest.raises(LinkedInPartialPublishError) as exc_info:
            client.publish_bundle(draft, dry_run=False)
        assert exc_info.value.post_urn == "urn:li:share:live1"
