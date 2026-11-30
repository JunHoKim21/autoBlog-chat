"""thumbnail_maker 모듈 단위 테스트."""

from __future__ import annotations

import hashlib
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests
from PIL import Image, ImageDraw, ImageFont

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

import config
import thumbnail_maker


def _make_settings(
    cloud_name: str = "demo-cloud",
    api_key: str = "demo-key",
    api_secret: str = "demo-secret",
    folder: str = "naver-blog-thumbnails",
) -> config.Settings:
    """테스트용 `Settings` 인스턴스를 생성합니다."""
    return config.Settings(
        naver_id="",
        naver_app_password="",
        imap_host=config.DEFAULT_IMAP_HOST,
        imap_port=config.DEFAULT_IMAP_PORT,
        imap_mailbox=config.DEFAULT_IMAP_MAILBOX,
        newsletter_sender="",
        newsletter_subject_keyword="",
        cloudinary_cloud_name=cloud_name,
        cloudinary_api_key=api_key,
        cloudinary_api_secret=api_secret,
        cloudinary_folder=folder,
        blogger_blog_id=config.DEFAULT_BLOG_ID,
        output_dir=config.DEFAULT_OUTPUT_DIR,
        state_dir=config.DEFAULT_STATE_DIR,
    )


class TestLoadFont(unittest.TestCase):
    """한글 폰트 탐색 및 가변 폰트 폴백 테스트."""

    def test_load_font_bold_and_regular_render_korean(self) -> None:
        for bold in (True, False):
            font = thumbnail_maker._load_font(44, bold=bold)
            bbox = font.getbbox("한글·테스트 2026 | etc.jk-str.com")
            self.assertGreater(bbox[2] - bbox[0], 100)
            self.assertGreater(bbox[3] - bbox[1], 20)

    def test_load_font_noto_vf_variation_failure_does_not_raise(self) -> None:
        mock_vf_font = MagicMock()
        mock_vf_font.set_variation_by_axes.side_effect = OSError("axes not supported")

        real_is_file = Path.is_file

        def fake_is_file(self: Path) -> bool:
            name_lower = self.name.lower()
            if name_lower in {"jua-regular.ttf", "dohyeon-regular.ttf", "malgunbd.ttf"}:
                return False
            if name_lower == "notosanskr-vf.ttf":
                return True
            return real_is_file(self)

        with (
            patch.object(Path, "is_file", fake_is_file),
            patch.object(
                thumbnail_maker.ImageFont,
                "truetype",
                return_value=mock_vf_font,
            ) as mock_truetype,
        ):
            loaded = thumbnail_maker._load_font(48, bold=True)

        self.assertIs(loaded, mock_vf_font)
        mock_truetype.assert_called_once_with(
            r"C:\Windows\Fonts\NotoSansKR-VF.ttf",
            size=48,
        )
        mock_vf_font.set_variation_by_axes.assert_called_once_with([900])

    def test_load_font_prefers_bundled_jua_for_korean_text(self) -> None:
        text = "김장 준비 가이드"
        loaded = thumbnail_maker._load_font(48, bold=True, text=text)

        self.assertIsInstance(loaded, ImageFont.FreeTypeFont)
        self.assertEqual(
            Path(loaded.path).resolve(),
            (thumbnail_maker.ASSETS_FONTS_DIR / "Jua-Regular.ttf").resolve(),
        )
        self.assertEqual(thumbnail_maker._count_missing_glyphs(loaded, text), 0)

    def test_load_font_falls_back_when_bundled_font_has_missing_glyphs(self) -> None:
        text = "기준 · ₩10,000 × 2"
        jua_path = thumbnail_maker.ASSETS_FONTS_DIR / "Jua-Regular.ttf"
        jua_font = ImageFont.truetype(str(jua_path), size=48)
        self.assertGreater(thumbnail_maker._count_missing_glyphs(jua_font, text), 0)

        fallback_font = thumbnail_maker._load_font(48, bold=True, text=text)

        self.assertIsInstance(fallback_font, ImageFont.FreeTypeFont)
        self.assertEqual(thumbnail_maker._count_missing_glyphs(fallback_font, text), 0)
        self.assertNotIn(
            Path(fallback_font.path).name,
            {"Jua-Regular.ttf", "DoHyeon-Regular.ttf"},
        )


class TestCreateThumbnail(unittest.TestCase):
    """1200x1200 레트로 창 카드 썸네일 생성 및 줄바꿈 검증 테스트."""

    def test_create_thumbnail_for_all_categories_and_default(self) -> None:
        categories = ("guide", "compare", "person", "travel", "unknown")
        samples: dict[str, bytes] = {}

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)
            for category in categories:
                out_file = tmp_root / f"thumb_{category}.png"
                result = thumbnail_maker.create_thumbnail(
                    title="2026년 연말정산 소득공제 핵심 체크리스트",
                    category=category,
                    subtitle="직장인과 프리랜서를 위한 공제 항목 요약",
                    output_path=out_file,
                )

                self.assertEqual(result, out_file)
                self.assertTrue(result.is_file(), f"파일이 생성되지 않음: {result}")

                with Image.open(result) as img:
                    self.assertEqual(img.format, "PNG")
                    self.assertEqual(img.size, (1200, 1200))

                    # 단색 이미지가 아닌 충분한 픽셀 다양성이 존재하는지 확인
                    reduced = img.resize((120, 120))
                    pixel_data = (
                        reduced.get_flattened_data()
                        if hasattr(reduced, "get_flattened_data")
                        else reduced.getdata()
                    )
                    unique_colors = set(pixel_data)
                    self.assertGreater(len(unique_colors), 80)

                    extrema = img.getextrema()
                    for channel_min, channel_max in extrema[:3]:
                        self.assertLess(channel_min, channel_max)

                    samples[category] = reduced.tobytes()

        # 카테고리별 팔레트가 실제로 서로 다른 이미지를 만드는지 확인
        self.assertEqual(len(set(samples.values())), len(categories))

    def test_long_korean_title_wrapping_and_auto_shrink(self) -> None:
        long_title = (
            "서울 및 수도권 신혼부부 특별공급 청약 자격 요건부터 "
            "소득 기준과 가점 계산 방법까지 한눈에 정리한 완벽 체크리스트 가이드"
        )
        unbroken_title = "가나다라마바사아자차카타파하" * 8

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)

            out_spaced = tmp_root / "long_spaced.png"
            thumbnail_maker.create_thumbnail(
                title=long_title,
                category="compare",
                subtitle="공고문 핵심 기준과 자주 묻는 질문을 함께 정리했습니다.",
                output_path=out_spaced,
            )
            self.assertTrue(out_spaced.is_file())
            with Image.open(out_spaced) as img:
                self.assertEqual(img.size, (1200, 1200))

            out_unbroken = tmp_root / "long_unbroken.png"
            thumbnail_maker.create_thumbnail(
                title=unbroken_title,
                category="person",
                output_path=out_unbroken,
            )
            self.assertTrue(out_unbroken.is_file())
            with Image.open(out_unbroken) as img:
                self.assertEqual(img.size, (1200, 1200))

        # 내부 줄바꿈 헬퍼가 3줄 이내 및 최대 너비 이내를 보장하는지 검증
        dummy = Image.new("RGBA", (1200, 1200))
        draw = ImageDraw.Draw(dummy)
        max_w = 780
        for candidate in (long_title, unbroken_title):
            font, lines, _ = thumbnail_maker._fit_text_block(
                draw,
                candidate,
                thumbnail_maker.TITLE_FONT_SIZES,
                bold=True,
                max_width=max_w,
                max_lines=3,
                max_height=680,
            )
            self.assertLessEqual(len(lines), 3)
            for line in lines:
                _, _, line_w, _ = thumbnail_maker._measure_text(draw, line, font)
                self.assertLessEqual(line_w, max_w)

    def test_wrap_text_lines_balances_words_and_avoids_single_word_orphan(self) -> None:
        dummy = Image.new("RGBA", (1200, 1200))
        draw = ImageDraw.Draw(dummy)
        sample = "직장인 연말정산 소득공제 핵심 요약 정리"
        max_w = 620
        font = thumbnail_maker._load_font(84, bold=True, text=sample)

        greedy_lines = thumbnail_maker._wrap_text_lines_greedy(draw, sample, font, max_w)
        balanced_lines = thumbnail_maker._wrap_text_lines(draw, sample, font, max_w)
        unbalanced_lines = thumbnail_maker._wrap_text_lines(
            draw, sample, font, max_w, balance=False
        )

        self.assertEqual(len(greedy_lines), 3)
        self.assertEqual(len(greedy_lines[-1].split()), 1)
        self.assertEqual(len(balanced_lines), len(greedy_lines))
        self.assertGreaterEqual(len(balanced_lines[-1].split()), 2)
        self.assertEqual(" ".join(balanced_lines), sample)
        self.assertEqual(unbalanced_lines, greedy_lines)
        for line in balanced_lines:
            _, _, line_w, _ = thumbnail_maker._measure_text(draw, line, font)
            self.assertLessEqual(line_w, max_w)

    def test_create_thumbnail_default_output_path_uses_thumbnails_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            mock_output_dir = Path(tmp_dir)
            with patch.object(config, "DEFAULT_OUTPUT_DIR", mock_output_dir):
                saved_path = thumbnail_maker.create_thumbnail(
                    title="제주도 3박 4일 렌터카 여행 지원금 신청 방법!",
                    category="travel",
                )

                self.assertTrue(saved_path.is_file())
                self.assertEqual(saved_path.parent, mock_output_dir / "thumbnails")
                self.assertRegex(
                    saved_path.name,
                    re.compile(r"^제주도-3박-4일-렌터카-여행-지원금-신청-방법_\d{8}_\d{6}_\d{6}\.png$"),
                )
                with Image.open(saved_path) as img:
                    self.assertEqual(img.size, (1200, 1200))


class TestCloudinaryUpload(unittest.TestCase):
    """Cloudinary 서명 생성 및 업로드 API 모킹 테스트."""

    def test_generate_signature_exact_sha1_and_key_sorting(self) -> None:
        params = {
            "timestamp": 1700000000,
            "public_id": "post-thumb-01",
            "folder": "naver-blog-thumbnails",
            "empty_ignored": "",
            "none_ignored": None,
        }
        api_secret = "super-secret-value"
        expected_raw = (
            "folder=naver-blog-thumbnails"
            "&public_id=post-thumb-01"
            "&timestamp=1700000000"
            "super-secret-value"
        )
        expected_sig = hashlib.sha1(expected_raw.encode("utf-8")).hexdigest()

        actual_sig = thumbnail_maker.generate_signature(params, api_secret)
        self.assertEqual(actual_sig, expected_sig)

    def test_upload_to_cloudinary_success(self) -> None:
        settings = _make_settings()

        with tempfile.TemporaryDirectory() as tmp_dir:
            img_path = Path(tmp_dir) / "sample.png"
            thumbnail_maker.create_thumbnail(
                title="테스트 썸네일",
                category="guide",
                output_path=img_path,
            )

            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.json.return_value = {
                "secure_url": "https://res.cloudinary.com/demo-cloud/image/upload/v1/naver-blog-thumbnails/my-slug.png",
                "public_id": "naver-blog-thumbnails/my-slug",
                "width": 1200,
                "height": 1200,
                "format": "png",
            }
            mock_response.raise_for_status.return_value = None

            with (
                patch("thumbnail_maker.time.time", return_value=1700000123.9),
                patch(
                    "thumbnail_maker.requests.post",
                    return_value=mock_response,
                ) as mock_post,
            ):
                result = thumbnail_maker.upload_to_cloudinary(
                    image_path=img_path,
                    settings=settings,
                    public_id="my-slug",
                )

        self.assertEqual(
            result,
            {
                "secure_url": "https://res.cloudinary.com/demo-cloud/image/upload/v1/naver-blog-thumbnails/my-slug.png",
                "public_id": "naver-blog-thumbnails/my-slug",
                "width": 1200,
                "height": 1200,
                "format": "png",
            },
        )

        mock_post.assert_called_once()
        call_args, call_kwargs = mock_post.call_args
        self.assertEqual(
            call_args[0],
            "https://api.cloudinary.com/v1_1/demo-cloud/image/upload",
        )
        self.assertEqual(call_kwargs["timeout"], 30)
        self.assertIn("file", call_kwargs["files"])

        sent_data = call_kwargs["data"]
        expected_sig = thumbnail_maker.generate_signature(
            {
                "folder": "naver-blog-thumbnails",
                "public_id": "my-slug",
                "timestamp": 1700000123,
            },
            "demo-secret",
        )
        self.assertEqual(sent_data["api_key"], "demo-key")
        self.assertEqual(sent_data["folder"], "naver-blog-thumbnails")
        self.assertEqual(sent_data["public_id"], "my-slug")
        self.assertEqual(sent_data["timestamp"], 1700000123)
        self.assertEqual(sent_data["signature"], expected_sig)

    def test_upload_to_cloudinary_missing_settings_raises(self) -> None:
        bad_settings = _make_settings(api_secret="")
        with tempfile.TemporaryDirectory() as tmp_dir:
            img_path = Path(tmp_dir) / "sample.png"
            img_path.write_bytes(b"png")
            with self.assertRaises(ValueError):
                thumbnail_maker.upload_to_cloudinary(img_path, bad_settings)

    def test_upload_to_cloudinary_missing_file_raises(self) -> None:
        settings = _make_settings()
        with tempfile.TemporaryDirectory() as tmp_dir:
            missing_path = Path(tmp_dir) / "does_not_exist.png"
            with self.assertRaises(FileNotFoundError):
                thumbnail_maker.upload_to_cloudinary(missing_path, settings)

    def test_upload_to_cloudinary_error_json_raises(self) -> None:
        settings = _make_settings()
        with tempfile.TemporaryDirectory() as tmp_dir:
            img_path = Path(tmp_dir) / "sample.png"
            img_path.write_bytes(b"fake-png-data")

            mock_response = MagicMock()
            mock_response.status_code = 400
            mock_response.json.return_value = {
                "error": {"message": "Invalid Signature abc123"},
            }

            with patch("thumbnail_maker.requests.post", return_value=mock_response):
                with self.assertRaises(RuntimeError) as ctx:
                    thumbnail_maker.upload_to_cloudinary(img_path, settings)

            self.assertIn("Invalid Signature abc123", str(ctx.exception))

    def test_upload_to_cloudinary_http_error_raises(self) -> None:
        settings = _make_settings()
        with tempfile.TemporaryDirectory() as tmp_dir:
            img_path = Path(tmp_dir) / "sample.png"
            img_path.write_bytes(b"fake-png-data")

            mock_response = MagicMock()
            mock_response.status_code = 502
            mock_response.json.side_effect = ValueError("not json")
            mock_response.raise_for_status.side_effect = requests.HTTPError("502 Bad Gateway")

            with patch("thumbnail_maker.requests.post", return_value=mock_response):
                with self.assertRaises(RuntimeError) as ctx:
                    thumbnail_maker.upload_to_cloudinary(img_path, settings)

            self.assertIn("502", str(ctx.exception))

    def test_upload_to_cloudinary_network_error_raises(self) -> None:
        settings = _make_settings()
        with tempfile.TemporaryDirectory() as tmp_dir:
            img_path = Path(tmp_dir) / "sample.png"
            img_path.write_bytes(b"fake-png-data")

            with patch(
                "thumbnail_maker.requests.post",
                side_effect=requests.Timeout("timed out"),
            ):
                with self.assertRaises(RuntimeError) as ctx:
                    thumbnail_maker.upload_to_cloudinary(img_path, settings)

            self.assertIn("요청 실패", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
