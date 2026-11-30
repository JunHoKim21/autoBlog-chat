"""cli 모듈 통합 단위 테스트."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

import cli  # noqa: E402
import config  # noqa: E402

SAMPLE_NEWSLETTER_TEXT = """
웹에서 보기: https://event.stibee.com/v2/click/sample-20261113

📊 이번 주 핵심 포인트
11월 김장철 준비와 연말 여행 검색량이 빠르게 증가하고 있습니다.

🥬 ① 김장 재료
✅ 운영 포인트
생배추와 절임배추 선택 기준, 포기 수별 양념 환산표를 함께 구성하세요.
✍ 제목 예시
- 김장 배추 20포기 준비 가이드, 절임배추와 생배추 비교
🧩 본문 구성
① 생배추 vs 절임배추 선택 기준
② 20포기 양념 계량 환산표
👉 CTA 문구
- 올해 김장 준비 기준을 댓글로 공유해 주세요.
🔍 추천 롱테일 키워드
김장 배추 20포기 양념 비율, 절임배추 보관 방법
📌 발행 포인트
평일 오전 발행 권장

🎁 ② 수능 선물
✅ 운영 포인트
예산대(1만원~5만원대)별 비교표와 전달 시점을 함께 정리하세요.
✍ 제목 예시
- 수능 선물 추천 예산별 비교
🔍 추천 롱테일 키워드
수능 응원 선물 추천, 고3 수능 기프티콘 추천

🚀 실행 전략 정리
① 시즌 키워드는 1주 전 선제 발행하세요.

📅 다음 키워드 미리보기
✈️ ① 트립닷컴 할인코드 : 연말 항공·숙소 프로모션 유의사항
"""

SAMPLE_HTML_BODY = """
<div style="max-width: 100%; line-height: 1.75; font-size: 16px; color: #1f2937;">
  <h2 style="font-size: 21px; font-weight: 700;">생배추와 절임배추 중 무엇이 유리할까요?</h2>
  <p>소규모 김장은 절임배추가 시간 절약에 유리하고, 20포기 이상은 생배추가 비용 면에서 유리할 수 있습니다.</p>
</div>
"""


def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    """`cli.main`을 실행하고 `(exit_code, stdout, stderr)`를 반환합니다."""
    stdout_buf = io.StringIO()
    stderr_buf = io.StringIO()
    with (
        contextlib.redirect_stdout(stdout_buf),
        contextlib.redirect_stderr(stderr_buf),
    ):
        exit_code = cli.main(argv)
    return exit_code, stdout_buf.getvalue(), stderr_buf.getvalue()


class TestParseSampleCLI(unittest.TestCase):
    """`parse-sample` 서브커맨드 통합 테스트."""

    def test_parse_sample_text_outputs_structured_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)
            sample_path = tmp_root / "sample_newsletter.txt"
            sample_path.write_text(SAMPLE_NEWSLETTER_TEXT, encoding="utf-8")
            missing_env = tmp_root / "nonexistent.env"

            with patch.dict(os.environ, {}, clear=True):
                code, stdout, stderr = _run_cli(
                    ["--env-file", str(missing_env), "parse-sample", "--file", str(sample_path)]
                )

            self.assertEqual(code, 0, stderr)
            self.assertEqual(stderr, "")
            data = json.loads(stdout)
            self.assertEqual(
                data["webview_url"],
                "https://event.stibee.com/v2/click/sample-20261113",
            )
            self.assertIn("김장철 준비", data["weekly_summary"])
            self.assertEqual(len(data["main_keywords"]), 2)
            self.assertEqual(data["main_keywords"][0]["keyword"], "김장 재료")
            self.assertEqual(data["main_keywords"][0]["category_hint"], "guide")
            self.assertEqual(data["main_keywords"][1]["keyword"], "수능 선물")
            self.assertEqual(data["main_keywords"][1]["category_hint"], "compare")
            self.assertEqual(data["next_preview"][0]["keyword"], "트립닷컴 할인코드")
            self.assertNotIn("json_path", data)

    def test_parse_sample_html_with_save_writes_brief_files(self) -> None:
        html_sample = """
        <html><body>
          <a href="https://stib.ee/web-view-01">웹에서 보기</a>
          <p>📊 이번 주 핵심 포인트</p>
          <p>가을 일본 여행 수요가 증가합니다.</p>
          <p>✈️ ① 오사카 주유패스</p>
          <p>✅ 운영 포인트: 1일권과 2일권 본전 기준을 정리하세요.</p>
        </body></html>
        """
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)
            sample_html = tmp_root / "sample.html"
            sample_html.write_text(html_sample, encoding="utf-8")
            mock_output_dir = tmp_root / "output"
            mock_state_dir = tmp_root / "state"
            missing_env = tmp_root / "nonexistent.env"

            with (
                patch.dict(os.environ, {}, clear=True),
                patch.object(config, "DEFAULT_OUTPUT_DIR", mock_output_dir),
                patch.object(config, "DEFAULT_STATE_DIR", mock_state_dir),
            ):
                code, stdout, stderr = _run_cli(
                    [
                        "parse-sample",
                        "--env-file",
                        str(missing_env),
                        "--file",
                        str(sample_html),
                        "--save",
                    ]
                )

            self.assertEqual(code, 0, stderr)
            data = json.loads(stdout)
            self.assertEqual(data["webview_url"], "https://stib.ee/web-view-01")
            self.assertEqual(data["main_keywords"][0]["keyword"], "오사카 주유패스")
            self.assertEqual(data["main_keywords"][0]["category_hint"], "travel")

            json_path = Path(data["json_path"])
            md_path = Path(data["markdown_path"])
            self.assertTrue(json_path.is_file())
            self.assertTrue(md_path.is_file())
            self.assertEqual(json_path.parent, mock_output_dir / "briefs")
            saved_json = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(saved_json["main_keywords"][0]["keyword"], "오사카 주유패스")
            self.assertIn("오사카 주유패스", md_path.read_text(encoding="utf-8"))

    def test_parse_sample_missing_file_returns_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            missing_file = Path(tmp_dir) / "missing.txt"
            code, stdout, stderr = _run_cli(["parse-sample", "--file", str(missing_file)])

        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        err = json.loads(stderr)
        self.assertEqual(err["status"], "error")
        self.assertEqual(err["error"], "FileNotFoundError")


class TestThumbnailCLI(unittest.TestCase):
    """`thumbnail` 서브커맨드 통합 테스트."""

    def test_thumbnail_generates_png_without_upload(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)
            out_png = tmp_root / "custom_thumb.png"
            missing_env = tmp_root / "nonexistent.env"

            with (
                patch.dict(os.environ, {}, clear=True),
                patch("thumbnail_maker.upload_to_cloudinary") as mock_upload,
            ):
                code, stdout, stderr = _run_cli(
                    [
                        "--env-file",
                        str(missing_env),
                        "thumbnail",
                        "--title",
                        "김장 재료 준비 가이드",
                        "--category",
                        "guide",
                        "--subtitle",
                        "생배추 vs 절임배추 기준 정리",
                        "--out",
                        str(out_png),
                    ]
                )

            mock_upload.assert_not_called()
            self.assertEqual(code, 0, stderr)
            data = json.loads(stdout)
            self.assertEqual(data["local_path"], str(out_png))
            self.assertEqual(data["category"], "guide")
            self.assertNotIn("cloudinary", data)
            self.assertTrue(out_png.is_file())
            with Image.open(out_png) as img:
                self.assertEqual(img.format, "PNG")
                self.assertEqual(img.size, (1200, 1200))

    def test_thumbnail_with_upload_uses_env_file_and_returns_cloudinary_info(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)
            out_png = tmp_root / "uploaded_thumb.png"
            env_file = tmp_root / ".env"
            env_file.write_text(
                "\n".join(
                    [
                        "CLOUDINARY_CLOUD_NAME=test-cloud",
                        "CLOUDINARY_API_KEY=test-key",
                        "CLOUDINARY_API_SECRET=test-secret",
                        "CLOUDINARY_FOLDER=test-folder",
                    ]
                ),
                encoding="utf-8",
            )

            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_resp.json.return_value = {
                "secure_url": "https://res.cloudinary.com/test-cloud/image/upload/v1/test-folder/thumb.png",
                "public_id": "test-folder/thumb",
                "width": 1200,
                "height": 1200,
                "format": "png",
            }
            mock_resp.raise_for_status.return_value = None

            with (
                patch.dict(os.environ, {}, clear=True),
                patch("thumbnail_maker.requests.post", return_value=mock_resp) as mock_post,
            ):
                code, stdout, stderr = _run_cli(
                    [
                        "--env-file",
                        str(env_file),
                        "thumbnail",
                        "--title",
                        "트립닷컴 할인코드",
                        "--category",
                        "compare",
                        "--out",
                        str(out_png),
                        "--upload",
                    ]
                )

            self.assertEqual(code, 0, stderr)
            mock_post.assert_called_once()
            data = json.loads(stdout)
            self.assertEqual(data["local_path"], str(out_png))
            self.assertEqual(
                data["cloudinary"]["secure_url"],
                "https://res.cloudinary.com/test-cloud/image/upload/v1/test-folder/thumb.png",
            )


class TestFetchCLI(unittest.TestCase):
    """`fetch` 서브커맨드 통합 테스트."""

    def test_fetch_forwards_options_and_prints_summary_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)
            env_file = tmp_root / ".env"
            env_file.write_text(
                "NAVER_ID=tester\nNAVER_APP_PASSWORD=app-secret\n",
                encoding="utf-8",
            )
            fake_results = [
                {
                    "uid": "101",
                    "sender": "Stibee <news@stibee.com>",
                    "subject": "[주간 키워드] 11월 2주차",
                    "received_at": "2026-11-10T08:00:00+09:00",
                    "message_id": "<msg-101@stibee.com>",
                    "json_path": tmp_root / "brief.json",
                    "markdown_path": tmp_root / "brief.md",
                    "parsed": {
                        "main_keywords": [
                            {
                                "index": 1,
                                "emoji": "🥬",
                                "keyword": "김장 재료",
                                "category_hint": "guide",
                                "sections": {
                                    "title_examples": ["김장 준비 가이드"],
                                    "longtail_keywords": ["절임배추 보관 방법"],
                                },
                            }
                        ]
                    },
                }
            ]

            with (
                patch.dict(os.environ, {}, clear=True),
                patch(
                    "mail_fetcher.fetch_newsletters",
                    return_value=fake_results,
                ) as mock_fetch,
            ):
                code, stdout, stderr = _run_cli(
                    [
                        "fetch",
                        "--env-file",
                        str(env_file),
                        "--limit",
                        "3",
                        "--sender",
                        "stibee",
                        "--subject",
                        "주간 키워드",
                        "--include-seen",
                        "--scan-window",
                        "20",
                    ]
                )

            self.assertEqual(code, 0, stderr)
            mock_fetch.assert_called_once()
            call_kwargs = mock_fetch.call_args.kwargs
            self.assertEqual(call_kwargs["limit"], 3)
            self.assertEqual(call_kwargs["sender_filter"], "stibee")
            self.assertEqual(call_kwargs["subject_filter"], "주간 키워드")
            self.assertTrue(call_kwargs["include_seen"])
            self.assertEqual(call_kwargs["scan_window"], 20)
            self.assertEqual(call_kwargs["settings"].naver_id, "tester")

            data = json.loads(stdout)
            self.assertEqual(data["status"], "success")
            self.assertEqual(data["count"], 1)
            item = data["items"][0]
            self.assertEqual(item["subject"], "[주간 키워드] 11월 2주차")
            self.assertEqual(item["json_path"], str(tmp_root / "brief.json"))
            self.assertEqual(item["markdown_path"], str(tmp_root / "brief.md"))
            self.assertEqual(item["main_keywords"][0]["keyword"], "김장 재료")


class TestPublishDraftCLI(unittest.TestCase):
    """`publish-draft` 서브커맨드 통합 테스트."""

    def test_publish_draft_dry_run_creates_local_thumbnail_with_no_network_calls(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)
            html_file = tmp_root / "draft.html"
            html_file.write_text(SAMPLE_HTML_BODY, encoding="utf-8")
            mock_output_dir = tmp_root / "output"
            mock_state_dir = tmp_root / "state"
            missing_env = tmp_root / "nonexistent.env"

            with (
                patch.dict(os.environ, {}, clear=True),
                patch.object(config, "DEFAULT_OUTPUT_DIR", mock_output_dir),
                patch.object(config, "DEFAULT_STATE_DIR", mock_state_dir),
                patch("thumbnail_maker.upload_to_cloudinary") as mock_upload,
                patch("blogger_draft.get_blogger_service") as mock_blogger,
            ):
                code, stdout, stderr = _run_cli(
                    [
                        "--env-file",
                        str(missing_env),
                        "publish-draft",
                        "--title",
                        "김장 배추 20포기 준비 체크리스트",
                        "--html-file",
                        str(html_file),
                        "--labels",
                        " 김장준비 , 절임배추, , 김장준비 ",
                        "--category",
                        "guide",
                        "--thumbnail-title",
                        "김장 준비 체크리스트",
                        "--thumbnail-subtitle",
                        "생배추 vs 절임배추 기준 정리",
                        "--dry-run",
                    ]
                )

            self.assertEqual(code, 0, stderr)
            mock_upload.assert_not_called()
            mock_blogger.assert_not_called()

            data = json.loads(stdout)
            self.assertEqual(data["thumbnail_url"], "")
            thumb_path = Path(data["thumbnail_local_path"])
            self.assertTrue(thumb_path.is_file())
            self.assertEqual(thumb_path.parent, mock_output_dir / "thumbnails")
            with Image.open(thumb_path) as img:
                self.assertEqual(img.format, "PNG")
                self.assertEqual(img.size, (1200, 1200))

            post_res = data["post_result"]
            self.assertEqual(post_res["status"], "dry_run")
            self.assertTrue(post_res["is_draft"])
            self.assertEqual(post_res["blog_id"], config.DEFAULT_BLOG_ID)
            self.assertEqual(post_res["labels"], ["김장준비", "절임배추"])
            self.assertFalse(post_res["has_thumbnail"])

    def test_publish_draft_no_upload_calls_blogger_with_is_draft_true(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)
            html_file = tmp_root / "post.html"
            html_file.write_text(SAMPLE_HTML_BODY, encoding="utf-8")
            json_ld_file = tmp_root / "schema.json"
            json_ld_file.write_text(
                json.dumps(
                    {
                        "@context": "https://schema.org",
                        "@type": "BlogPosting",
                        "headline": "김장 배추 20포기 준비 체크리스트",
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            mock_output_dir = tmp_root / "output"
            mock_state_dir = tmp_root / "state"
            missing_env = tmp_root / "nonexistent.env"

            mock_service = MagicMock()
            mock_insert = mock_service.posts.return_value.insert
            mock_insert.return_value.execute.return_value = {
                "id": "555666777",
                "title": "김장 배추 20포기 준비 체크리스트",
                "url": "https://etc.jk-str.com/2026/11/kimchi.html",
                "labels": ["김장준비"],
            }

            with (
                patch.dict(os.environ, {}, clear=True),
                patch.object(config, "DEFAULT_OUTPUT_DIR", mock_output_dir),
                patch.object(config, "DEFAULT_STATE_DIR", mock_state_dir),
                patch("thumbnail_maker.upload_to_cloudinary") as mock_upload,
                patch("blogger_draft.get_blogger_service", return_value=mock_service),
            ):
                code, stdout, stderr = _run_cli(
                    [
                        "--env-file",
                        str(missing_env),
                        "publish-draft",
                        "--title",
                        "김장 배추 20포기 준비 체크리스트",
                        "--html-file",
                        str(html_file),
                        "--labels",
                        "김장준비",
                        "--json-ld-file",
                        str(json_ld_file),
                        "--no-upload",
                    ]
                )

            self.assertEqual(code, 0, stderr)
            mock_upload.assert_not_called()
            mock_insert.assert_called_once()
            insert_kwargs = mock_insert.call_args.kwargs
            self.assertTrue(insert_kwargs["isDraft"])
            self.assertEqual(insert_kwargs["blogId"], config.DEFAULT_BLOG_ID)
            self.assertNotIn("<img ", insert_kwargs["body"]["content"])
            self.assertIn('<script type="application/ld+json">', insert_kwargs["body"]["content"])

            data = json.loads(stdout)
            self.assertEqual(data["thumbnail_url"], "")
            self.assertTrue(Path(data["thumbnail_local_path"]).is_file())
            self.assertEqual(data["post_result"]["status"], "success")
            self.assertEqual(
                data["post_result"]["edit_url"],
                f"https://www.blogger.com/blog/post/edit/{config.DEFAULT_BLOG_ID}/555666777",
            )

    def test_publish_draft_full_upload_and_blogger_mock_flow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)
            html_file = tmp_root / "article.html"
            html_file.write_text(SAMPLE_HTML_BODY, encoding="utf-8")
            env_file = tmp_root / ".env"
            env_file.write_text(
                "\n".join(
                    [
                        "CLOUDINARY_CLOUD_NAME=demo-cloud",
                        "CLOUDINARY_API_KEY=demo-key",
                        "CLOUDINARY_API_SECRET=demo-secret",
                        "BLOGGER_BLOG_ID=999000111",
                    ]
                ),
                encoding="utf-8",
            )
            mock_output_dir = tmp_root / "output"
            mock_state_dir = tmp_root / "state"

            mock_cloudinary_resp = MagicMock()
            mock_cloudinary_resp.status_code = 200
            mock_cloudinary_resp.json.return_value = {
                "secure_url": "https://res.cloudinary.com/demo-cloud/image/upload/v1/naver-blog-thumbnails/cover.png",
                "public_id": "naver-blog-thumbnails/cover",
                "width": 1200,
                "height": 1200,
                "format": "png",
            }
            mock_cloudinary_resp.raise_for_status.return_value = None

            mock_service = MagicMock()
            mock_insert = mock_service.posts.return_value.insert
            mock_insert.return_value.execute.return_value = {
                "id": "11223344",
                "title": "오사카 주유패스 비교",
                "url": "https://etc.jk-str.com/2026/11/osaka.html",
                "labels": ["오사카", "주유패스"],
            }

            with (
                patch.dict(os.environ, {}, clear=True),
                patch.object(config, "DEFAULT_OUTPUT_DIR", mock_output_dir),
                patch.object(config, "DEFAULT_STATE_DIR", mock_state_dir),
                patch("thumbnail_maker.requests.post", return_value=mock_cloudinary_resp) as mock_post,
                patch("blogger_draft.get_blogger_service", return_value=mock_service),
            ):
                code, stdout, stderr = _run_cli(
                    [
                        "--env-file",
                        str(env_file),
                        "publish-draft",
                        "--title",
                        "오사카 주유패스 비교",
                        "--html-file",
                        str(html_file),
                        "--labels",
                        "오사카, 주유패스",
                        "--category",
                        "travel",
                        "--thumbnail-alt",
                        "오사카 주유패스 대표 썸네일",
                    ]
                )

            self.assertEqual(code, 0, stderr)
            mock_post.assert_called_once()
            mock_insert.assert_called_once()

            insert_kwargs = mock_insert.call_args.kwargs
            self.assertEqual(insert_kwargs["blogId"], "999000111")
            self.assertTrue(insert_kwargs["isDraft"])
            posted_html = insert_kwargs["body"]["content"]
            self.assertIn(
                'src="https://res.cloudinary.com/demo-cloud/image/upload/v1/naver-blog-thumbnails/cover.png"',
                posted_html,
            )
            self.assertIn('alt="오사카 주유패스 대표 썸네일"', posted_html)

            data = json.loads(stdout)
            self.assertEqual(
                data["thumbnail_url"],
                "https://res.cloudinary.com/demo-cloud/image/upload/v1/naver-blog-thumbnails/cover.png",
            )
            self.assertTrue(Path(data["thumbnail_local_path"]).is_file())
            self.assertEqual(data["post_result"]["post_id"], "11223344")
            self.assertTrue(data["post_result"]["is_draft"])

    def test_publish_draft_with_thumbnail_url_skips_create_and_upload(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)
            html_file = tmp_root / "article.html"
            html_file.write_text(SAMPLE_HTML_BODY, encoding="utf-8")
            missing_env = tmp_root / "nonexistent.env"

            with (
                patch.dict(os.environ, {}, clear=True),
                patch("thumbnail_maker.create_thumbnail") as mock_create,
                patch("thumbnail_maker.upload_to_cloudinary") as mock_upload,
            ):
                code, stdout, stderr = _run_cli(
                    [
                        "--env-file",
                        str(missing_env),
                        "publish-draft",
                        "--title",
                        "외부 썸네일 테스트",
                        "--html-file",
                        str(html_file),
                        "--thumbnail-url",
                        "https://cdn.example.com/ready.png",
                        "--dry-run",
                    ]
                )

            self.assertEqual(code, 0, stderr)
            mock_create.assert_not_called()
            mock_upload.assert_not_called()
            data = json.loads(stdout)
            self.assertIsNone(data["thumbnail_local_path"])
            self.assertEqual(data["thumbnail_url"], "https://cdn.example.com/ready.png")
            self.assertTrue(data["post_result"]["has_thumbnail"])

    def test_publish_draft_with_existing_thumbnail_file_and_dedupe_json_ld(self) -> None:
        html_with_json_ld = (
            SAMPLE_HTML_BODY
            + '\n<script type="application/ld+json">{"@context":"https://schema.org","@type":"BlogPosting"}</script>'
        )
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)
            html_file = tmp_root / "with_ld.html"
            html_file.write_text(html_with_json_ld, encoding="utf-8")
            existing_png = tmp_root / "existing.png"
            existing_png.write_bytes(b"png-bytes")
            extra_ld = tmp_root / "extra_ld.json"
            extra_ld.write_text('{"@type": "FAQPage"}', encoding="utf-8")
            missing_env = tmp_root / "nonexistent.env"

            mock_service = MagicMock()
            mock_insert = mock_service.posts.return_value.insert
            mock_insert.return_value.execute.return_value = {
                "id": "42",
                "title": "중복 JSON-LD 방지",
                "url": "https://etc.jk-str.com/42.html",
                "labels": [],
            }

            with (
                patch.dict(os.environ, {}, clear=True),
                patch("thumbnail_maker.create_thumbnail") as mock_create,
                patch("blogger_draft.get_blogger_service", return_value=mock_service),
            ):
                code, stdout, stderr = _run_cli(
                    [
                        "--env-file",
                        str(missing_env),
                        "publish-draft",
                        "--title",
                        "중복 JSON-LD 방지",
                        "--html-file",
                        str(html_file),
                        "--thumbnail-file",
                        str(existing_png),
                        "--json-ld-file",
                        str(extra_ld),
                        "--no-upload",
                    ]
                )

            self.assertEqual(code, 0, stderr)
            mock_create.assert_not_called()
            posted_html = mock_insert.call_args.kwargs["body"]["content"]
            ld_blocks = re.findall(r"application/ld\+json", posted_html, flags=re.IGNORECASE)
            self.assertEqual(len(ld_blocks), 1)
            data = json.loads(stdout)
            self.assertEqual(data["thumbnail_local_path"], str(existing_png))

    def test_publish_draft_invalid_arguments_and_missing_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)
            valid_html = tmp_root / "valid.html"
            valid_html.write_text(SAMPLE_HTML_BODY, encoding="utf-8")
            empty_html = tmp_root / "empty.html"
            empty_html.write_text("   \n  ", encoding="utf-8")
            bad_json_ld = tmp_root / "bad.json"
            bad_json_ld.write_text("{invalid json", encoding="utf-8")

            # 1) 존재하지 않는 HTML 파일
            code, _, stderr = _run_cli(
                [
                    "publish-draft",
                    "--title",
                    "제목",
                    "--html-file",
                    str(tmp_root / "missing.html"),
                    "--dry-run",
                ]
            )
            self.assertEqual(code, 1)
            self.assertEqual(json.loads(stderr)["error"], "FileNotFoundError")

            # 2) 빈 HTML 본문 파일
            code, _, stderr = _run_cli(
                [
                    "publish-draft",
                    "--title",
                    "제목",
                    "--html-file",
                    str(empty_html),
                    "--dry-run",
                ]
            )
            self.assertEqual(code, 1)
            self.assertEqual(json.loads(stderr)["error"], "ValueError")

            # 3) 공백 제목
            code, _, stderr = _run_cli(
                [
                    "publish-draft",
                    "--title",
                    "   ",
                    "--html-file",
                    str(valid_html),
                    "--dry-run",
                ]
            )
            self.assertEqual(code, 1)
            self.assertEqual(json.loads(stderr)["error"], "ValueError")

            # 4) 존재하지 않는 thumbnail-file
            code, _, stderr = _run_cli(
                [
                    "publish-draft",
                    "--title",
                    "제목",
                    "--html-file",
                    str(valid_html),
                    "--thumbnail-file",
                    str(tmp_root / "missing.png"),
                    "--dry-run",
                ]
            )
            self.assertEqual(code, 1)
            self.assertEqual(json.loads(stderr)["error"], "FileNotFoundError")

            # 5) 잘못된 thumbnail-url
            code, _, stderr = _run_cli(
                [
                    "publish-draft",
                    "--title",
                    "제목",
                    "--html-file",
                    str(valid_html),
                    "--thumbnail-url",
                    "ftp://invalid-scheme/image.png",
                    "--dry-run",
                ]
            )
            self.assertEqual(code, 1)
            self.assertEqual(json.loads(stderr)["error"], "ValueError")

            # 6) 잘못된 JSON-LD 파일
            code, _, stderr = _run_cli(
                [
                    "publish-draft",
                    "--title",
                    "제목",
                    "--html-file",
                    str(valid_html),
                    "--json-ld-file",
                    str(bad_json_ld),
                    "--dry-run",
                ]
            )
            self.assertEqual(code, 1)
            self.assertEqual(json.loads(stderr)["error"], "ValueError")

            # 7) 허용되지 않은 category (argparse exit 2)
            with self.assertRaises(SystemExit) as sys_exit_ctx:
                _run_cli(
                    [
                        "publish-draft",
                        "--title",
                        "제목",
                        "--html-file",
                        str(valid_html),
                        "--category",
                        "unknown-cat",
                        "--dry-run",
                    ]
                )
            self.assertEqual(sys_exit_ctx.exception.code, 2)

    def test_publish_draft_with_post_id_dry_run_returns_update_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)
            html_file = tmp_root / "draft.html"
            html_file.write_text(SAMPLE_HTML_BODY, encoding="utf-8")
            missing_env = tmp_root / "nonexistent.env"

            with (
                patch.dict(os.environ, {}, clear=True),
                patch.object(config, "DEFAULT_OUTPUT_DIR", tmp_root / "output"),
                patch.object(config, "DEFAULT_STATE_DIR", tmp_root / "state"),
                patch("thumbnail_maker.upload_to_cloudinary") as mock_upload,
                patch("blogger_draft.get_blogger_service") as mock_blogger,
            ):
                code, stdout, stderr = _run_cli(
                    [
                        "--env-file",
                        str(missing_env),
                        "publish-draft",
                        "--post-id",
                        " 888777666 ",
                        "--title",
                        "수정된 초안 제목",
                        "--html-file",
                        str(html_file),
                        "--labels",
                        "김장, 절임배추, 김장",
                        "--dry-run",
                    ]
                )

            self.assertEqual(code, 0, stderr)
            mock_upload.assert_not_called()
            mock_blogger.assert_not_called()

            data = json.loads(stdout)
            post_res = data["post_result"]
            self.assertEqual(post_res["status"], "dry_run")
            self.assertEqual(post_res["action"], "update")
            self.assertEqual(post_res["post_id"], "888777666")
            self.assertEqual(post_res["title"], "수정된 초안 제목")
            self.assertEqual(post_res["labels"], ["김장", "절임배추"])
            self.assertTrue(post_res["is_draft"])
            self.assertTrue(Path(data["thumbnail_local_path"]).is_file())

    def test_publish_draft_with_post_id_calls_update_draft_post_and_patches_draft(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)
            html_file = tmp_root / "draft.html"
            html_file.write_text(SAMPLE_HTML_BODY, encoding="utf-8")
            missing_env = tmp_root / "nonexistent.env"

            mock_service = MagicMock()
            mock_posts = mock_service.posts.return_value
            mock_posts.get.return_value.execute.return_value = {
                "id": "555000111",
                "status": "DRAFT",
            }
            mock_posts.patch.return_value.execute.return_value = {
                "id": "555000111",
                "status": "DRAFT",
                "title": "초안 수정 완료",
                "url": "https://etc.jk-str.com/2026/11/updated.html",
                "labels": ["김장준비", "체크리스트"],
            }

            with (
                patch.dict(os.environ, {}, clear=True),
                patch.object(config, "DEFAULT_OUTPUT_DIR", tmp_root / "output"),
                patch.object(config, "DEFAULT_STATE_DIR", tmp_root / "state"),
                patch("blogger_draft.create_draft_post") as mock_create_post,
                patch("blogger_draft.get_blogger_service", return_value=mock_service),
            ):
                code, stdout, stderr = _run_cli(
                    [
                        "--env-file",
                        str(missing_env),
                        "publish-draft",
                        "--post-id",
                        "555000111",
                        "--title",
                        "초안 수정 완료",
                        "--html-file",
                        str(html_file),
                        "--labels",
                        "김장준비, 체크리스트",
                        "--thumbnail-url",
                        "https://cdn.example.com/updated-cover.png",
                    ]
                )

            self.assertEqual(code, 0, stderr)
            mock_create_post.assert_not_called()
            mock_posts.insert.assert_not_called()
            mock_posts.get.assert_called_once_with(
                blogId=config.DEFAULT_BLOG_ID,
                postId="555000111",
                view="ADMIN",
            )
            mock_posts.patch.assert_called_once()
            patch_kwargs = mock_posts.patch.call_args.kwargs
            self.assertEqual(patch_kwargs["blogId"], config.DEFAULT_BLOG_ID)
            self.assertEqual(patch_kwargs["postId"], "555000111")
            self.assertEqual(patch_kwargs["body"]["title"], "초안 수정 완료")
            self.assertIn(
                'src="https://cdn.example.com/updated-cover.png"',
                patch_kwargs["body"]["content"],
            )

            data = json.loads(stdout)
            self.assertEqual(data["thumbnail_url"], "https://cdn.example.com/updated-cover.png")
            self.assertEqual(data["post_result"]["status"], "success")
            self.assertEqual(data["post_result"]["action"], "update")
            self.assertEqual(data["post_result"]["post_id"], "555000111")
            self.assertTrue(data["post_result"]["is_draft"])
            self.assertEqual(
                data["post_result"]["edit_url"],
                f"https://www.blogger.com/blog/post/edit/{config.DEFAULT_BLOG_ID}/555000111",
            )

    def test_publish_draft_with_post_id_delegates_exact_args_to_update_draft_post(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)
            html_file = tmp_root / "draft.html"
            html_file.write_text(SAMPLE_HTML_BODY, encoding="utf-8")
            missing_env = tmp_root / "nonexistent.env"

            fake_update_result = {
                "status": "success",
                "action": "update",
                "blog_id": "123123",
                "post_id": "999888",
                "title": "직접 위임 테스트",
                "url": "https://etc.jk-str.com/2026/11/delegated.html",
                "edit_url": "https://www.blogger.com/blog/post/edit/123123/999888",
                "is_draft": True,
                "labels": ["테스트"],
            }

            with (
                patch.dict(os.environ, {}, clear=True),
                patch.object(config, "DEFAULT_OUTPUT_DIR", tmp_root / "output"),
                patch.object(config, "DEFAULT_STATE_DIR", tmp_root / "state"),
                patch("blogger_draft.update_draft_post", return_value=fake_update_result) as mock_update,
                patch("blogger_draft.create_draft_post") as mock_create,
            ):
                code, stdout, stderr = _run_cli(
                    [
                        "--env-file",
                        str(missing_env),
                        "publish-draft",
                        "--post-id",
                        "999888",
                        "--blog-id",
                        "123123",
                        "--title",
                        "직접 위임 테스트",
                        "--html-file",
                        str(html_file),
                        "--labels",
                        "테스트",
                        "--no-upload",
                    ]
                )

            self.assertEqual(code, 0, stderr)
            mock_create.assert_not_called()
            mock_update.assert_called_once()
            update_kwargs = mock_update.call_args.kwargs
            self.assertEqual(update_kwargs["post_id"], "999888")
            self.assertEqual(update_kwargs["blog_id"], "123123")
            self.assertEqual(update_kwargs["title"], "직접 위임 테스트")
            self.assertEqual(update_kwargs["labels"], ["테스트"])
            self.assertFalse(update_kwargs["dry_run"])
            self.assertEqual(json.loads(stdout)["post_result"], fake_update_result)

    def test_publish_draft_blank_post_id_raises_value_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)
            html_file = tmp_root / "draft.html"
            html_file.write_text(SAMPLE_HTML_BODY, encoding="utf-8")

            for blank_post_id in ("", "   "):
                with (
                    self.subTest(post_id=blank_post_id),
                    patch("thumbnail_maker.create_thumbnail") as mock_create_thumb,
                    patch("blogger_draft.update_draft_post") as mock_update,
                    patch("blogger_draft.create_draft_post") as mock_create,
                ):
                    code, stdout, stderr = _run_cli(
                        [
                            "publish-draft",
                            "--post-id",
                            blank_post_id,
                            "--title",
                            "공백 ID 테스트",
                            "--html-file",
                            str(html_file),
                            "--dry-run",
                        ]
                    )

                self.assertEqual(code, 1)
                self.assertEqual(stdout, "")
                mock_create_thumb.assert_not_called()
                mock_update.assert_not_called()
                mock_create.assert_not_called()
                err = json.loads(stderr)
                self.assertEqual(err["status"], "error")
                self.assertEqual(err["error"], "ValueError")

    def test_publish_draft_auto_injects_cloudinary_image_into_body_json_ld(self) -> None:
        html_with_inline_json_ld = (
            SAMPLE_HTML_BODY
            + '\n<script type="application/ld+json">\n'
            + json.dumps(
                {
                    "@context": "https://schema.org",
                    "@graph": [
                        {
                            "@type": "BlogPosting",
                            "headline": "김장 재료 준비 가이드",
                            "inLanguage": "ko-KR",
                        },
                        {
                            "@type": "FAQPage",
                            "mainEntity": [
                                {
                                    "@type": "Question",
                                    "name": "생배추와 절임배추 중 무엇이 유리할까요?",
                                    "acceptedAnswer": {
                                        "@type": "Answer",
                                        "text": "소규모 김장은 절임배추가 편리합니다.",
                                    },
                                }
                            ],
                        },
                    ],
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n</script>"
        )

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)
            html_file = tmp_root / "with_schema.html"
            html_file.write_text(html_with_inline_json_ld, encoding="utf-8")
            env_file = tmp_root / ".env"
            env_file.write_text(
                "\n".join(
                    [
                        "CLOUDINARY_CLOUD_NAME=demo-cloud",
                        "CLOUDINARY_API_KEY=demo-key",
                        "CLOUDINARY_API_SECRET=demo-secret",
                    ]
                ),
                encoding="utf-8",
            )

            expected_url = (
                "https://res.cloudinary.com/demo-cloud/image/upload/v1/"
                "naver-blog-thumbnails/auto-schema-cover.png"
            )
            mock_cloudinary_resp = MagicMock()
            mock_cloudinary_resp.status_code = 200
            mock_cloudinary_resp.json.return_value = {
                "secure_url": expected_url,
                "public_id": "naver-blog-thumbnails/auto-schema-cover",
                "width": 1200,
                "height": 1200,
                "format": "png",
            }
            mock_cloudinary_resp.raise_for_status.return_value = None

            mock_service = MagicMock()
            mock_insert = mock_service.posts.return_value.insert
            mock_insert.return_value.execute.return_value = {
                "id": "777000111",
                "title": "김장 재료 준비 가이드",
                "url": "https://etc.jk-str.com/2026/11/kimchi-guide.html",
                "labels": ["김장"],
            }

            with (
                patch.dict(os.environ, {}, clear=True),
                patch.object(config, "DEFAULT_OUTPUT_DIR", tmp_root / "output"),
                patch.object(config, "DEFAULT_STATE_DIR", tmp_root / "state"),
                patch("thumbnail_maker.requests.post", return_value=mock_cloudinary_resp),
                patch("blogger_draft.get_blogger_service", return_value=mock_service),
            ):
                code, stdout, stderr = _run_cli(
                    [
                        "--env-file",
                        str(env_file),
                        "publish-draft",
                        "--title",
                        "김장 재료 준비 가이드",
                        "--html-file",
                        str(html_file),
                        "--labels",
                        "김장",
                    ]
                )

            self.assertEqual(code, 0, stderr)
            posted_html = mock_insert.call_args.kwargs["body"]["content"]
            self.assertIn(f'src="{expected_url}"', posted_html)

            ld_match = re.search(
                r'<script type="application/ld\+json">\s*(.*?)\s*</script>',
                posted_html,
                flags=re.DOTALL | re.IGNORECASE,
            )
            self.assertIsNotNone(ld_match)
            ld_data = json.loads(ld_match.group(1))
            self.assertEqual(ld_data["@graph"][0]["image"], expected_url)
            self.assertNotIn("image", ld_data["@graph"][1])
            self.assertEqual(json.loads(stdout)["thumbnail_url"], expected_url)


class TestCLISubprocessExecution(unittest.TestCase):
    """실제 서브프로세스 환경(Windows UTF-8 출력 및 sys.path 보장) 검증."""

    def test_subprocess_parse_sample_outputs_valid_utf8_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)
            sample_file = tmp_root / "sample.txt"
            sample_file.write_text(SAMPLE_NEWSLETTER_TEXT, encoding="utf-8")

            cmd = [sys.executable]
            if sys.flags.dont_write_bytecode:
                cmd.append("-B")
            cmd.extend([str(PROJECT_DIR / "cli.py"), "parse-sample", "--file", str(sample_file)])
            proc = subprocess.run(
                cmd,
                cwd=str(tmp_root),
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )

            self.assertEqual(proc.returncode, 0, proc.stderr)
            parsed = json.loads(proc.stdout)
            self.assertEqual(parsed["main_keywords"][0]["keyword"], "김장 재료")


if __name__ == "__main__":
    unittest.main()
