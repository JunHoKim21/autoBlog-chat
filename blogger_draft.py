"""Google Blogger 비공개 초안(isDraft=True) 전용 HTML 조립 및 업로드 모듈."""

from __future__ import annotations

import copy
import html
import json
import pickle
import re
import sys
from pathlib import Path
from typing import Any

from google.auth.transport.requests import Request
from googleapiclient.discovery import build

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import config

_BODY_WRAPPER_STYLE = (
    "max-width: 100%; "
    "box-sizing: border-box; "
    "font-family: 'Apple SD Gothic Neo', 'Noto Sans KR', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; "
    "line-height: 1.75; "
    "font-size: 16px; "
    "color: #1f2937; "
    "word-break: keep-all; "
    "overflow-wrap: break-word;"
)
_FIGURE_STYLE = "margin: 0 0 24px 0; text-align: center;"
_THUMBNAIL_IMG_STYLE = (
    "display: block; "
    "width: 100%; "
    "max-width: 400px; "
    "margin: 0 auto; "
    "height: auto; "
    "border-radius: 14px;"
)
_SCRIPT_CLOSE_PATTERN = re.compile(r"</(script)", re.IGNORECASE)
_JSON_LD_SCRIPT_PATTERN = re.compile(
    r'(<script\b(?:[^>]*\s)?type\s*=\s*["\']application/ld\+json["\'][^>]*>)(.*?)(</script\s*>)',
    re.IGNORECASE | re.DOTALL,
)
_TARGET_SCHEMA_TYPES = frozenset({"BlogPosting", "Article"})


def get_blogger_service(token_file: Path = config.TOKEN_FILE) -> Any:
    """저장된 OAuth 토큰을 로드(필요 시 갱신)해 Blogger v3 API 클라이언트를 반환합니다."""
    token_path = Path(token_file)
    if not token_path.is_file():
        raise FileNotFoundError(
            f"Blogger OAuth 토큰 파일을 찾을 수 없습니다: {token_path}. "
            "먼저 blogger-publisher의 auth_and_setup.py를 실행해 OAuth 인증을 완료해주세요."
        )

    with token_path.open("rb") as token_in:
        creds = pickle.load(token_in)

    if not creds or not getattr(creds, "valid", False):
        if creds and getattr(creds, "expired", False) and getattr(creds, "refresh_token", None):
            creds.refresh(Request())
            token_path.parent.mkdir(parents=True, exist_ok=True)
            with token_path.open("wb") as token_out:
                pickle.dump(creds, token_out)
        else:
            raise RuntimeError(
                f"유효한 Blogger OAuth 토큰이 없으며 자동 갱신할 수 없습니다 ({token_path}). "
                "blogger-publisher의 auth_and_setup.py를 실행해 재인증해주세요."
            )

    return build("blogger", "v3", credentials=creds)


def _build_thumbnail_block(thumbnail_url: str, thumbnail_alt: str) -> str:
    """Blogger 대표 썸네일 인식용 최상단 <figure><img> 블록을 생성합니다."""
    escaped_url = html.escape(thumbnail_url, quote=True)
    escaped_alt = html.escape(thumbnail_alt, quote=True)
    return (
        f'<figure style="{_FIGURE_STYLE}">\n'
        f'  <img src="{escaped_url}" alt="{escaped_alt}" width="1200" height="1200" '
        f'loading="eager" decoding="async" style="{_THUMBNAIL_IMG_STYLE}" />\n'
        "</figure>"
    )


def _serialize_safe_json_ld(json_ld: dict[str, Any] | list[Any]) -> str:
    """JSON-LD 데이터를 스크립트 태그 탈출 없이 안전하게 JSON 문자열로 직렬화합니다."""
    serialized = json.dumps(json_ld, ensure_ascii=False, indent=2)
    return _SCRIPT_CLOSE_PATTERN.sub(r"<\/\1", serialized)


def _build_json_ld_block(json_ld: dict[str, Any] | list[Any]) -> str:
    """JSON-LD 데이터를 스크립트 태그 블록으로 감싸 반환합니다."""
    safe_json = _serialize_safe_json_ld(json_ld)
    return f'<script type="application/ld+json">\n{safe_json}\n</script>'


def _is_target_schema_type(schema_type: Any) -> bool:
    """`@type` 값이 BlogPosting 또는 Article인지 판별합니다."""
    if isinstance(schema_type, str):
        return schema_type in _TARGET_SCHEMA_TYPES
    if isinstance(schema_type, list):
        return any(
            isinstance(item, str) and item in _TARGET_SCHEMA_TYPES
            for item in schema_type
        )
    return False


def _is_empty_image_value(value: Any) -> bool:
    """JSON-LD `image` 값이 비어 있는지 확인합니다."""
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, list):
        return len(value) == 0 or all(_is_empty_image_value(item) for item in value)
    if isinstance(value, dict):
        if not value:
            return True
        if set(value.keys()) == {"url"}:
            return _is_empty_image_value(value["url"])
        return False
    return False


def _inject_image_into_schema_node(node: dict[str, Any], thumbnail_url: str) -> bool:
    """단일 JSON-LD 노드와 하위 `@graph`에 누락된 `image`를 주입합니다."""
    changed = False
    if _is_target_schema_type(node.get("@type")):
        if "image" not in node or _is_empty_image_value(node.get("image")):
            node["image"] = thumbnail_url
            changed = True

    graph = node.get("@graph")
    if isinstance(graph, list):
        for item in graph:
            if isinstance(item, dict) and _inject_image_into_schema_node(item, thumbnail_url):
                changed = True
    return changed


def _inject_image_into_schema_data(data: Any, thumbnail_url: str) -> tuple[Any, bool]:
    """원본 객체를 변경하지 않고 JSON-LD 구조에 `image`를 보강한 복사본을 반환합니다."""
    copied = copy.deepcopy(data)
    changed = False
    if isinstance(copied, dict):
        changed = _inject_image_into_schema_node(copied, thumbnail_url)
    elif isinstance(copied, list):
        for item in copied:
            if isinstance(item, dict) and _inject_image_into_schema_node(item, thumbnail_url):
                changed = True
    return copied, changed


def inject_thumbnail_into_json_ld(html_content: str, thumbnail_url: str) -> str:
    """HTML 내부 JSON-LD의 BlogPosting/Article 항목에 비어 있는 `image`를 자동 주입합니다."""
    if not html_content or not thumbnail_url or not thumbnail_url.strip():
        return html_content

    clean_thumbnail_url = thumbnail_url.strip()

    def _replace_json_ld_block(match: re.Match[str]) -> str:
        open_tag, raw_json, close_tag = match.groups()
        stripped_json = raw_json.strip()
        if not stripped_json:
            return match.group(0)
        try:
            parsed = json.loads(stripped_json)
        except (json.JSONDecodeError, TypeError, ValueError):
            return match.group(0)

        updated, changed = _inject_image_into_schema_data(parsed, clean_thumbnail_url)
        if not changed:
            return match.group(0)

        safe_json = _serialize_safe_json_ld(updated)
        return f"{open_tag}\n{safe_json}\n{close_tag}"

    return _JSON_LD_SCRIPT_PATTERN.sub(_replace_json_ld_block, html_content)


def build_post_html(
    body_html: str,
    thumbnail_url: str = "",
    thumbnail_alt: str = "",
    json_ld: dict | list | None = None,
) -> str:
    """썸네일, 모바일 가독성 본문 래퍼, JSON-LD를 결합한 Blogger HTML을 생성합니다."""
    sections: list[str] = []

    clean_thumbnail_url = thumbnail_url.strip()
    if clean_thumbnail_url:
        sections.append(_build_thumbnail_block(clean_thumbnail_url, thumbnail_alt.strip()))

    clean_body = body_html.strip()
    if clean_body:
        if clean_thumbnail_url:
            clean_body = inject_thumbnail_into_json_ld(clean_body, clean_thumbnail_url)
        sections.append(clean_body)

    inner_html = "\n".join(sections)
    wrapped_body = (
        f'<div class="etc-post-body" style="{_BODY_WRAPPER_STYLE}">\n'
        f"{inner_html}\n"
        "</div>"
    )

    if json_ld:
        effective_json_ld = json_ld
        if clean_thumbnail_url:
            effective_json_ld, _ = _inject_image_into_schema_data(
                json_ld, clean_thumbnail_url
            )
        return f"{wrapped_body}\n{_build_json_ld_block(effective_json_ld)}"
    return wrapped_body


def _normalize_labels(labels: list[str] | None) -> list[str]:
    """태그 목록의 앞뒤 공백과 빈 값을 제거하고 입력 순서를 유지하며 중복을 제거합니다."""
    if not labels:
        return []
    normalized: list[str] = []
    seen: set[str] = set()
    for raw_label in labels:
        cleaned = str(raw_label).strip()
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        normalized.append(cleaned)
    return normalized


def _resolve_blog_id(
    blog_id: str | None,
    settings: config.Settings | None,
) -> str:
    """인자, Settings, 기본 상수 순으로 대상 Blogger ID를 결정합니다."""
    if blog_id and blog_id.strip():
        return blog_id.strip()
    if settings and settings.blogger_blog_id.strip():
        return settings.blogger_blog_id.strip()
    return config.DEFAULT_BLOG_ID.strip()


def _validate_title_and_content(title: str, html_content: str) -> str:
    """게시글 제목과 본문이 비어 있지 않은지 검증하고 정리된 제목을 반환합니다."""
    clean_title = title.strip()
    if not clean_title:
        raise ValueError("게시글 제목(title)은 비어 있을 수 없습니다.")
    if not html_content.strip():
        raise ValueError("게시글 본문(html_content)은 비어 있을 수 없습니다.")
    return clean_title


def _format_post_response(
    *,
    target_blog_id: str,
    result: dict[str, Any],
    fallback_post_id: str | None = None,
    action: str | None = None,
) -> dict[str, Any]:
    """Blogger API 응답을 공통 초안 반환 딕셔너리 형식으로 변환합니다."""
    post_id = result.get("id") or fallback_post_id
    edit_url = (
        f"https://www.blogger.com/blog/post/edit/{target_blog_id}/{post_id}"
        if post_id
        else ""
    )
    raw_labels = result.get("labels", [])
    response: dict[str, Any] = {"status": "success"}
    if action is not None:
        response["action"] = action
    response.update(
        {
            "blog_id": target_blog_id,
            "post_id": post_id,
            "title": result.get("title"),
            "url": result.get("url"),
            "edit_url": edit_url,
            "is_draft": True,
            "labels": raw_labels if raw_labels is not None else [],
        }
    )
    return response


def create_draft_post(
    title: str,
    html_content: str,
    labels: list[str] | None = None,
    blog_id: str | None = None,
    dry_run: bool = False,
    settings: config.Settings | None = None,
    service: object | None = None,
) -> dict:
    """Blogger에 항상 비공개 초안(isDraft=True)으로만 게시글을 저장합니다."""
    clean_title = _validate_title_and_content(title, html_content)
    target_blog_id = _resolve_blog_id(blog_id, settings)
    clean_labels = _normalize_labels(labels)

    if dry_run:
        return {
            "status": "dry_run",
            "blog_id": target_blog_id,
            "title": clean_title,
            "labels": clean_labels,
            "is_draft": True,
            "content_length": len(html_content),
            "has_thumbnail": "<img " in html_content,
        }

    blogger_service: Any = service if service is not None else get_blogger_service()
    post_body = {
        "title": clean_title,
        "content": html_content,
        "labels": clean_labels,
    }
    # 안전 정책: 자동화 경로에서는 절대로 공개 발행하지 않고 항상 isDraft=True로 고정합니다.
    result = (
        blogger_service.posts()
        .insert(
            blogId=target_blog_id,
            body=post_body,
            isDraft=True,
        )
        .execute()
    )
    return _format_post_response(target_blog_id=target_blog_id, result=result)


def update_draft_post(
    post_id: str,
    title: str,
    html_content: str,
    labels: list[str] | None = None,
    blog_id: str | None = None,
    dry_run: bool = False,
    settings: config.Settings | None = None,
    service: object | None = None,
) -> dict:
    """기존 글이 비공개 초안(DRAFT) 상태인지 검증한 뒤 안전하게 patch 수정합니다."""
    clean_post_id = post_id.strip()
    if not clean_post_id:
        raise ValueError("수정할 게시글 ID(post_id)는 비어 있을 수 없습니다.")
    clean_title = _validate_title_and_content(title, html_content)

    target_blog_id = _resolve_blog_id(blog_id, settings)
    clean_labels = _normalize_labels(labels)

    if dry_run:
        return {
            "status": "dry_run",
            "action": "update",
            "blog_id": target_blog_id,
            "post_id": clean_post_id,
            "title": clean_title,
            "labels": clean_labels,
            "is_draft": True,
            "content_length": len(html_content),
            "has_thumbnail": "<img " in html_content,
        }

    blogger_service: Any = service if service is not None else get_blogger_service()
    existing = (
        blogger_service.posts()
        .get(
            blogId=target_blog_id,
            postId=clean_post_id,
            view="ADMIN",
        )
        .execute()
    )
    existing_status = str(existing.get("status", "")).strip().upper()
    if existing_status != "DRAFT":
        raise RuntimeError(
            "비공개 초안(DRAFT) 상태의 게시글만 수정할 수 있습니다. "
            f"(blog_id={target_blog_id}, post_id={clean_post_id}, status={existing_status or 'UNKNOWN'})"
        )

    post_body = {
        "title": clean_title,
        "content": html_content,
        "labels": clean_labels,
    }
    result = (
        blogger_service.posts()
        .patch(
            blogId=target_blog_id,
            postId=clean_post_id,
            body=post_body,
        )
        .execute()
    )
    result_status = str(result.get("status", "")).strip().upper()
    if result_status and result_status != "DRAFT":
        raise RuntimeError(
            f"수정 응답의 게시글 상태가 DRAFT가 아닙니다: status={result_status} "
            f"(blog_id={target_blog_id}, post_id={clean_post_id})"
        )

    return _format_post_response(
        target_blog_id=target_blog_id,
        result=result,
        fallback_post_id=clean_post_id,
        action="update",
    )
