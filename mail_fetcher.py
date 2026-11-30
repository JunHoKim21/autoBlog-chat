"""네이버 메일 Stibee 주간 키워드 뉴스레터 수집 및 구조화 파서 모듈."""

from __future__ import annotations

import email
import email.header
import email.message
import email.utils
import hashlib
import imaplib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import config  # noqa: E402

CIRCLED_NUMBERS: dict[str, int] = {
    chr(0x2460 + idx): idx + 1 for idx in range(20)
}

EMOJI_PATTERN = (
    r"(?:[0-9#*]\uFE0F?\u20E3|"
    r"[\U0001F300-\U0001FAFF\u2600-\u27BF\u2300-\u23FF]"
    r"(?:[\uFE0F\U0001F3FB-\U0001F3FF]"
    r"|\u200D[\U0001F300-\U0001FAFF\u2600-\u27BF\u2300-\u23FF\uFE0F])*)"
)
EMOJI_RE = re.compile(EMOJI_PATTERN)

CIRCLED_LINE_RE = re.compile(
    rf"^(?:(?P<emoji>{EMOJI_PATTERN})\s*)?"
    r"(?P<circled>[①-⑳])\s*"
    r"(?P<rest>.+?)\s*$"
)

STIBEE_URL_RE = re.compile(
    r"https?://(?:event\.stibee\.com|stib\.ee)[^\s\"'<>)\]]+",
    re.IGNORECASE,
)

MAJOR_SECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "weekly_summary",
        re.compile(
            r"^(?:📊\s*이번\s*주\s*핵심\s*포인트(?:\s*(?:\([^)]*\)|[-–—|·].*))?|"
            r"이번\s*주\s*핵심\s*포인트(?:\s*\([^)]*\))?)$"
        ),
    ),
    (
        "execution_strategy",
        re.compile(
            r"^(?:🚀\s*실행\s*전략\s*정리(?:\s*(?:\([^)]*\)|[-–—|·].*))?|"
            r"실행\s*전략\s*정리(?:\s*\([^)]*\))?)$"
        ),
    ),
    (
        "next_preview",
        re.compile(
            r"^(?:📅\s*다음(?:\s*주)?\s*키워드\s*미리보기(?:\s*(?:\([^)]*\)|[-–—|·].*))?|"
            r"다음(?:\s*주)?\s*키워드\s*미리보기(?:\s*\([^)]*\))?)$"
        ),
    ),
]

SUBSECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "operation_points",
        re.compile(r"^(?:✅\s*)?운영\s*포인트(?:\s*[:：\-–—|]\s*(?P<inline>.*))?$"),
    ),
    (
        "title_examples",
        re.compile(r"^(?:✍\uFE0F?\s*)?제목\s*예시(?:\s*[:：\-–—|]\s*(?P<inline>.*))?$"),
    ),
    (
        "body_structure",
        re.compile(r"^(?:🧩\s*)?본문\s*구성(?:\s*[:：\-–—|]\s*(?P<inline>.*))?$"),
    ),
    (
        "cta_phrases",
        re.compile(
            r"^(?:👉\s*)?CTA\s*(?:문구|예시|추천)(?:\s*[:：\-–—|]\s*(?P<inline>.*))?$",
            re.IGNORECASE,
        ),
    ),
    (
        "longtail_keywords",
        re.compile(
            r"^(?:🔍\s*)?(?:추천\s*)?롱테일\s*키워드(?:\s*[:：\-–—|]\s*(?P<inline>.*))?$"
        ),
    ),
    (
        "publish_points",
        re.compile(r"^(?:📌\s*)?발행\s*포인트(?:\s*[:：\-–—|]\s*(?P<inline>.*))?$"),
    ),
]

FOOTER_MARKERS = (
    "수신거부",
    "수신 거부",
    "구독 해지",
    "구독해지",
    "구독취소",
    "구독 취소",
    "unsubscribe",
    "powered by stibee",
    "본 메일은 발신전용",
    "본 메일은 정보통신망",
)

WEBVIEW_POSITIVE_HINTS = ("웹", "보기", "브라우저", "열기", "안 보", "web", "view", "browser")
WEBVIEW_NEGATIVE_HINTS = ("수신거부", "수신 거부", "구독", "unsubscribe")

CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "person": (
        "젠슨황",
        "젠슨 황",
        "인물",
        "프로필",
        "ceo",
        "대표",
        "회장",
        "창업자",
        "경력",
        "학력",
        "발언",
        "공식 발표",
        "행보",
        "타임라인",
        "팩트체크",
        "루머",
        "키노트",
        "방한",
        "감독",
        "선수",
        "배우",
        "가수",
        "엔비디아",
    ),
    "travel": (
        "여행",
        "항공",
        "항공권",
        "공항",
        "리무진",
        "패스",
        "주유패스",
        "숙소",
        "호텔",
        "입국",
        "출국",
        "여권",
        "비자",
        "환전",
        "로밍",
        "유심",
        "esim",
        "투어",
        "오사카",
        "도쿄",
        "일본",
        "제주",
        "트립닷컴",
        "비짓재팬",
        "면세",
        "노선",
    ),
    "compare": (
        "선물",
        "추천",
        "할인",
        "할인코드",
        "쿠폰",
        "프로모션",
        "예산",
        "비교",
        "가격",
        "비용",
        "가성비",
        "혜택",
        "장단점",
        "최저가",
        "선택",
        "고르기",
        "전달",
        "기프티콘",
    ),
    "guide": (
        "준비",
        "재료",
        "김장",
        "절임배추",
        "생배추",
        "수량",
        "환산",
        "체크리스트",
        "방법",
        "절차",
        "등록",
        "신청",
        "발급",
        "가이드",
        "보관",
        "기준",
        "연말정산",
        "유의사항",
        "주의사항",
    ),
}

CATEGORY_EMOJIS: dict[str, tuple[str, ...]] = {
    "person": ("👤", "🧑", "🎤", "🏛"),
    "travel": ("✈", "🛂", "🧳", "🗺", "🚅"),
    "compare": ("🎁", "🏷", "💳", "💸", "🛍"),
    "guide": ("🥬", "📋", "📝", "🗓", "🧺"),
}

CHARSET_FALLBACKS = ("utf-8", "cp949", "euc-kr")
BLOCK_TAGS = (
    "p",
    "div",
    "li",
    "tr",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "blockquote",
    "pre",
    "hr",
    "section",
    "article",
    "header",
    "footer",
)


def _normalize_text(text: str, strip_leading_spaces: bool = False) -> str:
    """줄바꿈과 보이지 않는 특수 공백 문자를 정규화합니다."""
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = cleaned.replace("\xa0", " ")
    cleaned = re.sub(r"[\u200b\u200c\ufeff]", "", cleaned)
    if strip_leading_spaces:
        lines = [line.strip() for line in cleaned.split("\n")]
    else:
        lines = [re.sub(r"[ \t]+$", "", line) for line in cleaned.split("\n")]
    normalized = "\n".join(lines)
    normalized = re.sub(r"\n{3,}", "\n\n", normalized)
    return normalized.strip()


def _html_to_text(raw_html: str) -> str:
    """HTML 본문에서 줄바꿈 구조를 보존해 평문 텍스트를 추출합니다."""
    if not raw_html or not raw_html.strip():
        return ""
    try:
        soup = BeautifulSoup(raw_html, "lxml")
    except Exception:
        soup = BeautifulSoup(raw_html, "html.parser")

    for tag in soup(["script", "style", "head", "title", "noscript"]):
        tag.decompose()

    for br in soup.find_all("br"):
        br.replace_with("\n")

    for cell in soup.find_all(["td", "th"]):
        cell.append(" ")

    for block in soup.find_all(BLOCK_TAGS):
        block.insert_before("\n")
        block.append("\n")

    return _normalize_text(soup.get_text(), strip_leading_spaces=True)


def _strip_md_decorators(line: str) -> str:
    """헤딩 판별을 위해 줄 앞뒤의 마크다운 장식 기호를 제거합니다."""
    cleaned = line.strip()
    cleaned = re.sub(r"^#{1,6}\s*", "", cleaned)
    cleaned = re.sub(r"^(?:[*_]{2}|`)(.+?)(?:[*_]{2}|`)$", r"\1", cleaned)
    return cleaned.strip()


def _trim_decorative_lines(lines: list[str]) -> list[str]:
    """섹션 앞뒤의 빈 줄과 구분선만 남은 줄을 제거합니다."""
    sep_re = re.compile(r"^[-_=─━•·*\s]{3,}$")
    start = 0
    end = len(lines)
    while start < end and (not lines[start].strip() or sep_re.match(lines[start].strip())):
        start += 1
    while end > start and (not lines[end - 1].strip() or sep_re.match(lines[end - 1].strip())):
        end -= 1
    return lines[start:end]


def _extract_webview_url(raw_text: str, raw_html: str) -> str:
    """텍스트 또는 HTML 링크에서 Stibee 상단 웹뷰 URL을 추출합니다."""
    anchor_candidates: list[tuple[str, str]] = []
    if raw_html and raw_html.strip():
        try:
            soup = BeautifulSoup(raw_html, "lxml")
        except Exception:
            soup = BeautifulSoup(raw_html, "html.parser")
        for anchor in soup.find_all("a", href=True):
            href = str(anchor["href"]).strip().rstrip(".,)>]\"'")
            if not STIBEE_URL_RE.match(href):
                continue
            anchor_text = anchor.get_text(" ", strip=True).lower()
            if any(neg in anchor_text for neg in WEBVIEW_NEGATIVE_HINTS):
                continue
            anchor_candidates.append((href, anchor_text))
            if any(pos in anchor_text for pos in WEBVIEW_POSITIVE_HINTS):
                return href

    if raw_text:
        head_area = raw_text.split("이번 주 핵심 포인트", 1)[0]
        match = STIBEE_URL_RE.search(head_area)
        if match:
            return match.group(0).rstrip(".,)>]\"'")

    if anchor_candidates:
        return anchor_candidates[0][0]

    for source in (raw_text, raw_html):
        if not source:
            continue
        match = STIBEE_URL_RE.search(source)
        if match:
            return match.group(0).rstrip(".,)>]\"'")
    return ""


def _strip_footer_lines(lines: list[str]) -> list[str]:
    """뉴스레터 말미의 Stibee 수신거부·저작권 푸터를 잘라냅니다."""
    for idx, line in enumerate(lines):
        lowered = line.strip().lower()
        if any(marker in lowered for marker in FOOTER_MARKERS):
            return _trim_decorative_lines(lines[:idx])
    return _trim_decorative_lines(lines)


def _split_major_sections(text: str) -> dict[str, list[str]]:
    """전체 평문을 주요 섹션 경계 기준으로 먼저 분할합니다."""
    lines = text.split("\n")
    markers: list[tuple[int, str]] = []
    seen_sections: set[str] = set()

    for idx, line in enumerate(lines):
        cleaned = _strip_md_decorators(line)
        if not cleaned:
            continue
        for section_name, pattern in MAJOR_SECTION_PATTERNS:
            if section_name in seen_sections:
                continue
            if pattern.match(cleaned):
                markers.append((idx, section_name))
                seen_sections.add(section_name)
                break

    markers.sort(key=lambda item: item[0])
    if not markers:
        return {
            "summary_and_main": lines,
            "execution_strategy": [],
            "next_preview": [],
        }

    section_slices: dict[str, list[str]] = {
        "summary_and_main": [],
        "execution_strategy": [],
        "next_preview": [],
    }
    first_idx, first_name = markers[0]
    if first_name != "weekly_summary":
        section_slices["summary_and_main"] = lines[:first_idx]

    for pos, (marker_idx, name) in enumerate(markers):
        next_idx = markers[pos + 1][0] if pos + 1 < len(markers) else len(lines)
        body_lines = lines[marker_idx + 1 : next_idx]
        if name == "weekly_summary":
            section_slices["summary_and_main"] = body_lines
        else:
            section_slices[name] = body_lines

    if section_slices["next_preview"]:
        section_slices["next_preview"] = _strip_footer_lines(section_slices["next_preview"])
    elif section_slices["execution_strategy"]:
        section_slices["execution_strategy"] = _strip_footer_lines(
            section_slices["execution_strategy"]
        )

    return section_slices


def _match_circled_heading(line: str) -> tuple[int, str, str] | None:
    """줄이 원숫자(`①`, `②`...) 헤딩 형태면 `(index, emoji, rest)`를 반환합니다."""
    cleaned = _strip_md_decorators(line)
    if not cleaned:
        return None
    match = CIRCLED_LINE_RE.match(cleaned)
    if not match:
        return None

    circled = match.group("circled")
    index = CIRCLED_NUMBERS[circled]
    emoji = (match.group("emoji") or "").strip()
    rest = match.group("rest").strip()

    if not emoji:
        trailing_emoji = re.match(rf"^({EMOJI_PATTERN})\s+(.+)$", rest)
        if trailing_emoji:
            emoji = trailing_emoji.group(1).strip()
            rest = trailing_emoji.group(2).strip()

    rest = re.sub(r"^[:：\-–—|]\s*", "", rest).strip()
    if not rest:
        return None
    return index, emoji, rest


def _match_subsection(line: str) -> tuple[str, str] | None:
    """줄이 키워드 하위 섹션 헤더이면 `(section_key, inline_text)`를 반환합니다."""
    cleaned = _strip_md_decorators(line)
    if not cleaned:
        return None
    for key, pattern in SUBSECTION_PATTERNS:
        match = pattern.match(cleaned)
        if match:
            inline = (match.groupdict().get("inline") or "").strip()
            return key, inline
    return None


def _has_subsection_ahead(lines: list[str], start: int, end: int) -> bool:
    """지정 구간 내에 하위 섹션(`✅`, `✍`, `🧩`, `👉`, `🔍`, `📌`)이 있는지 확인합니다."""
    for idx in range(start, end):
        if _match_subsection(lines[idx]) is not None:
            return True
    return False


def _select_main_keyword_headers(lines: list[str]) -> list[tuple[int, int, str, str]]:
    """메인 구역에서 실제 메인 키워드 헤더 라인만 선별합니다."""
    raw_candidates: list[tuple[int, int, str, str]] = []
    for idx, line in enumerate(lines):
        parsed_head = _match_circled_heading(line)
        if parsed_head is not None:
            index, emoji, title = parsed_head
            raw_candidates.append((idx, index, emoji, title))

    if not raw_candidates:
        return []

    selected: list[tuple[int, int, str, str]] = []
    current_sub: str | None = None
    cand_pos = 0

    for idx, line in enumerate(lines):
        sub = _match_subsection(line)
        if sub is not None and selected:
            current_sub = sub[0]
            continue

        if cand_pos < len(raw_candidates) and raw_candidates[cand_pos][0] == idx:
            _, num, emoji, title = raw_candidates[cand_pos]
            next_cand_idx = (
                raw_candidates[cand_pos + 1][0]
                if cand_pos + 1 < len(raw_candidates)
                else len(lines)
            )
            if not selected:
                better_first_later = (
                    not emoji
                    and not _has_subsection_ahead(lines, idx + 1, next_cand_idx)
                    and any(
                        c_num == 1 and bool(c_emoji)
                        for _, c_num, c_emoji, _ in raw_candidates[cand_pos + 1 :]
                    )
                )
                if not better_first_later:
                    selected.append((idx, num, emoji, title))
                    current_sub = None
            elif num > selected[-1][1]:
                same_num_later = any(
                    c_num == num and bool(c_emoji)
                    for _, c_num, c_emoji, _ in raw_candidates[cand_pos + 1 :]
                )
                looks_nested = (
                    not emoji
                    and current_sub is not None
                    and (
                        same_num_later
                        or not _has_subsection_ahead(lines, idx + 1, next_cand_idx)
                    )
                )
                if not looks_nested:
                    selected.append((idx, num, emoji, title))
                    current_sub = None
            cand_pos += 1

    return selected


def _parse_list_lines(lines: list[str]) -> list[str]:
    """불릿/번호 목록 라인에서 접두 기호를 제거한 문자열 리스트를 반환합니다."""
    bullet_re = re.compile(r"^(?:[-*•·▪▸▶]|(?:\d{1,2})[.)])\s*")
    items: list[str] = []
    for raw in lines:
        stripped = raw.strip()
        if not stripped:
            continue
        cleaned = bullet_re.sub("", stripped).strip()
        if cleaned:
            items.append(cleaned)
    return items


def _parse_keyword_list(lines: list[str]) -> list[str]:
    """롱테일 키워드 라인(줄바꿈 또는 쉼표 구분)을 중복 제거된 리스트로 변환합니다."""
    items: list[str] = []
    seen: set[str] = set()
    for entry in _parse_list_lines(lines):
        parts = [part.strip() for part in entry.split(",")] if "," in entry else [entry]
        for part in parts:
            cleaned = part.strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                items.append(cleaned)
    return items


def infer_category_hint(keyword: str, emoji: str = "", raw_section: str = "") -> str:
    """키워드·이모지·본문 단서를 바탕으로 블로그 카테고리(`guide`/`compare`/`person`/`travel`)를 추론합니다."""
    scores: dict[str, int] = {"person": 0, "travel": 0, "compare": 0, "guide": 0}
    kw_lower = keyword.lower()
    body_lower = raw_section.lower()

    for category, tokens in CATEGORY_KEYWORDS.items():
        for token in tokens:
            if token in kw_lower:
                scores[category] += 3
            elif token in body_lower:
                scores[category] += 1

    if emoji:
        for category, emojis in CATEGORY_EMOJIS.items():
            if any(em in emoji for em in emojis):
                scores[category] += 2

    best_category = "guide"
    best_score = 0
    for category in ("person", "travel", "compare", "guide"):
        if scores[category] > best_score:
            best_category = category
            best_score = scores[category]
    return best_category


def _parse_main_keyword_block(
    index: int, emoji: str, keyword: str, block_lines: list[str]
) -> dict[str, Any]:
    """단일 메인 키워드 블록의 하위 섹션들을 구조화합니다."""
    raw_section = "\n".join(_trim_decorative_lines(block_lines)).strip()
    buckets: dict[str, list[str]] = {
        "operation_points": [],
        "title_examples": [],
        "body_structure": [],
        "cta_phrases": [],
        "longtail_keywords": [],
        "publish_points": [],
    }
    current_key: str | None = None

    for line in block_lines[1:]:
        sub_match = _match_subsection(line)
        if sub_match is not None:
            current_key, inline = sub_match
            if inline:
                buckets[current_key].append(inline)
            continue
        if current_key is not None:
            buckets[current_key].append(line)

    sections: dict[str, Any] = {
        "operation_points": "\n".join(_trim_decorative_lines(buckets["operation_points"])).strip(),
        "title_examples": _parse_list_lines(buckets["title_examples"]),
        "body_structure": "\n".join(_trim_decorative_lines(buckets["body_structure"])).strip(),
        "cta_phrases": _parse_list_lines(buckets["cta_phrases"]),
        "longtail_keywords": _parse_keyword_list(buckets["longtail_keywords"]),
        "publish_points": "\n".join(_trim_decorative_lines(buckets["publish_points"])).strip(),
    }

    return {
        "index": index,
        "emoji": emoji,
        "keyword": keyword,
        "category_hint": infer_category_hint(keyword, emoji, raw_section),
        "raw_section": raw_section,
        "sections": sections,
    }


def _parse_next_preview(lines: list[str]) -> list[dict[str, Any]]:
    """`📅 다음 키워드 미리보기` 구역 내부의 `①`, `②` 항목 리스트를 파싱합니다."""
    if not lines:
        return []

    headers: list[tuple[int, int, str, str]] = []
    for idx, line in enumerate(lines):
        parsed = _match_circled_heading(line)
        if parsed is None:
            continue
        num, emoji, rest = parsed
        if not headers or num > headers[-1][1]:
            headers.append((idx, num, emoji, rest))

    items: list[dict[str, Any]] = []
    for pos, (start_idx, num, emoji, rest) in enumerate(headers):
        end_idx = headers[pos + 1][0] if pos + 1 < len(headers) else len(lines)
        inline_summary = ""
        keyword = rest

        sep_match = re.match(r"^(.+?)\s*(?:[:：]|[-–—]{1,2}|\|)\s+(.+)$", rest)
        if sep_match:
            keyword = sep_match.group(1).strip()
            inline_summary = sep_match.group(2).strip()

        summary_lines = _trim_decorative_lines(lines[start_idx + 1 : end_idx])
        if inline_summary:
            summary_lines = [inline_summary, *summary_lines]

        items.append(
            {
                "index": num,
                "emoji": emoji,
                "keyword": keyword,
                "summary": "\n".join(summary_lines).strip(),
            }
        )
    return items


def parse_newsletter_content(
    raw_text: str,
    raw_html: str = "",
    subject: str = "",
    received_at: str = "",
    message_id: str = "",
) -> dict[str, Any]:
    """Stibee 주간 키워드 뉴스레터 본문을 구조화된 딕셔너리로 파싱합니다."""
    text = _normalize_text(raw_text or "")
    if not text and raw_html:
        text = _html_to_text(raw_html)

    webview_url = _extract_webview_url(text, raw_html)
    major_sections = _split_major_sections(text)

    summary_and_main_lines = major_sections["summary_and_main"]
    kw_headers = _select_main_keyword_headers(summary_and_main_lines)

    if kw_headers:
        summary_lines = _trim_decorative_lines(summary_and_main_lines[: kw_headers[0][0]])
    else:
        summary_lines = _trim_decorative_lines(summary_and_main_lines)
    weekly_summary = "\n".join(summary_lines).strip()

    main_keywords: list[dict[str, Any]] = []
    for pos, (start_idx, num, emoji, keyword) in enumerate(kw_headers):
        end_idx = (
            kw_headers[pos + 1][0]
            if pos + 1 < len(kw_headers)
            else len(summary_and_main_lines)
        )
        block_lines = summary_and_main_lines[start_idx:end_idx]
        main_keywords.append(_parse_main_keyword_block(num, emoji, keyword, block_lines))

    execution_strategy = "\n".join(
        _trim_decorative_lines(major_sections["execution_strategy"])
    ).strip()
    next_preview = _parse_next_preview(major_sections["next_preview"])

    return {
        "subject": subject.strip(),
        "received_at": received_at.strip(),
        "message_id": message_id.strip(),
        "webview_url": webview_url,
        "weekly_summary": weekly_summary,
        "main_keywords": main_keywords,
        "execution_strategy": execution_strategy,
        "next_preview": next_preview,
    }


def render_brief_markdown(parsed: dict[str, Any]) -> str:
    """파싱된 뉴스레터 딕셔너리를 읽기 쉬운 Markdown 브리프로 렌더링합니다."""
    lines: list[str] = []
    title = parsed.get("subject") or "주간 키워드 뉴스레터 브리프"
    lines.append(f"# {title}")
    lines.append("")

    meta_items = [
        ("수신 시각", parsed.get("received_at", "")),
        ("Message-ID", parsed.get("message_id", "")),
        ("웹뷰 URL", parsed.get("webview_url", "")),
    ]
    has_meta = False
    for label, value in meta_items:
        if value:
            lines.append(f"- **{label}**: {value}")
            has_meta = True
    if has_meta:
        lines.append("")

    weekly_summary = parsed.get("weekly_summary", "")
    if weekly_summary:
        lines.extend(["## 📊 이번 주 핵심 포인트", "", weekly_summary, ""])

    main_keywords = parsed.get("main_keywords", [])
    if main_keywords:
        lines.extend(["## 🔑 이번 주 메인 키워드", ""])
        for item in main_keywords:
            prefix = f"{item['emoji']} " if item.get("emoji") else ""
            cat = item.get("category_hint", "guide")
            lines.append(f"### {prefix}{item['index']}. {item['keyword']} (`{cat}`)")
            lines.append("")

            sections = item.get("sections", {})
            has_sub = False
            if sections.get("operation_points"):
                lines.extend(["#### ✅ 운영 포인트", sections["operation_points"], ""])
                has_sub = True
            if sections.get("title_examples"):
                lines.append("#### ✍ 제목 예시")
                lines.extend(f"- {t}" for t in sections["title_examples"])
                lines.append("")
                has_sub = True
            if sections.get("body_structure"):
                lines.extend(["#### 🧩 본문 구성", sections["body_structure"], ""])
                has_sub = True
            if sections.get("cta_phrases"):
                lines.append("#### 👉 CTA 문구")
                lines.extend(f"- {cta}" for cta in sections["cta_phrases"])
                lines.append("")
                has_sub = True
            if sections.get("longtail_keywords"):
                lines.append("#### 🔍 추천 롱테일 키워드")
                lines.extend(f"- {kw}" for kw in sections["longtail_keywords"])
                lines.append("")
                has_sub = True
            if sections.get("publish_points"):
                lines.extend(["#### 📌 발행 포인트", sections["publish_points"], ""])
                has_sub = True

            if not has_sub and item.get("raw_section"):
                lines.extend([item["raw_section"], ""])

    execution_strategy = parsed.get("execution_strategy", "")
    if execution_strategy:
        lines.extend(["## 🚀 실행 전략 정리", "", execution_strategy, ""])

    next_preview = parsed.get("next_preview", [])
    if next_preview:
        lines.extend(["## 📅 다음 키워드 미리보기", ""])
        for preview in next_preview:
            prefix = f"{preview['emoji']} " if preview.get("emoji") else ""
            summary = preview.get("summary", "")
            if summary:
                lines.append(f"- **{prefix}{preview['index']}. {preview['keyword']}**: {summary}")
            else:
                lines.append(f"- **{prefix}{preview['index']}. {preview['keyword']}**")
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def make_dedupe_key(
    message_id: str = "", subject: str = "", received_at: str = ""
) -> str:
    """Message-ID 우선(없으면 `subject + received_at` 해시)으로 중복 방지 키를 생성합니다."""
    cleaned_id = (message_id or "").strip()
    if cleaned_id:
        return cleaned_id
    payload = f"{(subject or '').strip()}\n{(received_at or '').strip()}".encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()
    return f"hash:{digest}"


def _resolve_history_file(state_dir: Path | str) -> Path:
    """`state_dir` 또는 파일 경로에서 `history.json` 경로를 확정합니다."""
    path = Path(state_dir)
    if path.name.endswith(".json"):
        return path
    return path / "history.json"


def load_history(state_dir: Path | str) -> dict[str, Any]:
    """`state_dir / history.json`에서 처리 완료 메일 이력을 조회합니다."""
    history_file = _resolve_history_file(state_dir)
    if not history_file.is_file():
        return {}
    raw = history_file.read_text(encoding="utf-8").strip()
    if not raw:
        return {}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError(f"history.json 형식이 올바른 dict가 아닙니다: {history_file}")
    return data


def save_history(state_dir: Path | str, history: dict[str, Any]) -> Path:
    """처리 완료 메일 이력을 `state_dir / history.json`에 저장합니다."""
    history_file = _resolve_history_file(state_dir)
    history_file.parent.mkdir(parents=True, exist_ok=True)
    history_file.write_text(
        json.dumps(history, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return history_file


def _decode_bytes(raw_bytes: bytes, declared_charset: str | None = None) -> str:
    """선언된 인코딩과 `utf-8`, `cp949`, `euc-kr` 순으로 바이트를 디코딩합니다."""
    candidates: list[str] = []
    if declared_charset:
        cleaned = declared_charset.strip().lower()
        if cleaned in ("ks_c_5601-1987", "x-windows-949"):
            cleaned = "cp949"
        candidates.append(cleaned)
    for fallback in CHARSET_FALLBACKS:
        if fallback not in candidates:
            candidates.append(fallback)

    for charset in candidates:
        try:
            return raw_bytes.decode(charset)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw_bytes.decode("utf-8", errors="replace")


def _decode_mime_header(value: str | None) -> str:
    """MIME 인코딩된 메일 헤더 값을 디코딩해 단일 문자열로 반환합니다."""
    if not value:
        return ""
    parts: list[str] = []
    for chunk, charset in email.header.decode_header(str(value)):
        if isinstance(chunk, bytes):
            parts.append(_decode_bytes(chunk, charset))
        else:
            parts.append(str(chunk))
    return "".join(parts).strip()


def _parse_email_date(raw_date: str) -> str:
    """RFC 2822 Date 헤더를 ISO-8601 문자열로 변환합니다."""
    if not raw_date:
        return ""
    try:
        dt = email.utils.parsedate_to_datetime(raw_date)
    except (TypeError, ValueError):
        return raw_date
    if dt is None:
        return raw_date
    return dt.isoformat()


def _extract_email_bodies(msg: email.message.Message) -> tuple[str, str]:
    """MIME 메시지에서 `text/plain`과 `text/html` 본문을 각각 추출합니다."""
    plain_parts: list[str] = []
    html_parts: list[str] = []

    parts = msg.walk() if msg.is_multipart() else [msg]
    for part in parts:
        if part.is_multipart():
            continue
        disposition = str(part.get("Content-Disposition") or "").lower()
        if disposition.startswith("attachment"):
            continue
        content_type = part.get_content_type().lower()
        if content_type not in ("text/plain", "text/html"):
            continue

        payload = part.get_payload(decode=True)
        if isinstance(payload, bytes):
            decoded = _decode_bytes(payload, part.get_content_charset())
        else:
            decoded = str(part.get_payload() or "")

        if content_type == "text/plain":
            plain_parts.append(decoded)
        else:
            html_parts.append(decoded)

    return "\n".join(plain_parts).strip(), "\n".join(html_parts).strip()


def _matches_filters(
    from_header: str,
    subject: str,
    raw_text: str,
    raw_html: str,
    sender_filter: str,
    subject_filter: str,
) -> bool:
    """발신자/제목 필터 또는 기본 Stibee 뉴스레터 매칭 조건을 검사합니다."""
    if sender_filter and sender_filter.lower() not in from_header.lower():
        return False
    if subject_filter and subject_filter.lower() not in subject.lower():
        return False
    if sender_filter or subject_filter:
        return True

    if "stibee" in from_header.lower():
        return True

    combined = f"{raw_text}\n{raw_html}"
    if "이번 주 핵심 포인트" in combined or "event.stibee.com" in combined.lower():
        return True
    if raw_html and "이번 주 핵심 포인트" in _html_to_text(raw_html):
        return True
    return False


def _extract_fetch_payload(msg_data: Any) -> bytes | None:
    """`IMAP4.uid('fetch', ...)` 응답에서 원문 RFC822 바이트를 꺼냅니다."""
    if not msg_data:
        return None
    for item in msg_data:
        if isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], (bytes, bytearray)):
            return bytes(item[1])
    return None


def _build_brief_stem(subject: str, received_at: str, dedupe_key: str) -> str:
    """저장할 브리프 파일명(확장자 제외)을 생성합니다."""
    date_prefix = datetime.now().strftime("%Y%m%d_%H%M%S")
    if received_at:
        try:
            dt = datetime.fromisoformat(received_at)
            date_prefix = dt.strftime("%Y%m%d_%H%M%S")
        except ValueError:
            pass

    slug = re.sub(r"[\\/:*?\"<>|\s]+", "-", subject).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)[:50].strip("-")
    if not slug:
        slug = "newsletter-brief"

    short_hash = hashlib.sha256(dedupe_key.encode("utf-8")).hexdigest()[:8]
    return f"{date_prefix}_{slug}_{short_hash}"


def fetch_newsletters(
    settings: config.Settings,
    limit: int = 5,
    sender_filter: str = "",
    subject_filter: str = "",
    include_seen: bool = False,
    scan_window: int = 40,
) -> list[dict[str, Any]]:
    """네이버 IMAP에서 Stibee 뉴스레터를 조회·파싱해 JSON/Markdown 브리프로 저장합니다."""
    config.require_imap_settings(settings)
    config.ensure_directories(settings)

    if limit <= 0 or scan_window <= 0:
        return []

    effective_sender = (sender_filter or settings.newsletter_sender or "").strip()
    effective_subject = (subject_filter or settings.newsletter_subject_keyword or "").strip()

    history = load_history(settings.state_dir)
    briefs_dir = settings.output_dir / "briefs"
    results: list[dict[str, Any]] = []
    history_dirty = False

    imap = imaplib.IMAP4_SSL(settings.imap_host, settings.imap_port)
    try:
        login_status, login_data = imap.login(
            settings.naver_username, settings.naver_app_password
        )
        if login_status != "OK":
            raise RuntimeError(f"네이버 IMAP 로그인 실패: {login_status} {login_data}")

        select_status, select_data = imap.select(settings.imap_mailbox, readonly=True)
        if select_status != "OK":
            raise RuntimeError(
                f"메일함 선택 실패 ({settings.imap_mailbox}): {select_status} {select_data}"
            )

        search_status, search_data = imap.uid("search", None, "ALL")
        if search_status != "OK":
            raise RuntimeError(f"메일 UID 검색 실패: {search_status} {search_data}")

        raw_uid_bytes = b" ".join(
            chunk
            for chunk in (search_data or [])
            if isinstance(chunk, (bytes, bytearray))
        )
        all_uids = raw_uid_bytes.split()
        recent_uids = all_uids[-scan_window:][::-1]

        for uid_bytes in recent_uids:
            if len(results) >= limit:
                break

            uid_str = uid_bytes.decode("ascii", errors="replace")
            fetch_status, msg_data = imap.uid("fetch", uid_str, "(BODY.PEEK[])")
            if fetch_status != "OK":
                continue

            raw_email = _extract_fetch_payload(msg_data)
            if not raw_email:
                continue

            msg = email.message_from_bytes(raw_email)
            subject = _decode_mime_header(msg.get("Subject"))
            from_header = _decode_mime_header(msg.get("From"))
            received_at = _parse_email_date(_decode_mime_header(msg.get("Date")))
            message_id = _decode_mime_header(msg.get("Message-ID"))

            raw_text, raw_html = _extract_email_bodies(msg)
            if not _matches_filters(
                from_header=from_header,
                subject=subject,
                raw_text=raw_text,
                raw_html=raw_html,
                sender_filter=effective_sender,
                subject_filter=effective_subject,
            ):
                continue

            dedupe_key = make_dedupe_key(
                message_id=message_id,
                subject=subject,
                received_at=received_at,
            )
            if not include_seen and dedupe_key in history:
                continue

            parse_text = raw_text
            if (
                raw_html
                and parse_text
                and "이번 주 핵심 포인트" not in parse_text
                and "①" not in parse_text
                and "이번 주 핵심 포인트" in _html_to_text(raw_html)
            ):
                parse_text = ""

            parsed = parse_newsletter_content(
                raw_text=parse_text,
                raw_html=raw_html,
                subject=subject,
                received_at=received_at,
                message_id=message_id,
            )
            markdown_text = render_brief_markdown(parsed)

            stem = _build_brief_stem(subject, received_at, dedupe_key)
            json_path = briefs_dir / f"{stem}.json"
            markdown_path = briefs_dir / f"{stem}.md"

            json_path.write_text(
                json.dumps(parsed, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            markdown_path.write_text(markdown_text, encoding="utf-8")

            history[dedupe_key] = {
                "message_id": message_id,
                "subject": subject,
                "sender": from_header,
                "received_at": received_at,
                "processed_at": datetime.now(timezone.utc).isoformat(),
                "json_path": str(json_path),
                "markdown_path": str(markdown_path),
            }
            history_dirty = True

            results.append(
                {
                    "uid": uid_str,
                    "dedupe_key": dedupe_key,
                    "sender": from_header,
                    "subject": subject,
                    "received_at": received_at,
                    "message_id": message_id,
                    "json_path": json_path,
                    "markdown_path": markdown_path,
                    "parsed": parsed,
                }
            )
    finally:
        if history_dirty:
            save_history(settings.state_dir, history)
        try:
            imap.logout()
        except Exception:
            pass

    return results
