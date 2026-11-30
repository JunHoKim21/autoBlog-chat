"""1200x1200 레트로 창 카드 블로그 썸네일 생성 및 Cloudinary 서명 업로드 모듈."""

from __future__ import annotations

import hashlib
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import config

THUMBNAIL_WIDTH = 1200
THUMBNAIL_HEIGHT = 1200
SUPERSAMPLE_SCALE = 2
DEFAULT_BRAND_TEXT = "정확한 정보전달 | etc.jk-str.com"

ASSETS_FONTS_DIR = BASE_DIR / "assets" / "fonts"

FONT_CANDIDATES_BOLD: tuple[Path, ...] = (
    ASSETS_FONTS_DIR / "Jua-Regular.ttf",
    ASSETS_FONTS_DIR / "DoHyeon-Regular.ttf",
    Path(r"C:\Windows\Fonts\NotoSansKR-VF.ttf"),
    Path(r"C:\Windows\Fonts\malgunbd.ttf"),
    Path(r"C:\Windows\Fonts\NGULIM.TTF"),
    Path(r"C:\Windows\Fonts\malgun.ttf"),
)

FONT_CANDIDATES_REGULAR: tuple[Path, ...] = (
    ASSETS_FONTS_DIR / "Jua-Regular.ttf",
    ASSETS_FONTS_DIR / "DoHyeon-Regular.ttf",
    Path(r"C:\Windows\Fonts\malgun.ttf"),
    Path(r"C:\Windows\Fonts\NotoSansKR-VF.ttf"),
    Path(r"C:\Windows\Fonts\NGULIM.TTF"),
    Path(r"C:\Windows\Fonts\malgunbd.ttf"),
)

FALLBACK_FONT_NAMES: tuple[str, ...] = (
    "Jua-Regular.ttf",
    "DoHyeon-Regular.ttf",
    "malgunbd.ttf",
    "malgun.ttf",
    "NanumGothicBold.ttf",
    "NanumGothic.ttf",
    "AppleGothic.ttf",
)

TITLE_FONT_SIZES: tuple[int, ...] = (148, 134, 120, 108, 96, 84, 72, 62, 52)
SUBTITLE_FONT_SIZES: tuple[int, ...] = (28, 25, 22)


@dataclass(frozen=True)
class CategoryTheme:
    """카테고리별 도트 프레임 및 레트로 창 카드 컬러 팔레트."""

    badge_text: str
    tag_label: str
    frame_bg: tuple[int, int, int]
    title_color: tuple[int, int, int]
    dot_color: tuple[int, int, int, int] = (255, 255, 255, 235)
    titlebar_bg: tuple[int, int, int] = (234, 230, 239)
    outline_color: tuple[int, int, int] = (45, 45, 48)
    card_bg: tuple[int, int, int] = (255, 255, 255)


CATEGORY_THEMES: dict[str, CategoryTheme] = {
    "guide": CategoryTheme(
        badge_text="생활·준비 가이드",
        tag_label="핵심정리",
        frame_bg=(255, 95, 107),
        title_color=(255, 82, 47),
    ),
    "compare": CategoryTheme(
        badge_text="비교·선택 추천",
        tag_label="비교분석",
        frame_bg=(78, 148, 255),
        title_color=(37, 99, 235),
    ),
    "person": CategoryTheme(
        badge_text="인물·이슈 정리",
        tag_label="이슈정리",
        frame_bg=(155, 114, 242),
        title_color=(109, 40, 217),
    ),
    "travel": CategoryTheme(
        badge_text="여행·혜택 가이드",
        tag_label="여행혜택",
        frame_bg=(46, 196, 174),
        title_color=(13, 148, 136),
    ),
}

DEFAULT_THEME = CategoryTheme(
    badge_text="핵심 정보 요약",
    tag_label="핵심요약",
    frame_bg=(255, 178, 56),
    title_color=(217, 119, 6),
)


def _count_missing_glyphs(
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    text: str,
) -> int:
    """폰트가 지원하지 않는(결여 글리프) 비공백 고유 문자 수를 반환합니다."""
    if not text or not isinstance(font, ImageFont.FreeTypeFont):
        return 0
    try:
        notdef_mask = font.getmask("\uffff")
        notdef_sig = (notdef_mask.size, bytes(notdef_mask))
    except OSError:
        return 0

    missing = 0
    for ch in {c for c in text if not c.isspace()}:
        try:
            char_mask = font.getmask(ch)
            if (char_mask.size, bytes(char_mask)) == notdef_sig:
                missing += 1
        except OSError:
            missing += 1
    return missing


def _load_single_font(
    source: Path | str,
    size: int,
    target_weight: int,
) -> ImageFont.FreeTypeFont | None:
    """단일 폰트 파일/이름을 로드하고 가변 폰트면 축 가중치를 적용합니다."""
    try:
        font = ImageFont.truetype(str(source), size=size)
    except OSError:
        return None

    stem = source.stem.lower() if isinstance(source, Path) else Path(source).stem.lower()
    if "vf" in stem:
        try:
            font.set_variation_by_axes([target_weight])
        except (AttributeError, OSError, ValueError):
            pass
    return font


def _load_font(
    size: int,
    bold: bool = True,
    text: str | None = None,
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """번들 OFL 폰트(`Jua`→`DoHyeon`)와 시스템 폴백 폰트를 글리프 지원 여부까지 확인해 로드합니다."""
    candidates = FONT_CANDIDATES_BOLD if bold else FONT_CANDIDATES_REGULAR
    target_weight = 900 if bold else 500
    best_fallback: tuple[int, int, ImageFont.FreeTypeFont] | None = None
    attempt_index = 0

    for font_path in candidates:
        if not font_path.is_file():
            continue
        font = _load_single_font(font_path, size=size, target_weight=target_weight)
        if font is None:
            continue
        if not text:
            return font
        missing = _count_missing_glyphs(font, text)
        if missing == 0:
            return font
        if best_fallback is None or missing < best_fallback[0]:
            best_fallback = (missing, attempt_index, font)
        attempt_index += 1

    for font_name in FALLBACK_FONT_NAMES:
        font = _load_single_font(font_name, size=size, target_weight=target_weight)
        if font is None:
            continue
        if not text:
            return font
        missing = _count_missing_glyphs(font, text)
        if missing == 0:
            return font
        if best_fallback is None or missing < best_fallback[0]:
            best_fallback = (missing, attempt_index, font)
        attempt_index += 1

    if best_fallback is not None:
        return best_fallback[2]

    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _resolve_theme(category: str) -> CategoryTheme:
    """카테고리 키에 해당하는 컬러 테마를 반환합니다."""
    normalized = (category or "").strip().lower()
    return CATEGORY_THEMES.get(normalized, DEFAULT_THEME)


def _measure_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
) -> tuple[int, int, int, int]:
    """텍스트의 바운딩 박스 `(x_offset, y_offset, width, height)`를 반환합니다."""
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    return left, top, right - left, bottom - top


def _split_long_token(
    draw: ImageDraw.ImageDraw,
    token: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: int,
) -> list[str]:
    """공백 없이 `max_width`를 넘는 긴 토큰을 문자 단위로 분할합니다."""
    chunks: list[str] = []
    current = ""
    for ch in token:
        candidate = f"{current}{ch}"
        _, _, width, _ = _measure_text(draw, candidate, font)
        if width <= max_width or not current:
            current = candidate
        else:
            chunks.append(current)
            current = ch
    if current:
        chunks.append(current)
    return chunks


def _wrap_text_lines_greedy(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: int,
) -> list[str]:
    """픽셀 너비(`textbbox`)를 기준으로 탐욕적 단어 우선 줄바꿈을 수행합니다."""
    lines: list[str] = []
    for paragraph in text.splitlines() or [text]:
        words = paragraph.split()
        if not words:
            continue

        current_line = ""
        for word in words:
            candidate = f"{current_line} {word}" if current_line else word
            _, _, cand_width, _ = _measure_text(draw, candidate, font)
            if cand_width <= max_width:
                current_line = candidate
                continue

            if current_line:
                lines.append(current_line)
                current_line = ""

            _, _, word_width, _ = _measure_text(draw, word, font)
            if word_width <= max_width:
                current_line = word
            else:
                chunks = _split_long_token(draw, word, font, max_width)
                lines.extend(chunks[:-1])
                current_line = chunks[-1]

        if current_line:
            lines.append(current_line)

    return lines


def _balance_paragraph_words(
    draw: ImageDraw.ImageDraw,
    words: list[str],
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: int,
    line_count: int,
) -> list[str] | None:
    """어절 너비 편차와 마지막 줄 1단어 고립을 최소화하도록 `line_count`줄로 균형 배치합니다."""
    word_count = len(words)
    if line_count <= 1 or word_count < line_count:
        return None

    segment_widths: dict[tuple[int, int], int] = {}
    for start in range(word_count):
        for end in range(start + 1, word_count + 1):
            _, _, seg_w, _ = _measure_text(draw, " ".join(words[start:end]), font)
            if seg_w <= max_width:
                segment_widths[(start, end)] = seg_w

    total_word_width = sum(_measure_text(draw, word, font)[2] for word in words)
    ideal_width = total_word_width / line_count

    dp: list[dict[int, tuple[float, int]]] = [{} for _ in range(line_count + 1)]
    dp[0][0] = (0.0, -1)

    for line_idx in range(1, line_count + 1):
        for end in range(line_idx, word_count + 1):
            best_cost = float("inf")
            best_prev = -1
            for start in range(line_idx - 1, end):
                if start not in dp[line_idx - 1]:
                    continue
                seg_w = segment_widths.get((start, end))
                if seg_w is None:
                    continue
                cost = dp[line_idx - 1][start][0] + (seg_w - ideal_width) ** 2
                if line_idx == line_count and (end - start) == 1 and seg_w < ideal_width * 0.55:
                    cost += (ideal_width * 0.6) ** 2
                if cost < best_cost:
                    best_cost = cost
                    best_prev = start
            if best_prev != -1:
                dp[line_idx][end] = (best_cost, best_prev)

    if word_count not in dp[line_count]:
        return None

    bounds: list[tuple[int, int]] = []
    cursor = word_count
    for line_idx in range(line_count, 0, -1):
        prev = dp[line_idx][cursor][1]
        bounds.append((prev, cursor))
        cursor = prev
    bounds.reverse()
    return [" ".join(words[start:end]) for start, end in bounds]


def _wrap_text_lines(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: int,
    max_lines: int | None = None,
    balance: bool = True,
) -> list[str]:
    """픽셀 너비(`textbbox`)를 기준으로 균형 잡힌 어절 우선 자동 줄바꿈을 수행합니다."""
    greedy_lines = _wrap_text_lines_greedy(draw, text, font, max_width)
    if not balance or len(greedy_lines) <= 1:
        return greedy_lines
    if max_lines is not None and len(greedy_lines) > max_lines:
        return greedy_lines

    paragraphs = [line for line in (text.splitlines() or [text]) if line.split()]
    if len(paragraphs) != 1:
        return greedy_lines

    words = paragraphs[0].split()
    if not (2 <= len(words) <= 16):
        return greedy_lines
    if any(_measure_text(draw, word, font)[2] > max_width for word in words):
        return greedy_lines

    balanced = _balance_paragraph_words(draw, words, font, max_width, len(greedy_lines))
    return balanced if balanced is not None else greedy_lines


def _truncate_line_with_ellipsis(
    draw: ImageDraw.ImageDraw,
    line: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: int,
) -> str:
    """마지막 줄이 최대 너비를 넘거나 잘릴 때 폰트가 지원하는 말줄임표를 붙여 맞춥니다."""
    ellipsis = "…" if _count_missing_glyphs(font, "…") == 0 else "..."
    trimmed = line.rstrip()
    while trimmed:
        candidate = f"{trimmed}{ellipsis}"
        _, _, width, _ = _measure_text(draw, candidate, font)
        if width <= max_width:
            return candidate
        trimmed = trimmed[:-1].rstrip()
    return ellipsis


def _fit_text_block(
    draw: ImageDraw.ImageDraw,
    text: str,
    font_sizes: tuple[int, ...],
    bold: bool,
    max_width: int,
    max_lines: int,
    max_height: int,
    line_ratio: float = 1.24,
) -> tuple[ImageFont.FreeTypeFont | ImageFont.ImageFont, list[str], int]:
    """최대 줄 수와 높이에 맞춰 폰트 크기를 단계적으로 축소하며 균형 줄바꿈합니다."""
    selected_font = _load_font(font_sizes[-1], bold=bold, text=text)
    selected_lines: list[str] = [text]
    selected_step = int(font_sizes[-1] * line_ratio)
    words = text.split()

    for idx, size in enumerate(font_sizes):
        font = _load_font(size, bold=bold, text=text)
        has_overflow_word = any(_measure_text(draw, word, font)[2] > max_width for word in words)
        lines = _wrap_text_lines(
            draw,
            text,
            font,
            max_width,
            max_lines=max_lines,
        )
        step = int(size * line_ratio)
        total_height = len(lines) * step
        is_last_size = idx == len(font_sizes) - 1
        if (
            len(lines) <= max_lines
            and total_height <= max_height
            and (not has_overflow_word or is_last_size)
        ):
            return font, lines, step
        selected_font = font
        selected_lines = lines
        selected_step = step

    if len(selected_lines) > max_lines:
        clamped = selected_lines[:max_lines]
        clamped[-1] = _truncate_line_with_ellipsis(
            draw,
            clamped[-1],
            selected_font,
            max_width,
        )
        selected_lines = clamped

    return selected_font, selected_lines, selected_step


def _build_safe_slug(text: str, max_length: int = 40) -> str:
    """파일명에 안전한 슬러그 문자열을 생성합니다."""
    slug = re.sub(r"[^0-9a-zA-Z가-힣]+", "-", text.strip()).strip("-")
    if not slug:
        return "thumbnail"
    trimmed = slug[:max_length].strip("-")
    return trimmed or "thumbnail"


def _draw_dot_pattern(
    canvas: Image.Image,
    dot_color: tuple[int, int, int, int],
    scale: int,
) -> Image.Image:
    """배경 전체에 대칭 격자 원형 도트 패턴 레이어를 합성합니다."""
    width, height = canvas.size
    dot_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    dot_draw = ImageDraw.Draw(dot_layer)

    spacing = 56 * scale
    offset = 40 * scale
    radius = 4 * scale

    for cy in range(offset, height - offset + 1, spacing):
        for cx in range(offset, width - offset + 1, spacing):
            dot_draw.ellipse(
                (cx - radius, cy - radius, cx + radius, cy + radius),
                fill=dot_color,
            )

    return Image.alpha_composite(canvas, dot_layer)


def _draw_window_control_buttons(
    draw: ImageDraw.ImageDraw,
    card_right: int,
    card_top: int,
    titlebar_h: int,
    outline_color: tuple[int, int, int],
    scale: int,
) -> None:
    """타이틀 바 우측에 수직·수평 중앙 정렬된 `□`, `-`, `×` 원형 창 버튼을 그립니다."""
    btn_radius = 25 * scale
    btn_stroke = 4 * scale
    icon_stroke = 4 * scale
    btn_gap = 16 * scale
    right_margin = 42 * scale

    center_y = card_top + titlebar_h // 2
    close_cx = card_right - right_margin - btn_radius
    min_cx = close_cx - (btn_radius * 2 + btn_gap)
    max_cx = min_cx - (btn_radius * 2 + btn_gap)
    stroke_rgba = (*outline_color, 255)

    for cx in (max_cx, min_cx, close_cx):
        draw.ellipse(
            (cx - btn_radius, center_y - btn_radius, cx + btn_radius, center_y + btn_radius),
            outline=stroke_rgba,
            width=btn_stroke,
        )

    # 최대화 아이콘 (□)
    sq_half = 9 * scale
    draw.rounded_rectangle(
        (max_cx - sq_half, center_y - sq_half, max_cx + sq_half, center_y + sq_half),
        radius=2 * scale,
        outline=stroke_rgba,
        width=icon_stroke,
    )

    # 최소화 아이콘 (-)
    min_half = 10 * scale
    bar_half_h = icon_stroke // 2
    draw.rounded_rectangle(
        (
            min_cx - min_half,
            center_y - bar_half_h,
            min_cx + min_half,
            center_y + bar_half_h - 1,
        ),
        radius=bar_half_h,
        fill=stroke_rgba,
    )

    # 닫기 아이콘 (×)
    diag = 8 * scale
    cap_r = icon_stroke // 2 - 1
    draw.line(
        [(close_cx - diag, center_y - diag), (close_cx + diag, center_y + diag)],
        fill=stroke_rgba,
        width=icon_stroke,
    )
    draw.line(
        [(close_cx - diag, center_y + diag), (close_cx + diag, center_y - diag)],
        fill=stroke_rgba,
        width=icon_stroke,
    )
    for sx in (-diag, diag):
        for sy in (-diag, diag):
            px, py = close_cx + sx, center_y + sy
            draw.ellipse((px - cap_r, py - cap_r, px + cap_r, py + cap_r), fill=stroke_rgba)


def _draw_retro_window_card(
    canvas: Image.Image,
    theme: CategoryTheme,
    scale: int,
) -> tuple[Image.Image, tuple[int, int, int, int]]:
    """중앙 레트로 OS 창 카드(그림자·둥근 본체·클리핑 타이틀 바·창 버튼)를 그립니다."""
    width, height = canvas.size
    margin = 108 * scale
    card_left = margin
    card_top = margin
    card_right = width - margin
    card_bottom = height - margin
    radius = 36 * scale
    border_w = 5 * scale
    titlebar_h = 114 * scale
    divider_y = card_top + titlebar_h

    # 부드러운 외곽 그림자
    shadow_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    shadow_draw = ImageDraw.Draw(shadow_layer)
    shadow_offset_y = 10 * scale
    shadow_draw.rounded_rectangle(
        (card_left, card_top + shadow_offset_y, card_right, card_bottom + shadow_offset_y),
        radius=radius,
        fill=(25, 25, 30, 38),
    )
    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=18 * scale))
    canvas = Image.alpha_composite(canvas, shadow_layer)

    # 창 모서리 곡률에 정확히 클리핑된 흰색 본체 + 회색 타이틀 바
    card_mask = Image.new("L", (width, height), 0)
    mask_draw = ImageDraw.Draw(card_mask)
    mask_draw.rounded_rectangle(
        (card_left, card_top, card_right, card_bottom),
        radius=radius,
        fill=255,
    )

    card_interior = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    interior_draw = ImageDraw.Draw(card_interior)
    interior_draw.rectangle(
        (card_left, card_top, card_right, card_bottom),
        fill=(*theme.card_bg, 255),
    )
    interior_draw.rectangle(
        (card_left, card_top, card_right, divider_y),
        fill=(*theme.titlebar_bg, 255),
    )
    half_border = border_w // 2
    interior_draw.rectangle(
        (card_left, divider_y - half_border, card_right, divider_y + half_border - 1),
        fill=(*theme.outline_color, 255),
    )

    transparent = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    clipped_card = Image.composite(card_interior, transparent, card_mask)
    canvas = Image.alpha_composite(canvas, clipped_card)

    # 외곽선 및 타이틀 바 창 제어 버튼
    card_draw = ImageDraw.Draw(canvas)
    card_draw.rounded_rectangle(
        (card_left, card_top, card_right, card_bottom),
        radius=radius,
        outline=(*theme.outline_color, 255),
        width=border_w,
    )
    _draw_window_control_buttons(
        card_draw,
        card_right=card_right,
        card_top=card_top,
        titlebar_h=titlebar_h,
        outline_color=theme.outline_color,
        scale=scale,
    )

    body_bounds = (
        card_left + half_border,
        divider_y + half_border,
        card_right - half_border,
        card_bottom - half_border,
    )
    return canvas, body_bounds


def create_thumbnail(
    title: str,
    category: str = "guide",
    subtitle: str = "",
    output_path: Path | None = None,
    brand_text: str = DEFAULT_BRAND_TEXT,
) -> Path:
    """1200x1200 레트로 창 카드 썸네일을 생성해 PNG 파일로 저장합니다."""
    del subtitle, brand_text  # 하위 호환 인자 유지 (레퍼런스 카드에서는 미표시)

    theme = _resolve_theme(category)
    cleaned_title = " ".join((title or "").split())
    if not cleaned_title:
        cleaned_title = theme.badge_text

    scale = SUPERSAMPLE_SCALE
    hi_width = THUMBNAIL_WIDTH * scale
    hi_height = THUMBNAIL_HEIGHT * scale

    canvas = Image.new("RGBA", (hi_width, hi_height), (*theme.frame_bg, 255))
    canvas = _draw_dot_pattern(canvas, theme.dot_color, scale=scale)
    canvas, (body_left, body_top, body_right, body_bottom) = _draw_retro_window_card(
        canvas,
        theme,
        scale=scale,
    )

    draw = ImageDraw.Draw(canvas)
    body_center_x = (body_left + body_right) // 2
    body_height = body_bottom - body_top

    scaled_sizes = tuple(size * scale for size in TITLE_FONT_SIZES)
    title_font, title_lines, title_step = _fit_text_block(
        draw,
        cleaned_title,
        scaled_sizes,
        bold=True,
        max_width=780 * scale,
        max_lines=3,
        max_height=680 * scale,
        line_ratio=1.24,
    )

    _, first_top, _, _ = _measure_text(draw, title_lines[0], title_font)
    _, last_top, _, last_h = _measure_text(draw, title_lines[-1], title_font)
    last_bottom = (len(title_lines) - 1) * title_step + last_top + last_h
    ink_height = last_bottom - first_top
    block_start_y = body_top + (body_height - ink_height) // 2 - first_top

    title_rgba = (*theme.title_color, 255)
    for idx, line in enumerate(title_lines):
        x_off, _, line_w, _ = _measure_text(draw, line, title_font)
        draw_x = body_center_x - line_w // 2 - x_off
        draw_y = block_start_y + idx * title_step
        draw.text((draw_x, draw_y), line, font=title_font, fill=title_rgba)

    final_image = canvas.resize(
        (THUMBNAIL_WIDTH, THUMBNAIL_HEIGHT),
        resample=Image.Resampling.LANCZOS,
    )

    if output_path is None:
        slug = _build_safe_slug(cleaned_title)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        target_path = config.DEFAULT_OUTPUT_DIR / "thumbnails" / f"{slug}_{stamp}.png"
    else:
        target_path = Path(output_path)

    target_path.parent.mkdir(parents=True, exist_ok=True)
    final_image.convert("RGB").save(target_path, format="PNG", optimize=True)
    return target_path


def generate_signature(params: dict[str, Any], api_secret: str) -> str:
    """Cloudinary Upload API용 SHA-1 서명을 생성합니다."""
    filtered = [
        (key, value)
        for key, value in params.items()
        if value is not None and str(value) != ""
    ]
    sorted_items = sorted(filtered, key=lambda item: item[0])
    param_query = "&".join(f"{key}={value}" for key, value in sorted_items)
    string_to_sign = f"{param_query}{api_secret}"
    return hashlib.sha1(string_to_sign.encode("utf-8")).hexdigest()


def upload_to_cloudinary(
    image_path: Path,
    settings: config.Settings,
    public_id: str | None = None,
) -> dict[str, Any]:
    """생성된 썸네일 이미지를 Cloudinary에 서명 업로드합니다."""
    config.require_cloudinary_settings(settings)

    file_path = Path(image_path)
    if not file_path.is_file():
        raise FileNotFoundError(f"업로드할 이미지 파일이 존재하지 않습니다: {file_path}")

    timestamp = int(time.time())
    sign_params: dict[str, Any] = {"timestamp": timestamp}
    if settings.cloudinary_folder and settings.cloudinary_folder.strip():
        sign_params["folder"] = settings.cloudinary_folder.strip()
    if public_id is not None and public_id.strip():
        sign_params["public_id"] = public_id.strip()

    signature = generate_signature(sign_params, settings.cloudinary_api_secret)
    payload: dict[str, Any] = {
        **sign_params,
        "api_key": settings.cloudinary_api_key,
        "signature": signature,
    }
    upload_url = f"https://api.cloudinary.com/v1_1/{settings.cloudinary_cloud_name}/image/upload"

    try:
        with file_path.open("rb") as image_fp:
            response = requests.post(
                upload_url,
                data=payload,
                files={"file": (file_path.name, image_fp, "image/png")},
                timeout=30,
            )
    except requests.RequestException as exc:
        raise RuntimeError(f"Cloudinary API 요청 실패: {exc}") from exc

    try:
        result = response.json()
    except ValueError:
        result = None

    if isinstance(result, dict) and result.get("error"):
        error_info = result["error"]
        message = (
            error_info.get("message", str(error_info))
            if isinstance(error_info, dict)
            else str(error_info)
        )
        raise RuntimeError(f"Cloudinary 업로드 오류 (HTTP {response.status_code}): {message}")

    try:
        response.raise_for_status()
    except requests.HTTPError as exc:
        raise RuntimeError(
            f"Cloudinary HTTP 오류가 발생했습니다 (HTTP {response.status_code}): {exc}"
        ) from exc

    if not isinstance(result, dict) or not result.get("secure_url"):
        raise RuntimeError("Cloudinary 응답에서 secure_url을 확인할 수 없습니다.")

    return {
        "secure_url": result.get("secure_url"),
        "public_id": result.get("public_id"),
        "width": result.get("width"),
        "height": result.get("height"),
        "format": result.get("format"),
    }
