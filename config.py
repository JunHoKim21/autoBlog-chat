"""naver-blog-auto 프로젝트 설정 로드 및 검증 모듈."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_OUTPUT_DIR = BASE_DIR / "output"
DEFAULT_STATE_DIR = BASE_DIR / "state"
DEFAULT_BLOG_ID = "7203817485309739956"
DEFAULT_BLOG_URL = "https://etc.jk-str.com/"
BLOGGER_CONFIG_DIR = Path(
    r"C:\Users\seeroo\.gemini\config\skills\blogger-publisher\config"
)
TOKEN_FILE = BLOGGER_CONFIG_DIR / "token.pickle"
CLIENT_SECRETS_FILE = BLOGGER_CONFIG_DIR / "client_secrets.json"

DEFAULT_IMAP_HOST = "imap.naver.com"
DEFAULT_IMAP_PORT = 993
DEFAULT_IMAP_MAILBOX = "INBOX"
DEFAULT_CLOUDINARY_FOLDER = "naver-blog-thumbnails"


@dataclass(frozen=True)
class Settings:
    """애플리케이션 실행에 필요한 불변 환경 설정."""

    naver_id: str
    naver_app_password: str
    imap_host: str
    imap_port: int
    imap_mailbox: str
    newsletter_sender: str
    newsletter_subject_keyword: str
    cloudinary_cloud_name: str
    cloudinary_api_key: str
    cloudinary_api_secret: str
    cloudinary_folder: str
    blogger_blog_id: str
    output_dir: Path
    state_dir: Path

    @property
    def naver_username(self) -> str:
        """`@naver.com` 도메인이 포함된 경우 로컬 아이디 부분만 반환합니다."""
        local, sep, domain = self.naver_id.partition("@")
        if sep and domain.lower() == "naver.com":
            return local
        return self.naver_id


def _get_env_str(name: str, default: str = "") -> str:
    """환경변수를 문자열로 읽고 공백/빈 값이면 기본값을 반환합니다."""
    value = os.getenv(name)
    if value is None:
        return default
    stripped = value.strip()
    return stripped if stripped else default


def _parse_imap_port(raw_port: str | None) -> int:
    """`NAVER_IMAP_PORT` 문자열을 유효한 포트 정수로 파싱합니다."""
    if raw_port is None or not raw_port.strip():
        return DEFAULT_IMAP_PORT
    cleaned = raw_port.strip()
    try:
        port = int(cleaned)
    except ValueError as exc:
        raise ValueError(
            f"NAVER_IMAP_PORT 값이 올바른 정수가 아닙니다: {raw_port!r}"
        ) from exc
    if not 1 <= port <= 65535:
        raise ValueError(
            f"NAVER_IMAP_PORT 값은 1~65535 범위여야 합니다: {port}"
        )
    return port


def _require_fields(checks: list[tuple[str, str]], context: str) -> None:
    """필수 설정 항목 중 비어 있는 환경변수 이름을 모아 `ValueError`를 발생시킵니다."""
    missing = [env_name for env_name, value in checks if not value.strip()]
    if missing:
        raise ValueError(
            f"{context}을(를) 위한 필수 환경변수가 누락되었습니다: {', '.join(missing)}"
        )


def load_settings(env_file: Path | None = None) -> Settings:
    """`.env` 파일과 OS 환경변수에서 설정을 로드해 `Settings`를 반환합니다."""
    target_env = BASE_DIR / ".env" if env_file is None else Path(env_file)
    if target_env.is_file():
        load_dotenv(dotenv_path=target_env, override=False)

    return Settings(
        naver_id=_get_env_str("NAVER_ID", ""),
        naver_app_password=_get_env_str("NAVER_APP_PASSWORD", ""),
        imap_host=_get_env_str("NAVER_IMAP_HOST", DEFAULT_IMAP_HOST),
        imap_port=_parse_imap_port(os.getenv("NAVER_IMAP_PORT")),
        imap_mailbox=_get_env_str("NAVER_IMAP_MAILBOX", DEFAULT_IMAP_MAILBOX),
        newsletter_sender=_get_env_str("NEWSLETTER_SENDER", ""),
        newsletter_subject_keyword=_get_env_str("NEWSLETTER_SUBJECT_KEYWORD", ""),
        cloudinary_cloud_name=_get_env_str("CLOUDINARY_CLOUD_NAME", ""),
        cloudinary_api_key=_get_env_str("CLOUDINARY_API_KEY", ""),
        cloudinary_api_secret=_get_env_str("CLOUDINARY_API_SECRET", ""),
        cloudinary_folder=_get_env_str("CLOUDINARY_FOLDER", DEFAULT_CLOUDINARY_FOLDER),
        blogger_blog_id=_get_env_str("BLOGGER_BLOG_ID", DEFAULT_BLOG_ID),
        output_dir=DEFAULT_OUTPUT_DIR,
        state_dir=DEFAULT_STATE_DIR,
    )


def require_imap_settings(settings: Settings) -> None:
    """네이버 IMAP 접속에 필요한 필수 계정 설정을 검증합니다."""
    _require_fields(
        [
            ("NAVER_ID", settings.naver_id),
            ("NAVER_APP_PASSWORD", settings.naver_app_password),
        ],
        context="네이버 IMAP 연동",
    )


def require_cloudinary_settings(settings: Settings) -> None:
    """Cloudinary 업로드에 필요한 필수 인증 설정을 검증합니다."""
    _require_fields(
        [
            ("CLOUDINARY_CLOUD_NAME", settings.cloudinary_cloud_name),
            ("CLOUDINARY_API_KEY", settings.cloudinary_api_key),
            ("CLOUDINARY_API_SECRET", settings.cloudinary_api_secret),
        ],
        context="Cloudinary 업로드",
    )


def ensure_directories(settings: Settings) -> None:
    """브리핑/썸네일/초안 출력 및 상태 저장 디렉토리를 생성합니다."""
    for directory in (
        settings.output_dir,
        settings.output_dir / "briefs",
        settings.output_dir / "thumbnails",
        settings.output_dir / "drafts",
        settings.state_dir,
    ):
        directory.mkdir(parents=True, exist_ok=True)
