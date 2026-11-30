"""naver-blog-auto 통합 CLI 진입점 모듈."""

from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import sys
from typing import Any, Callable, Sequence
from urllib.parse import urlparse

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))


def _configure_stdio() -> None:
    """Windows 콘솔 환경에서 UTF-8 출력 시 인코딩 오류가 나지 않도록 설정합니다."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, OSError, ValueError):
                pass


_configure_stdio()

import blogger_draft  # noqa: E402
import config  # noqa: E402
import mail_fetcher  # noqa: E402
import thumbnail_maker  # noqa: E402

CATEGORY_CHOICES: tuple[str, ...] = ("guide", "compare", "person", "travel", "default")
_INLINE_JSON_LD_RE = re.compile(
    r'<script\b[^>]*type=["\']application/ld\+json["\']',
    re.IGNORECASE,
)


def _read_text_file(file_path: Path) -> str:
    """텍스트/HTML 파일을 UTF-8 우선(CP949/EUC-KR 폴백)으로 읽습니다."""
    raw_bytes = file_path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "cp949", "euc-kr"):
        try:
            return raw_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("utf-8", errors="replace")


def _validate_thumbnail_url(url: str) -> str:
    """외부 썸네일 URL이 유효한 http/https URL인지 검증합니다."""
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ValueError(
            f"--thumbnail-url 값은 유효한 http/https URL이어야 합니다: {url!r}"
        )
    return cleaned


def _parse_labels(raw_labels: str) -> list[str]:
    """쉼표로 구분된 태그 문자열을 공백 제거 후 리스트로 변환합니다."""
    if not raw_labels or not raw_labels.strip():
        return []
    return [part.strip() for part in raw_labels.split(",") if part.strip()]


def _load_json_ld(
    json_ld_file: str | None,
    body_html: str,
) -> dict[str, Any] | list[Any] | None:
    """별도 JSON-LD 파일을 로드하되, 본문에 이미 JSON-LD가 있으면 중복 추가하지 않습니다."""
    if not json_ld_file:
        return None

    json_ld_path = Path(json_ld_file)
    if not json_ld_path.is_file():
        raise FileNotFoundError(f"JSON-LD 파일을 찾을 수 없습니다: {json_ld_path}")

    raw_json = _read_text_file(json_ld_path).strip()
    if not raw_json:
        raise ValueError(f"JSON-LD 파일이 비어 있습니다: {json_ld_path}")

    try:
        loaded = json.loads(raw_json)
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON-LD 파일 파싱 실패 ({json_ld_path}): {exc}") from exc

    if not isinstance(loaded, (dict, list)):
        raise ValueError(
            f"JSON-LD 최상위 구조는 JSON 객체 또는 배열이어야 합니다: {json_ld_path}"
        )

    if _INLINE_JSON_LD_RE.search(body_html):
        return None
    return loaded


def _summarize_main_keywords(parsed: dict[str, Any]) -> list[dict[str, Any]]:
    """파싱된 뉴스레터 결과에서 `main_keywords` 요약 리스트를 추출합니다."""
    summaries: list[dict[str, Any]] = []
    for item in parsed.get("main_keywords", []):
        sections = item.get("sections", {}) if isinstance(item, dict) else {}
        summaries.append(
            {
                "index": item.get("index"),
                "emoji": item.get("emoji", ""),
                "keyword": item.get("keyword", ""),
                "category_hint": item.get("category_hint", "guide"),
                "title_examples": sections.get("title_examples", []),
                "longtail_keywords": sections.get("longtail_keywords", []),
            }
        )
    return summaries


def _handle_fetch(args: argparse.Namespace, settings: config.Settings) -> dict[str, Any]:
    """네이버 메일에서 주간 키워드 뉴스레터를 수집하고 요약 결과를 반환합니다."""
    fetched = mail_fetcher.fetch_newsletters(
        settings=settings,
        limit=args.limit,
        sender_filter=args.sender,
        subject_filter=args.subject,
        include_seen=args.include_seen,
        scan_window=args.scan_window,
    )
    items = [
        {
            "subject": entry.get("subject", ""),
            "received_at": entry.get("received_at", ""),
            "sender": entry.get("sender", ""),
            "message_id": entry.get("message_id", ""),
            "json_path": str(entry.get("json_path", "")),
            "markdown_path": str(entry.get("markdown_path", "")),
            "main_keywords": _summarize_main_keywords(entry.get("parsed", {})),
        }
        for entry in fetched
    ]
    return {
        "status": "success",
        "count": len(items),
        "items": items,
    }


def _handle_parse_sample(
    args: argparse.Namespace,
    settings: config.Settings,
) -> dict[str, Any]:
    """로컬 텍스트 또는 HTML 샘플 파일을 파싱하고 선택적으로 브리프 파일을 저장합니다."""
    sample_path = Path(args.file)
    if not sample_path.is_file():
        raise FileNotFoundError(f"샘플 파일을 찾을 수 없습니다: {sample_path}")

    content = _read_text_file(sample_path)
    if sample_path.suffix.lower() in {".html", ".htm"}:
        parsed = mail_fetcher.parse_newsletter_content(raw_text="", raw_html=content)
    else:
        parsed = mail_fetcher.parse_newsletter_content(raw_text=content)

    output: dict[str, Any] = dict(parsed)
    if args.save:
        config.ensure_directories(settings)
        briefs_dir = settings.output_dir / "briefs"
        safe_stem = re.sub(r'[\\/:*?"<>|\s]+', "-", sample_path.stem).strip("-")
        if not safe_stem:
            safe_stem = "sample-brief"
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        stem = f"{stamp}_{safe_stem}"

        json_path = briefs_dir / f"{stem}.json"
        markdown_path = briefs_dir / f"{stem}.md"
        json_path.write_text(
            json.dumps(parsed, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        markdown_path.write_text(
            mail_fetcher.render_brief_markdown(parsed),
            encoding="utf-8",
        )
        output["json_path"] = str(json_path)
        output["markdown_path"] = str(markdown_path)

    return output


def _handle_thumbnail(
    args: argparse.Namespace,
    settings: config.Settings,
) -> dict[str, Any]:
    """1200x1200 썸네일 PNG를 생성하고 `--upload` 시 Cloudinary에 업로드합니다."""
    out_path = Path(args.out) if args.out else None
    local_path = thumbnail_maker.create_thumbnail(
        title=args.title,
        category=args.category,
        subtitle=args.subtitle,
        output_path=out_path,
    )
    result: dict[str, Any] = {
        "local_path": str(local_path),
        "category": args.category,
    }
    if args.upload:
        result["cloudinary"] = thumbnail_maker.upload_to_cloudinary(
            image_path=local_path,
            settings=settings,
        )
    return result


def _handle_publish_draft(
    args: argparse.Namespace,
    settings: config.Settings,
) -> dict[str, Any]:
    """HTML 원고와 썸네일을 조립해 Blogger 비공개 초안(isDraft=True)으로 저장/수정합니다."""
    clean_title = args.title.strip()
    if not clean_title:
        raise ValueError("게시글 제목(--title)은 비어 있을 수 없습니다.")

    target_post_id: str | None = None
    if args.post_id is not None:
        target_post_id = args.post_id.strip()
        if not target_post_id:
            raise ValueError("수정할 게시글 ID(--post-id)는 비어 있을 수 없습니다.")

    html_path = Path(args.html_file)
    if not html_path.is_file():
        raise FileNotFoundError(f"HTML 파일을 찾을 수 없습니다: {html_path}")

    body_html = _read_text_file(html_path)
    if not body_html.strip():
        raise ValueError(f"HTML 본문 파일이 비어 있습니다: {html_path}")

    json_ld = _load_json_ld(args.json_ld_file, body_html)

    thumbnail_local_path: Path | None = None
    thumbnail_url = ""

    if args.thumbnail_url is not None:
        thumbnail_url = _validate_thumbnail_url(args.thumbnail_url)
    else:
        if args.thumbnail_file:
            candidate_path = Path(args.thumbnail_file)
            if not candidate_path.is_file():
                raise FileNotFoundError(
                    f"썸네일 파일을 찾을 수 없습니다: {candidate_path}"
                )
            thumbnail_local_path = candidate_path
        else:
            effective_thumb_title = (args.thumbnail_title or "").strip() or clean_title
            thumbnail_local_path = thumbnail_maker.create_thumbnail(
                title=effective_thumb_title,
                category=args.category,
                subtitle=args.thumbnail_subtitle,
            )

        if not args.dry_run and not args.no_upload:
            upload_info = thumbnail_maker.upload_to_cloudinary(
                image_path=thumbnail_local_path,
                settings=settings,
            )
            thumbnail_url = str(upload_info.get("secure_url") or "")

    effective_alt = (args.thumbnail_alt or "").strip() or clean_title
    assembled_html = blogger_draft.build_post_html(
        body_html=body_html,
        thumbnail_url=thumbnail_url,
        thumbnail_alt=effective_alt,
        json_ld=json_ld,
    )
    if target_post_id is not None:
        post_result = blogger_draft.update_draft_post(
            post_id=target_post_id,
            title=clean_title,
            html_content=assembled_html,
            labels=_parse_labels(args.labels),
            blog_id=args.blog_id,
            dry_run=args.dry_run,
            settings=settings,
        )
    else:
        post_result = blogger_draft.create_draft_post(
            title=clean_title,
            html_content=assembled_html,
            labels=_parse_labels(args.labels),
            blog_id=args.blog_id,
            dry_run=args.dry_run,
            settings=settings,
        )

    return {
        "post_result": post_result,
        "thumbnail_local_path": (
            str(thumbnail_local_path) if thumbnail_local_path is not None else None
        ),
        "thumbnail_url": thumbnail_url,
    }


def build_parser() -> argparse.ArgumentParser:
    """CLI 인자 파서를 생성합니다."""
    common_parser = argparse.ArgumentParser(add_help=False)
    common_parser.add_argument(
        "--env-file",
        default=argparse.SUPPRESS,
        help="로드할 .env 파일 경로 (기본값: naver-blog-auto/.env)",
    )

    parser = argparse.ArgumentParser(
        prog="cli.py",
        description="네이버 뉴스레터 브리프 수집, 썸네일 생성/업로드, Blogger 비공개 초안 발행 CLI",
    )
    parser.add_argument(
        "--env-file",
        default=None,
        help="로드할 .env 파일 경로 (기본값: naver-blog-auto/.env)",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    fetch_parser = subparsers.add_parser(
        "fetch",
        parents=[common_parser],
        help="네이버 메일에서 주간 키워드 뉴스레터를 수집해 브리프를 저장합니다.",
    )
    fetch_parser.add_argument("--limit", type=int, default=5, help="최대 수집 건수 (기본값: 5)")
    fetch_parser.add_argument("--sender", default="", help="발신자 필터 문자열")
    fetch_parser.add_argument("--subject", default="", help="메일 제목 필터 문자열")
    fetch_parser.add_argument(
        "--include-seen",
        action="store_true",
        help="이미 처리한 메일(history.json)도 다시 수집합니다.",
    )
    fetch_parser.add_argument(
        "--scan-window",
        type=int,
        default=40,
        help="최근 메일 스캔 범위 (기본값: 40)",
    )
    fetch_parser.set_defaults(handler=_handle_fetch)

    parse_parser = subparsers.add_parser(
        "parse-sample",
        parents=[common_parser],
        help="로컬 텍스트 또는 HTML 샘플 파일을 파싱해 JSON을 출력합니다.",
    )
    parse_parser.add_argument("--file", required=True, help="파싱할 텍스트 또는 HTML 파일 경로")
    parse_parser.add_argument(
        "--save",
        action="store_true",
        help="output/briefs/에 .json 및 .md 브리프 파일을 저장합니다.",
    )
    parse_parser.set_defaults(handler=_handle_parse_sample)

    thumb_parser = subparsers.add_parser(
        "thumbnail",
        parents=[common_parser],
        help="1200x1200 블로그 썸네일 PNG를 생성하고 선택적으로 Cloudinary에 업로드합니다.",
    )
    thumb_parser.add_argument("--title", required=True, help="썸네일 중앙 메인 문구")
    thumb_parser.add_argument(
        "--category",
        choices=CATEGORY_CHOICES,
        default="guide",
        help="썸네일 컬러/배지 카테고리 (기본값: guide)",
    )
    thumb_parser.add_argument("--subtitle", default="", help="썸네일 보조 문구")
    thumb_parser.add_argument("--out", default=None, help="저장할 PNG 출력 경로 (선택)")
    thumb_parser.add_argument(
        "--upload",
        action="store_true",
        help="생성된 썸네일을 Cloudinary에 업로드합니다.",
    )
    thumb_parser.set_defaults(handler=_handle_thumbnail)

    publish_parser = subparsers.add_parser(
        "publish-draft",
        parents=[common_parser],
        help="HTML 원고와 썸네일을 조립해 Blogger 비공개 초안(isDraft=True)으로 저장합니다.",
    )
    publish_parser.add_argument("--title", required=True, help="Blogger 게시글 제목")
    publish_parser.add_argument("--html-file", required=True, help="본문 HTML 파일 경로")
    publish_parser.add_argument("--labels", default="", help="쉼표로 구분된 태그 목록")
    publish_parser.add_argument(
        "--category",
        choices=CATEGORY_CHOICES,
        default="guide",
        help="썸네일 카테고리 (기본값: guide)",
    )
    publish_parser.add_argument(
        "--thumbnail-title",
        default="",
        help="썸네일 제목 (비어 있으면 --title 사용)",
    )
    publish_parser.add_argument("--thumbnail-subtitle", default="", help="썸네일 보조 문구")
    publish_parser.add_argument("--thumbnail-file", default=None, help="기존 로컬 썸네일 PNG 경로")
    publish_parser.add_argument(
        "--thumbnail-url",
        default=None,
        help="이미 업로드된 외부 HTTPS URL (지정 시 썸네일 생성/업로드 생략)",
    )
    publish_parser.add_argument(
        "--thumbnail-alt",
        default="",
        help="썸네일 alt 텍스트 (비어 있으면 --title 사용)",
    )
    publish_parser.add_argument("--json-ld-file", default=None, help="별도 JSON-LD 파일 경로")
    publish_parser.add_argument(
        "--blog-id",
        default=None,
        help=f"대상 Blogger ID (기본값: .env 또는 {config.DEFAULT_BLOG_ID})",
    )
    publish_parser.add_argument(
        "--post-id",
        default=None,
        help="수정할 기존 비공개 초안 게시글 ID (지정 시 DRAFT 상태 글만 제자리 수정)",
    )
    publish_parser.add_argument(
        "--no-upload",
        action="store_true",
        help="Cloudinary 업로드를 생략하고 로컬 썸네일만 생성합니다.",
    )
    publish_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Cloudinary 업로드 및 Blogger API 호출 없이 로컬 검증 결과만 반환합니다.",
    )
    publish_parser.set_defaults(handler=_handle_publish_draft)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI 명령을 실행하고 결과를 UTF-8 JSON으로 출력합니다."""
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    handler: Callable[[argparse.Namespace, config.Settings], dict[str, Any]] = args.handler
    try:
        env_path = Path(args.env_file) if getattr(args, "env_file", None) else None
        settings = config.load_settings(env_file=env_path)
        result = handler(args, settings)
    except (FileNotFoundError, ValueError, RuntimeError, OSError) as exc:
        error_payload = {
            "status": "error",
            "error": type(exc).__name__,
            "message": str(exc),
        }
        print(json.dumps(error_payload, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
