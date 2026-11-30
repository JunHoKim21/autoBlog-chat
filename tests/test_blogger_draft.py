"""blogger_draft 모듈 단위 테스트."""

from __future__ import annotations

import inspect
import json
import pickle
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

import blogger_draft
import config


class _FakeCredentials:
    """pickle 직렬화 가능한 테스트용 OAuth 자격 증명 모형."""

    def __init__(
        self,
        *,
        valid: bool,
        expired: bool = False,
        refresh_token: str | None = None,
    ) -> None:
        self.valid = valid
        self.expired = expired
        self.refresh_token = refresh_token
        self.refresh_calls = 0

    def refresh(self, request: object) -> None:
        self.refresh_calls += 1
        self.valid = True
        self.expired = False


def _make_settings(blogger_blog_id: str = "111222333") -> config.Settings:
    """테스트용 불변 Settings 인스턴스를 생성합니다."""
    return config.Settings(
        naver_id="tester",
        naver_app_password="secret",
        imap_host="imap.naver.com",
        imap_port=993,
        imap_mailbox="INBOX",
        newsletter_sender="",
        newsletter_subject_keyword="",
        cloudinary_cloud_name="",
        cloudinary_api_key="",
        cloudinary_api_secret="",
        cloudinary_folder="naver-blog-thumbnails",
        blogger_blog_id=blogger_blog_id,
        output_dir=PROJECT_DIR / "output",
        state_dir=PROJECT_DIR / "state",
    )


class BuildPostHtmlTests(unittest.TestCase):
    """build_post_html HTML 조립 및 XSS/스크립트 이스케이프 검증."""

    def test_inserts_thumbnail_at_top_and_escapes_attribute_xss(self) -> None:
        body = '<h2 style="color: #111827;">핵심 질문</h2><p>본문 내용입니다.</p>'
        malicious_url = 'https://cdn.example.com/thumb.png" onerror="alert(1)'
        malicious_alt = '대표 "썸네일" <img src=x onerror=alert(2)> & 안내'

        result = blogger_draft.build_post_html(
            body_html=body,
            thumbnail_url=malicious_url,
            thumbnail_alt=malicious_alt,
        )

        self.assertIn('<div class="etc-post-body" style="', result)
        self.assertIn("<figure ", result)
        self.assertIn("<img ", result)
        self.assertIn('width="1200"', result)
        self.assertIn('height="1200"', result)
        self.assertIn("max-width: 400px", blogger_draft._THUMBNAIL_IMG_STYLE)
        self.assertIn("margin: 0 auto", blogger_draft._THUMBNAIL_IMG_STYLE)
        self.assertIn("max-width: 400px", result)
        self.assertIn("margin: 0 auto", result)
        self.assertLess(result.index("<figure "), result.index(body))
        self.assertLess(result.index("<img "), result.index(body))

        # 속성 따옴표/태그 탈출이 반드시 HTML 엔티티로 이스케이프되어야 합니다.
        self.assertNotIn('" onerror="alert(1)', result)
        self.assertNotIn("<img src=x", result)
        self.assertIn("&quot; onerror=&quot;alert(1)", result)
        self.assertIn("&lt;img src=x onerror=alert(2)&gt; &amp; 안내", result)
        self.assertIn(body, result)

    def test_escapes_closing_script_inside_json_ld(self) -> None:
        json_ld = {
            "@context": "https://schema.org",
            "@type": "BlogPosting",
            "headline": "안전 테스트</script><script>alert('xss')</script>",
            "alternativeHeadline": "대소문자</SCRIPT> 우회 차단",
            "inLanguage": "ko-KR",
        }

        result = blogger_draft.build_post_html(
            body_html="<p>테스트 본문</p>",
            json_ld=json_ld,
        )

        # JSON-LD 블록 종료 태그 1개 외에 </script>가 노출되면 안 됩니다.
        self.assertEqual(len(re.findall(r"</script>", result, flags=re.IGNORECASE)), 1)
        self.assertIn(r"<\/script", result)
        self.assertIn(r"<\/SCRIPT", result)
        self.assertIn("안전 테스트", result)

        match = re.search(
            r'<script type="application/ld\+json">\s*(.*?)\s*</script>',
            result,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(match)
        parsed = json.loads(match.group(1))
        self.assertEqual(parsed, json_ld)

    def test_without_thumbnail_and_json_ld(self) -> None:
        body = "<p>순수 본문</p>"
        result = blogger_draft.build_post_html(body_html=body)

        self.assertIn('<div class="etc-post-body" style="', result)
        self.assertIn(body, result)
        self.assertNotIn("<figure", result)
        self.assertNotIn("<img ", result)
        self.assertNotIn("application/ld+json", result)

    def test_build_post_html_injects_image_into_json_ld_arg_without_mutation(self) -> None:
        original_json_ld = {
            "@context": "https://schema.org",
            "@graph": [
                {"@type": "BlogPosting", "headline": "김장 준비"},
                {"@type": "FAQPage", "mainEntity": []},
            ],
        }
        thumb_url = "https://cdn.example.com/kimchi.png"

        result = blogger_draft.build_post_html(
            body_html="<p>본문</p>",
            thumbnail_url=thumb_url,
            thumbnail_alt="김장 썸네일",
            json_ld=original_json_ld,
        )

        # 호출자 원본 dict는 변경되지 않아야 합니다.
        self.assertNotIn("image", original_json_ld["@graph"][0])

        match = re.search(
            r'<script type="application/ld\+json">\s*(.*?)\s*</script>',
            result,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(match)
        parsed = json.loads(match.group(1))
        self.assertEqual(parsed["@graph"][0]["image"], thumb_url)
        self.assertNotIn("image", parsed["@graph"][1])

    def test_build_post_html_preserves_existing_image_in_json_ld_arg(self) -> None:
        existing_img = "https://cdn.example.com/already-set.png"
        json_ld = {
            "@context": "https://schema.org",
            "@type": "BlogPosting",
            "headline": "기존 이미지 유지",
            "image": existing_img,
        }

        result = blogger_draft.build_post_html(
            body_html="<p>본문</p>",
            thumbnail_url="https://cdn.example.com/new-thumb.png",
            json_ld=json_ld,
        )

        match = re.search(
            r'<script type="application/ld\+json">\s*(.*?)\s*</script>',
            result,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(match)
        parsed = json.loads(match.group(1))
        self.assertEqual(parsed["image"], existing_img)

    def test_build_post_html_injects_image_into_inline_body_json_ld(self) -> None:
        thumb_url = "https://cdn.example.com/inline-thumb.png"
        body_with_json_ld = (
            "<div><p>본문</p></div>\n"
            '<script type="application/ld+json">\n'
            '{\n'
            '  "@context": "https://schema.org",\n'
            '  "@graph": [\n'
            '    {"@type": "BlogPosting", "headline": "인라인 스키마"},\n'
            '    {"@type": "FAQPage", "mainEntity": []}\n'
            '  ]\n'
            '}\n'
            "</script>"
        )

        result = blogger_draft.build_post_html(
            body_html=body_with_json_ld,
            thumbnail_url=thumb_url,
            thumbnail_alt="인라인 썸네일",
        )

        match = re.search(
            r'<script type="application/ld\+json">\s*(.*?)\s*</script>',
            result,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(match)
        parsed = json.loads(match.group(1))
        self.assertEqual(parsed["@graph"][0]["image"], thumb_url)
        self.assertNotIn("image", parsed["@graph"][1])


class InjectThumbnailIntoJsonLdTests(unittest.TestCase):
    """inject_thumbnail_into_json_ld 동작 및 예외 내성 검증."""

    def test_injects_into_single_article_and_empty_image_and_escapes_script(self) -> None:
        html_with_article = (
            "<p>본문</p>\n"
            "<script id='ld' type='application/ld+json'>\n"
            '{"@context": "https://schema.org", "@type": ["Article", "WebPage"], '
            '"headline": "제목<\\/script>", "image": ""}\n'
            "</script>"
        )
        thumb_url = "https://cdn.example.com/article.png?a=1&b=2</script>"

        updated = blogger_draft.inject_thumbnail_into_json_ld(html_with_article, thumb_url)

        self.assertEqual(len(re.findall(r"</script\s*>", updated, flags=re.IGNORECASE)), 1)
        self.assertIn(r"<\/script", updated)

        match = re.search(
            r"<script\b[^>]*>\s*(.*?)\s*</script>",
            updated,
            flags=re.DOTALL | re.IGNORECASE,
        )
        self.assertIsNotNone(match)
        parsed = json.loads(match.group(1))
        self.assertEqual(parsed["image"], thumb_url)
        self.assertEqual(parsed["headline"], "제목</script>")

    def test_keeps_existing_nonempty_image(self) -> None:
        original = (
            '<script type="application/ld+json">\n'
            '{"@context": "https://schema.org", "@type": "BlogPosting", '
            '"image": {"@type": "ImageObject", "url": "https://cdn.example.com/keep.png"}}\n'
            "</script>"
        )
        updated = blogger_draft.inject_thumbnail_into_json_ld(
            original,
            "https://cdn.example.com/other.png",
        )
        self.assertEqual(updated, original)

    def test_invalid_json_returns_original_html_without_raising(self) -> None:
        broken_html = (
            "<p>본문</p>\n"
            '<script type="application/ld+json">{invalid json: true,}</script>'
        )
        updated = blogger_draft.inject_thumbnail_into_json_ld(
            broken_html,
            "https://cdn.example.com/thumb.png",
        )
        self.assertEqual(updated, broken_html)

    def test_empty_thumbnail_url_returns_original_html(self) -> None:
        original = '<script type="application/ld+json">{"@type":"BlogPosting"}</script>'
        self.assertEqual(
            blogger_draft.inject_thumbnail_into_json_ld(original, "   "),
            original,
        )


class CreateDraftPostTests(unittest.TestCase):
    """create_draft_post 비공개 초안 고정 및 dry-run/API 호출 검증."""

    def test_dry_run_skips_api_and_normalizes_labels(self) -> None:
        html_doc = blogger_draft.build_post_html(
            body_html="<p>가이드 본문</p>",
            thumbnail_url="https://cdn.example.com/cover.png",
            thumbnail_alt="커버",
        )

        with patch("blogger_draft.get_blogger_service") as mock_get_service:
            result = blogger_draft.create_draft_post(
                title="김장 준비 체크리스트",
                html_content=html_doc,
                labels=[" 김장 ", "절임배추", "", "  ", "김장", "가을"],
                dry_run=True,
            )

        mock_get_service.assert_not_called()
        self.assertEqual(
            result,
            {
                "status": "dry_run",
                "blog_id": config.DEFAULT_BLOG_ID,
                "title": "김장 준비 체크리스트",
                "labels": ["김장", "절임배추", "가을"],
                "is_draft": True,
                "content_length": len(html_doc),
                "has_thumbnail": True,
            },
        )

    def test_dry_run_detects_missing_thumbnail(self) -> None:
        html_doc = blogger_draft.build_post_html(body_html="<p>이미지 없는 본문</p>")
        result = blogger_draft.create_draft_post(
            title="텍스트 전용 글",
            html_content=html_doc,
            dry_run=True,
        )
        self.assertFalse(result["has_thumbnail"])
        self.assertEqual(result["labels"], [])

    def test_insert_always_uses_is_draft_true_and_returns_edit_url(self) -> None:
        mock_service = MagicMock()
        mock_insert = mock_service.posts.return_value.insert
        mock_insert.return_value.execute.return_value = {
            "id": "9876543210",
            "title": "정확한 정보전달 테스트",
            "url": "https://etc.jk-str.com/2026/11/test-post.html",
            "labels": ["생활정보", "체크리스트"],
        }

        html_doc = blogger_draft.build_post_html(
            body_html="<p>본문</p>",
            thumbnail_url="https://cdn.example.com/thumb.png",
            thumbnail_alt="썸네일",
        )

        result = blogger_draft.create_draft_post(
            title="정확한 정보전달 테스트",
            html_content=html_doc,
            labels=[" 생활정보 ", "체크리스트", "생활정보"],
            service=mock_service,
        )

        mock_insert.assert_called_once_with(
            blogId="7203817485309739956",
            body={
                "title": "정확한 정보전달 테스트",
                "content": html_doc,
                "labels": ["생활정보", "체크리스트"],
            },
            isDraft=True,
        )
        mock_insert.return_value.execute.assert_called_once_with()

        self.assertEqual(
            result,
            {
                "status": "success",
                "blog_id": "7203817485309739956",
                "post_id": "9876543210",
                "title": "정확한 정보전달 테스트",
                "url": "https://etc.jk-str.com/2026/11/test-post.html",
                "edit_url": "https://www.blogger.com/blog/post/edit/7203817485309739956/9876543210",
                "is_draft": True,
                "labels": ["생활정보", "체크리스트"],
            },
        )

    def test_no_publish_toggle_parameter_and_blog_id_precedence(self) -> None:
        params = set(inspect.signature(blogger_draft.create_draft_post).parameters)
        self.assertTrue(params.isdisjoint({"is_draft", "isDraft", "publish", "draft"}))

        settings = _make_settings(blogger_blog_id="555666777")
        res_from_settings = blogger_draft.create_draft_post(
            title="설정 블로그 ID",
            html_content="<p>본문</p>",
            settings=settings,
            dry_run=True,
        )
        self.assertEqual(res_from_settings["blog_id"], "555666777")

        res_from_arg = blogger_draft.create_draft_post(
            title="명시 블로그 ID",
            html_content="<p>본문</p>",
            blog_id=" 999888777 ",
            settings=settings,
            dry_run=True,
        )
        self.assertEqual(res_from_arg["blog_id"], "999888777")

    def test_empty_title_or_content_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            blogger_draft.create_draft_post(title="   ", html_content="<p>ok</p>", dry_run=True)
        with self.assertRaises(ValueError):
            blogger_draft.create_draft_post(title="제목", html_content="   ", dry_run=True)


class UpdateDraftPostTests(unittest.TestCase):
    """update_draft_post 초안 상태 검증 및 patch/dry-run 동작 검증."""

    def test_dry_run_skips_api_and_returns_update_summary(self) -> None:
        html_doc = blogger_draft.build_post_html(
            body_html="<p>수정 본문</p>",
            thumbnail_url="https://cdn.example.com/updated.png",
            thumbnail_alt="수정 썸네일",
        )

        with patch("blogger_draft.get_blogger_service") as mock_get_service:
            result = blogger_draft.update_draft_post(
                post_id=" 123456789 ",
                title=" 수정된 제목 ",
                html_content=html_doc,
                labels=[" 김장 ", "보관법", "", "김장"],
                dry_run=True,
            )

        mock_get_service.assert_not_called()
        self.assertEqual(
            result,
            {
                "status": "dry_run",
                "action": "update",
                "blog_id": config.DEFAULT_BLOG_ID,
                "post_id": "123456789",
                "title": "수정된 제목",
                "labels": ["김장", "보관법"],
                "is_draft": True,
                "content_length": len(html_doc),
                "has_thumbnail": True,
            },
        )

    def test_updates_draft_post_after_verifying_draft_status(self) -> None:
        mock_service = MagicMock()
        mock_posts = mock_service.posts.return_value
        mock_posts.get.return_value.execute.return_value = {
            "id": "555000111",
            "status": "DRAFT",
        }
        mock_posts.patch.return_value.execute.return_value = {
            "id": "555000111",
            "status": "DRAFT",
            "title": "수정 완료 제목",
            "url": "https://etc.jk-str.com/2026/11/updated.html",
            "labels": ["김장", "절임배추"],
        }

        html_doc = blogger_draft.build_post_html(body_html="<p>업데이트 내용</p>")
        result = blogger_draft.update_draft_post(
            post_id="555000111",
            title="수정 완료 제목",
            html_content=html_doc,
            labels=["김장", "절임배추", "김장"],
            service=mock_service,
        )

        mock_posts.get.assert_called_once_with(
            blogId="7203817485309739956",
            postId="555000111",
            view="ADMIN",
        )
        mock_posts.get.return_value.execute.assert_called_once_with()
        mock_posts.patch.assert_called_once_with(
            blogId="7203817485309739956",
            postId="555000111",
            body={
                "title": "수정 완료 제목",
                "content": html_doc,
                "labels": ["김장", "절임배추"],
            },
        )
        mock_posts.patch.return_value.execute.assert_called_once_with()

        self.assertEqual(
            result,
            {
                "status": "success",
                "action": "update",
                "blog_id": "7203817485309739956",
                "post_id": "555000111",
                "title": "수정 완료 제목",
                "url": "https://etc.jk-str.com/2026/11/updated.html",
                "edit_url": "https://www.blogger.com/blog/post/edit/7203817485309739956/555000111",
                "is_draft": True,
                "labels": ["김장", "절임배추"],
            },
        )

    def test_blocks_live_or_non_draft_post_without_calling_patch(self) -> None:
        for non_draft_status in ("LIVE", "SCHEDULED", ""):
            with self.subTest(post_status=non_draft_status):
                mock_service = MagicMock()
                mock_posts = mock_service.posts.return_value
                mock_posts.get.return_value.execute.return_value = {
                    "id": "777888999",
                    "status": non_draft_status,
                }

                with self.assertRaises(RuntimeError):
                    blogger_draft.update_draft_post(
                        post_id="777888999",
                        title="공개글 수정 시도",
                        html_content="<p>차단되어야 함</p>",
                        service=mock_service,
                    )

                mock_posts.get.assert_called_once_with(
                    blogId=config.DEFAULT_BLOG_ID,
                    postId="777888999",
                    view="ADMIN",
                )
                mock_posts.patch.assert_not_called()

    def test_raises_if_patch_response_status_is_not_draft(self) -> None:
        mock_service = MagicMock()
        mock_posts = mock_service.posts.return_value
        mock_posts.get.return_value.execute.return_value = {
            "id": "555000111",
            "status": "DRAFT",
        }
        mock_posts.patch.return_value.execute.return_value = {
            "id": "555000111",
            "status": "LIVE",
            "title": "상태 이상 응답",
        }

        with self.assertRaises(RuntimeError):
            blogger_draft.update_draft_post(
                post_id="555000111",
                title="상태 이상 응답",
                html_content="<p>본문</p>",
                service=mock_service,
            )

    def test_validation_and_no_publish_toggle_parameter(self) -> None:
        params = set(inspect.signature(blogger_draft.update_draft_post).parameters)
        self.assertTrue(params.isdisjoint({"is_draft", "isDraft", "publish", "draft"}))

        with self.assertRaises(ValueError):
            blogger_draft.update_draft_post(
                post_id="   ",
                title="제목",
                html_content="<p>본문</p>",
                dry_run=True,
            )
        with self.assertRaises(ValueError):
            blogger_draft.update_draft_post(
                post_id="12345",
                title="   ",
                html_content="<p>본문</p>",
                dry_run=True,
            )
        with self.assertRaises(ValueError):
            blogger_draft.update_draft_post(
                post_id="12345",
                title="제목",
                html_content="   ",
                dry_run=True,
            )


class GetBloggerServiceTests(unittest.TestCase):
    """get_blogger_service OAuth 토큰 로드, 갱신 및 예외 검증."""

    def test_missing_token_file_raises_file_not_found(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            missing_path = Path(tmp_dir) / "missing_token.pickle"
            with self.assertRaises(FileNotFoundError):
                blogger_draft.get_blogger_service(token_file=missing_path)

    def test_valid_token_builds_service_without_refresh(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            token_path = Path(tmp_dir) / "token.pickle"
            creds = _FakeCredentials(valid=True)
            with token_path.open("wb") as fp:
                pickle.dump(creds, fp)

            with patch("blogger_draft.build", return_value="mock-service") as mock_build:
                service = blogger_draft.get_blogger_service(token_file=token_path)

            self.assertEqual(service, "mock-service")
            mock_build.assert_called_once()
            args, kwargs = mock_build.call_args
            self.assertEqual(args, ("blogger", "v3"))
            self.assertTrue(kwargs["credentials"].valid)
            self.assertEqual(kwargs["credentials"].refresh_calls, 0)

    def test_expired_token_refreshes_and_saves_pickle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            token_path = Path(tmp_dir) / "token.pickle"
            expired_creds = _FakeCredentials(
                valid=False,
                expired=True,
                refresh_token="refresh-token-123",
            )
            with token_path.open("wb") as fp:
                pickle.dump(expired_creds, fp)

            with (
                patch("blogger_draft.Request", return_value="fake-request") as mock_req,
                patch("blogger_draft.build", return_value="refreshed-service") as mock_build,
            ):
                service = blogger_draft.get_blogger_service(token_file=token_path)

            self.assertEqual(service, "refreshed-service")
            mock_req.assert_called_once_with()
            mock_build.assert_called_once()

            with token_path.open("rb") as fp:
                saved_creds = pickle.load(fp)
            self.assertTrue(saved_creds.valid)
            self.assertFalse(saved_creds.expired)
            self.assertEqual(saved_creds.refresh_calls, 1)

    def test_invalid_unrefreshable_token_raises_runtime_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            token_path = Path(tmp_dir) / "token.pickle"
            bad_creds = _FakeCredentials(valid=False, expired=True, refresh_token=None)
            with token_path.open("wb") as fp:
                pickle.dump(bad_creds, fp)

            with self.assertRaises(RuntimeError):
                blogger_draft.get_blogger_service(token_file=token_path)


if __name__ == "__main__":
    unittest.main()
