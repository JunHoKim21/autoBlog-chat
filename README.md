# naver-blog-auto

네이버 메일(IMAP)로 수신한 **Stibee 주간 키워드 뉴스레터 브리프**를 수집·구조화 파싱하고, 카테고리별 1200×1200 레트로 브라우저 창 + 도트 프레임 카드 썸네일(PNG) 생성 및 Cloudinary 업로드 후, Google Blogger(`정확한 정보전달`, `https://etc.jk-str.com/`)에 **비공개 초안(`isDraft=True`)**으로 저장하는 CLI 자동화 도구입니다.

---

## 1. 주요 모듈 구성

- `config.py`: `.env` / OS 환경변수 로드, 필수 설정 검증, `output/`·`state/` 디렉토리 생성
- `mail_fetcher.py`: 네이버 IMAP 뉴스레터 수집, 중복 방지(`state/history.json`), 구조화 파싱 및 `.json`/`.md` 저장
- `thumbnail_maker.py`: 카테고리(`guide`, `compare`, `person`, `travel`, `default`)별 1200×1200 레트로 브라우저 창 + 도트 프레임 카드 PNG 생성(`assets/fonts/` 번들 OFL 주아체·도현체 우선 로드 및 글리프 결여 시 시스템 폰트 폴백) 및 Cloudinary 서명 업로드
- `blogger_draft.py`: 최상단 대표 썸네일 + 모바일 인라인 스타일 HTML + JSON-LD 조립 및 Blogger 비공개 초안 업로드
- `cli.py`: 4개 서브커맨드(`fetch`, `parse-sample`, `thumbnail`, `publish-draft`) 통합 CLI

---

## 2. 설치 및 환경 설정 (Setup & Installation)

새 컴퓨터나 신규 환경에서 `git clone` 후 바로 실행할 수 있도록 아래 단계에 따라 설정합니다.

### 2.1 패키지 설치

프로젝트에 필요한 Python 패키지를 설치합니다:

```powershell
cd c:\jun\REA\naver-blog-auto
pip install -r requirements.txt
```

### 2.2 환경 변수(`.env`) 설정

예제 파일을 복사해 `.env`를 생성하고 네이버 메일 및 Cloudinary API 키를 설정합니다:

```powershell
Copy-Item .env.example .env
```

`.env` 파일에 아래 항목을 입력합니다:

```dotenv
# 네이버 메일 IMAP 설정
NAVER_ID=your_naver_id
NAVER_APP_PASSWORD=your_12_char_app_password
NAVER_IMAP_HOST=imap.naver.com
NAVER_IMAP_PORT=993
NAVER_IMAP_MAILBOX=INBOX

# 선택 필터 (비워두면 Stibee 뉴스레터 자동 판별)
NEWSLETTER_SENDER=
NEWSLETTER_SUBJECT_KEYWORD=

# Cloudinary 이미지 호스팅 설정
CLOUDINARY_CLOUD_NAME=your_cloud_name
CLOUDINARY_API_KEY=your_api_key
CLOUDINARY_API_SECRET=your_api_secret
CLOUDINARY_FOLDER=naver-blog-thumbnails

# Google Blogger 설정 (기본값: 7203817485309739956)
BLOGGER_BLOG_ID=7203817485309739956
```

- **네이버 앱 비밀번호**: 네이버 계정 2단계 인증 활성화 후 발급한 **애플리케이션 비밀번호**를 `NAVER_APP_PASSWORD`에 입력하고, 네이버 메일 환경설정에서 IMAP 사용을 허용해야 합니다.
- **Cloudinary 키**: Cloudinary 대시보드(API Keys)에서 Cloud Name, API Key, API Secret을 확인해 `CLOUDINARY_*`에 입력합니다.
- **보안 주의**: **실제 비밀번호, `.env`, `CLOUDINARY_API_SECRET`, OAuth 토큰 파일은 절대 Git에 커밋하거나 외부에 공유하지 마십시오.**

### 2.3 Google Blogger 인증 파일(`token.pickle`) 복사

Blogger 비공개 초안 저장을 위해 기존 개발 환경의 Google OAuth 인증 토큰 파일(`token.pickle`)을 아래 설정 경로로 복사합니다:

- **복사 대상 경로**: `C:\Users\<사용자명>\.gemini\config\skills\blogger-publisher\config\token.pickle`
  (Blogger OAuth 클라이언트 파일인 `client_secrets.json`도 동일한 폴더에 위치해야 합니다.)
- 기존 환경의 `token.pickle`을 위 경로에 배치하면 추가 웹 브라우저 인증 과정 없이 Google Blogger API를 즉시 사용할 수 있습니다.

### 2.4 설치 및 동작 검증

설치가 정상적으로 완료되었는지 도움말 명령어를 실행하여 확인합니다:

```powershell
python cli.py --help
```

---

## 3. CLI 사용 예시

공용 옵션 `--env-file <경로>`로 별도 `.env` 파일을 지정할 수 있습니다. 모든 서브커맨드는 결과를 UTF-8 JSON으로 출력합니다.

### 3.1 `fetch` — 네이버 메일 뉴스레터 브리프 수집

```powershell
python cli.py fetch --limit 5 --scan-window 40
# 조건 필터 / 이미 수집한 메일 재수집
python cli.py fetch --sender "stibee" --subject "주간 키워드" --include-seen
```

수집된 브리프는 `output/briefs/*.json` 및 `*.md`로 저장되고, 처리 이력은 `state/history.json`에 기록됩니다.

### 3.2 `parse-sample` — 로컬 텍스트/HTML 샘플 파싱

```powershell
python cli.py parse-sample --file sample_newsletter.txt
# HTML 파일 파싱 + output/briefs/ 저장
python cli.py parse-sample --file sample_newsletter.html --save
```

### 3.3 `thumbnail` — 1200×1200 레트로 창 카드 썸네일 PNG 생성 및 선택적 업로드

카테고리별 도트 프레임 배경과 둥근 레트로 OS 브라우저 창 카드 레이아웃을 2배 슈퍼샘플링(LANCZOS)으로 선명하게 생성합니다.

```powershell
# 로컬 PNG만 생성
python cli.py thumbnail --title "김장 재료 준비 가이드" --category guide

# 경로 지정 + Cloudinary 업로드
python cli.py thumbnail --title "트립닷컴 할인코드 정리" --category compare --out output/thumbnails/trip.png --upload
```

- **번들 OFL 폰트(`assets/fonts/`)**: `Jua-Regular.ttf`(주아체) → `DoHyeon-Regular.ttf`(도현체)를 우선 사용하고, 특수문자 등 미지원 글자가 포함되면 `NotoSansKR-VF.ttf`·`malgunbd.ttf` 등 시스템 폰트로 자동 폴백합니다.
- **지원 카테고리(`--category`)**: `guide` | `compare` | `person` | `travel` | `default`
- **`--subtitle` 하위 호환 안내**: 기존 CLI 호출 호환을 위해 `--subtitle` 옵션은 유지되지만, 1200×1200 레트로 창 카드 레이아웃에서는 중앙 메인 제목(`--title`)만 렌더링됩니다.

### 3.4 `publish-draft` — 썸네일 + HTML 조립 + Blogger 비공개 초안 저장

```powershell
# 1) 드라이런 검증 (Cloudinary 업로드 및 Blogger API 호출 생략)
python cli.py publish-draft `
  --title "김장 배추 20포기 준비 체크리스트" `
  --html-file output/drafts/kimchi.html `
  --labels "김장준비,절임배추,김장재료" `
  --category guide `
  --thumbnail-title "김장 준비 체크리스트" `
  --dry-run

# 2) 실제 Cloudinary 업로드 + Blogger 비공개 초안 저장
python cli.py publish-draft `
  --title "김장 배추 20포기 준비 체크리스트" `
  --html-file output/drafts/kimchi.html `
  --labels "김장준비,절임배추,김장재료" `
  --category guide `
  --thumbnail-title "김장 준비 체크리스트"

# 3) 기존 비공개 초안 제자리 수정 (DRAFT 상태 글만 허용)
python cli.py publish-draft `
  --post-id 1234567890123456789 `
  --title "김장 배추 20포기 준비 체크리스트 (수정)" `
  --html-file output/drafts/kimchi.html `
  --labels "김장준비,절임배추,김장재료" `
  --category guide
```

주요 보조 옵션:
- `--post-id <ID>`: 새 초안을 생성하지 않고 지정한 기존 비공개 초안을 제자리 수정합니다 (`DRAFT` 상태만 허용).
- `--thumbnail-title <텍스트>`: 1200×1200 레트로 창 카드 중앙에 들어갈 짧은 제목(8~16자 내외 권장, 미지정 시 `--title` 사용).
- `--thumbnail-subtitle <텍스트>`: 하위 호환용 선택 인자(기존 호출 호환을 위해 유지되며 레트로 창 카드에는 표시되지 않음).
- `--no-upload`: Cloudinary 업로드를 생략하고 로컬 썸네일 생성 + 초안 저장 흐름만 실행합니다.
- `--thumbnail-file <경로>`: 새로 생성하지 않고 기존 로컬 PNG 파일을 사용합니다.
- `--thumbnail-url <HTTPS URL>`: 이미 업로드된 외부 HTTPS URL을 사용해 썸네일 생성 및 업로드를 생략합니다.
- `--thumbnail-alt <텍스트>`: `<img>`의 `alt` 속성(미지정 시 `--title` 사용).
- `--json-ld-file <경로>`: 별도 JSON-LD 파일 첨부(본문 HTML에 이미 `<script type="application/ld+json">`가 있으면 중복 추가하지 않음).
- `--blog-id <ID>`: 대상 Blogger ID 재정의.

---

## 4. 테스트 실행

```powershell
cd c:\jun\REA\naver-blog-auto
python -m unittest discover -s tests -v
```

모든 테스트는 IMAP, Cloudinary, Blogger API를 모킹하거나 로컬 임시 디렉토리를 사용하므로 외부 네트워크 없이 실행됩니다.

---

## 5. 안전 원칙 (Safety Draft Policy)

- **항상 비공개 초안(`--draft` / `isDraft=True`) 저장**: `blogger_draft.create_draft_post()`와 `cli.py publish-draft`에는 즉시 공개 발행 옵션이 없으며, API 호출 시 항상 `isDraft=True`로 고정됩니다.
- **사람 검수 후 수동 게시**: 자동 저장 후 반환된 `edit_url`에서 `[검수 필요: ...]` 항목, 실시간 가격·할인코드 유효성, 공식 출처, 개인 경험담을 직접 확인한 뒤 Blogger 편집 화면에서 수동으로 게시하십시오.
