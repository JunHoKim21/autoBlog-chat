"""mail_fetcher 모듈 단위 테스트."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from email.header import Header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from unittest.mock import MagicMock, patch

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import config  # noqa: E402
import mail_fetcher  # noqa: E402

SAMPLE_NEWSLETTER_TEXT = """
이 메일이 잘 보이지 않는다면 웹에서 보기: https://event.stibee.com/v2/click/weekly-20261110

📊 이번 주 핵심 포인트
11월 중순에 접어들면서 김장철과 수능 시즌 검색량이 동시에 상승하고 있습니다.
테크 분야에서는 엔비디아 CEO 방한 및 공식 발언 관련 인물 검색 수요가 꾸준히 유입되고 있습니다.

🥬 ① 김장 재료
✅ 운영 포인트
생배추와 절임배추 선택 기준, 포기 수별 양념 환산표를 함께 제시하면 체류 시간이 높아집니다.
✍ 제목 예시
- 김장 재료 준비 완벽 가이드, 배추 20포기 기준 양념 비율 정리
- 생배추 vs 절임배추 장단점 비교와 김장 준비 체크리스트
🧩 본문 구성
① 생배추와 절임배추 선택 기준 비교
② 10포기·20포기 기준 양념 계량 환산표
③ 김장 전날·당일 보관 및 준비 순서
👉 CTA 문구
- 올해 김장은 몇 포기 준비하시는지 댓글로 남겨 주세요!
- 김장 전 필요한 재료 체크리스트를 저장해 두고 활용해 보세요.
🔍 추천 롱테일 키워드
김장 배추 20포기 양념 비율, 절임배추 보관 방법, 김장 재료 준비 리스트
📌 발행 포인트
11월 둘째 주 평일 오전 발행 후 주말 검색 유입 확보

🎁 ② 수능 선물
✅ 운영 포인트
수험생 컨디션과 예산대(1만원~5만원대)별 비교표를 넣으면 선택 고민 해결에 유리합니다.
✍ 제목 예시
- 수능 선물 추천 예산별 비교, 수험생에게 부담 없는 실용 아이템
- 수능 당일 피해야 할 선물과 전달 시점 체크리스트
🧩 본문 구성
예산별 비교표, 기프티콘 vs 실물 선물 장단점, 전달 타이밍 가이드
👉 CTA 문구
- 수험생에게 가장 반응이 좋았던 선물을 공유해 주세요.
🔍 추천 롱테일 키워드
- 수능 응원 선물 추천
- 고3 수능 기프티콘 추천
- 수능 D-7 선물 전달 시기
📌 발행 포인트
수능 D-7 이전 발행 권장

💻 ③ 젠슨황
✅ 운영 포인트
공식 발표 내용과 업계 전망·루머를 명확히 분리해 신뢰도를 확보하세요.
✍ 제목 예시
- 젠슨황 프로필과 최근 공식 발표 타임라인 핵심 정리
- 엔비디아 젠슨황 발언 요지, 공식 확인 사실과 시장 해석 구분
🧩 본문 구성
인물 공식 프로필 표 -> 최근 행보 타임라인 -> 공식 발표 vs 시장 전망 분리 정리
👉 CTA 문구
- AI 반도체 핵심 이슈를 다음 글에서도 이어서 확인해 보세요.
🔍 추천 롱테일 키워드
젠슨황 프로필, 엔비디아 젠슨황 방한 발언, 젠슨황 주요 경력
📌 발행 포인트
발언 원문 출처와 조사 기준일을 반드시 명시

🚀 실행 전략 정리
① 시즌 키워드(김장 재료, 수능 선물)는 피크 1주 전 선제 발행하세요.
② 인물 키워드(젠슨황)는 확인된 공식 출처 위주로 팩트체크형 구조를 유지하세요.

📅 다음 키워드 미리보기
🛂 ① 비짓재팬 웹
일본 출국 전 필수 등록 절차와 QR코드 변경 사항 사전 안내
✈️ ② 트립닷컴 할인코드
연말 항공·숙소 예약 시 프로모션 코드 적용 조건 및 유의사항 정리

---
본 메일은 정보통신망법에 의거하여 발송되었습니다.
수신거부 | 서울특별시 강남구
"""


def _build_mime_email(
    *,
    subject: str,
    sender: str,
    date_str: str,
    message_id: str,
    plain_body: str = "",
    html_body: str = "",
    charset: str = "utf-8",
) -> bytes:
    """테스트용 MIME 이메일 원문 바이트를 생성합니다."""
    if plain_body and html_body:
        msg = MIMEMultipart("alternative")
        msg.attach(MIMEText(plain_body, "plain", charset))
        msg.attach(MIMEText(html_body, "html", charset))
    elif html_body:
        msg = MIMEText(html_body, "html", charset)
    else:
        msg = MIMEText(plain_body, "plain", charset)

    msg["Subject"] = str(Header(subject, charset))
    msg["From"] = sender
    msg["Date"] = date_str
    if message_id:
        msg["Message-ID"] = message_id
    return msg.as_bytes()


def _make_test_settings(tmp_root: Path) -> config.Settings:
    """임시 디렉토리 기반 테스트용 `Settings` 인스턴스를 생성합니다."""
    return config.Settings(
        naver_id="tester@naver.com",
        naver_app_password="app-password-1234",
        imap_host="imap.naver.com",
        imap_port=993,
        imap_mailbox="INBOX",
        newsletter_sender="",
        newsletter_subject_keyword="",
        cloudinary_cloud_name="",
        cloudinary_api_key="",
        cloudinary_api_secret="",
        cloudinary_folder="naver-blog-thumbnails",
        blogger_blog_id="7203817485309739956",
        output_dir=tmp_root / "output",
        state_dir=tmp_root / "state",
    )


class ParseNewsletterContentTests(unittest.TestCase):
    """Stibee 뉴스레터 구조화 파서 및 Markdown 렌더링 테스트."""

    def test_parse_real_sample_separates_main_strategy_and_preview(self) -> None:
        parsed = mail_fetcher.parse_newsletter_content(
            raw_text=SAMPLE_NEWSLETTER_TEXT,
            subject="[주간 키워드 브리프] 11월 2주차",
            received_at="2026-11-10T08:00:00+09:00",
            message_id="<weekly-20261110@stibee.com>",
        )

        self.assertEqual(
            parsed["webview_url"],
            "https://event.stibee.com/v2/click/weekly-20261110",
        )
        self.assertIn("김장철과 수능 시즌", parsed["weekly_summary"])
        self.assertNotIn("김장 재료", parsed["weekly_summary"])

        main_keywords = parsed["main_keywords"]
        self.assertEqual(len(main_keywords), 3)
        self.assertEqual(
            [item["keyword"] for item in main_keywords],
            ["김장 재료", "수능 선물", "젠슨황"],
        )
        self.assertEqual([item["index"] for item in main_keywords], [1, 2, 3])
        self.assertEqual([item["emoji"] for item in main_keywords], ["🥬", "🎁", "💻"])
        self.assertEqual(
            [item["category_hint"] for item in main_keywords],
            ["guide", "compare", "person"],
        )

        kimchi = main_keywords[0]
        self.assertIn("절임배추 선택 기준", kimchi["sections"]["operation_points"])
        self.assertEqual(len(kimchi["sections"]["title_examples"]), 2)
        self.assertIn("10포기·20포기", kimchi["sections"]["body_structure"])
        self.assertEqual(len(kimchi["sections"]["cta_phrases"]), 2)
        self.assertEqual(
            kimchi["sections"]["longtail_keywords"],
            [
                "김장 배추 20포기 양념 비율",
                "절임배추 보관 방법",
                "김장 재료 준비 리스트",
            ],
        )
        self.assertIn("11월 둘째 주", kimchi["sections"]["publish_points"])

        exam_gift = main_keywords[1]
        self.assertEqual(
            exam_gift["sections"]["longtail_keywords"],
            [
                "수능 응원 선물 추천",
                "고3 수능 기프티콘 추천",
                "수능 D-7 선물 전달 시기",
            ],
        )

        strategy = parsed["execution_strategy"]
        self.assertIn("① 시즌 키워드", strategy)
        self.assertIn("② 인물 키워드", strategy)
        self.assertNotIn("비짓재팬 웹", strategy)

        preview = parsed["next_preview"]
        self.assertEqual(len(preview), 2)
        self.assertEqual(preview[0]["index"], 1)
        self.assertEqual(preview[0]["emoji"], "🛂")
        self.assertEqual(preview[0]["keyword"], "비짓재팬 웹")
        self.assertIn("QR코드", preview[0]["summary"])
        self.assertEqual(preview[1]["index"], 2)
        self.assertEqual(preview[1]["emoji"], "✈️")
        self.assertEqual(preview[1]["keyword"], "트립닷컴 할인코드")
        self.assertIn("프로모션 코드", preview[1]["summary"])
        self.assertNotIn("수신거부", preview[1]["summary"])

        markdown = mail_fetcher.render_brief_markdown(parsed)
        self.assertIn("# [주간 키워드 브리프] 11월 2주차", markdown)
        self.assertIn("## 📊 이번 주 핵심 포인트", markdown)
        self.assertIn("### 🥬 1. 김장 재료 (`guide`)", markdown)
        self.assertIn("## 🚀 실행 전략 정리", markdown)
        self.assertIn("## 📅 다음 키워드 미리보기", markdown)

    def test_parse_html_only_preserves_linebreaks_and_extracts_stibee_webview(self) -> None:
        html_doc = """
        <!DOCTYPE html>
        <html>
          <head>
            <style>.hidden { display: none; }</style>
            <title>뉴스레터</title>
          </head>
          <body>
            <table>
              <tr>
                <td><a href="https://stib.ee/short-web-view">웹에서 보기</a></td>
              </tr>
              <tr>
                <td>
                  <div><strong>📊 이번 주 핵심 포인트</strong></div>
                  <p>가을 여행 패스 검색이 급증하는 시기입니다.</p>
                </td>
              </tr>
              <tr>
                <td>
                  <h3>✈️ ① 오사카 주유패스</h3>
                  <p><strong>✅ 운영 포인트</strong><br>1일권·2일권 본전 계산표를 포함하세요.</p>
                  <p><strong>✍ 제목 예시</strong></p>
                  <ul>
                    <li>오사카 주유패스 1일권 vs 2일권, 본전 뽑는 루트 비교</li>
                  </ul>
                  <p><strong>🔍 추천 롱테일 키워드</strong>: 오사카 주유패스 가격, 오사카 여행 패스 추천</p>
                </td>
              </tr>
              <tr>
                <td>
                  <div><strong>🚀 실행 전략 정리</strong></div>
                  <p>① 출발 2주 전 예약 수요를 겨냥하세요.</p>
                </td>
              </tr>
              <tr>
                <td>
                  <div><strong>📅 다음 키워드 미리보기</strong></div>
                  <p>🛂 ① 일본 입국 준비 : 비짓재팬 웹 등록 체크리스트</p>
                </td>
              </tr>
              <tr>
                <td><a href="https://stib.ee/unsub">수신거부</a></td>
              </tr>
            </table>
          </body>
        </html>
        """
        parsed = mail_fetcher.parse_newsletter_content(
            raw_text="",
            raw_html=html_doc,
            subject="여행 키워드 브리프",
        )

        self.assertEqual(parsed["webview_url"], "https://stib.ee/short-web-view")
        self.assertEqual(parsed["weekly_summary"], "가을 여행 패스 검색이 급증하는 시기입니다.")
        self.assertEqual(len(parsed["main_keywords"]), 1)

        kw = parsed["main_keywords"][0]
        self.assertEqual(kw["keyword"], "오사카 주유패스")
        self.assertEqual(kw["emoji"], "✈️")
        self.assertEqual(kw["category_hint"], "travel")
        self.assertEqual(
            kw["sections"]["operation_points"],
            "1일권·2일권 본전 계산표를 포함하세요.",
        )
        self.assertEqual(
            kw["sections"]["title_examples"],
            ["오사카 주유패스 1일권 vs 2일권, 본전 뽑는 루트 비교"],
        )
        self.assertEqual(
            kw["sections"]["longtail_keywords"],
            ["오사카 주유패스 가격", "오사카 여행 패스 추천"],
        )

        self.assertEqual(
            parsed["execution_strategy"],
            "① 출발 2주 전 예약 수요를 겨냥하세요.",
        )
        self.assertEqual(len(parsed["next_preview"]), 1)
        self.assertEqual(parsed["next_preview"][0]["keyword"], "일본 입국 준비")
        self.assertEqual(
            parsed["next_preview"][0]["summary"],
            "비짓재팬 웹 등록 체크리스트",
        )


class HistoryAndFetchNewslettersTests(unittest.TestCase):
    """중복 방지 이력(history.json) 및 모킹된 IMAP 수집·필터·저장 테스트."""

    def test_history_roundtrip_and_dedupe_key_priority(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "state"
            self.assertEqual(mail_fetcher.load_history(state_dir), {})

            key_with_id = mail_fetcher.make_dedupe_key(
                message_id=" <msg-01@stibee.com> ",
                subject="제목 A",
                received_at="2026-11-10T08:00:00+09:00",
            )
            self.assertEqual(key_with_id, "<msg-01@stibee.com>")

            key_hash_1 = mail_fetcher.make_dedupe_key(
                message_id="",
                subject="제목 A",
                received_at="2026-11-10T08:00:00+09:00",
            )
            key_hash_2 = mail_fetcher.make_dedupe_key(
                message_id="",
                subject="제목 A",
                received_at="2026-11-10T08:00:00+09:00",
            )
            key_hash_diff = mail_fetcher.make_dedupe_key(
                message_id="",
                subject="제목 B",
                received_at="2026-11-10T08:00:00+09:00",
            )
            self.assertTrue(key_hash_1.startswith("hash:"))
            self.assertEqual(key_hash_1, key_hash_2)
            self.assertNotEqual(key_hash_1, key_hash_diff)

            history_data = {key_with_id: {"subject": "제목 A"}}
            saved_path = mail_fetcher.save_history(state_dir, history_data)
            self.assertEqual(saved_path, state_dir / "history.json")
            self.assertEqual(mail_fetcher.load_history(state_dir), history_data)

    def test_fetch_newsletters_requires_imap_settings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = _make_test_settings(Path(tmp))
            bad_settings = config.Settings(**{**settings.__dict__, "naver_app_password": ""})
            with self.assertRaises(ValueError):
                mail_fetcher.fetch_newsletters(bad_settings)

    def test_fetch_newsletters_filters_deduplicates_and_saves_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = _make_test_settings(Path(tmp))

            # UID 101: 오래된 Stibee 뉴스레터
            mail_101 = _build_mime_email(
                subject="[주간 키워드] 11월 1주차 브리프",
                sender=f"{Header('키워드랩', 'utf-8').encode()} <news@stibee.com>",
                date_str="Tue, 03 Nov 2026 08:00:00 +0900",
                message_id="<old-week@stibee.com>",
                plain_body=SAMPLE_NEWSLETTER_TEXT,
                charset="utf-8",
            )
            # UID 102: 일반 광고/카드사 메일 (기본 필터에서 제외되어야 함)
            mail_102 = _build_mime_email(
                subject="11월 카드 이용대금 명세서 안내",
                sender="카드사 <noreply@card.example.com>",
                date_str="Mon, 09 Nov 2026 10:00:00 +0900",
                message_id="<card-notice@card.example.com>",
                plain_body="이번 달 청구 금액을 확인해 주세요.",
            )
            # UID 103: 최신 Stibee 뉴스레터 (multipart/alternative: 평문 스텁 + HTML 본문)
            html_103 = """
            <html><body>
              <a href="https://event.stibee.com/v2/click/latest-103">웹에서 보기</a>
              <p>📊 이번 주 핵심 포인트</p>
              <p>연말정산과 김장 키워드 수요가 동시에 높아집니다.</p>
              <p>🥬 ① 김장 재료</p>
              <p>✅ 운영 포인트: 배추 포기 수 기준 계량표를 제공하세요.</p>
              <p>🚀 실행 전략 정리</p>
              <p>① 오전에 발행해 검색 노출을 선점하세요.</p>
              <p>📅 다음 키워드 미리보기</p>
              <p>🛂 ① 비짓재팬 웹: 입국 등록 방법 정리</p>
            </body></html>
            """
            mail_103 = _build_mime_email(
                subject="[주간 키워드] 11월 2주차 브리프",
                sender="키워드랩 <sender@example.com>",
                date_str="Tue, 10 Nov 2026 08:30:00 +0900",
                message_id="<latest-week@example.com>",
                plain_body="HTML을 지원하는 메일 클라이언트에서 확인하세요.",
                html_body=html_103,
            )

            uid_map = {
                "101": mail_101,
                "102": mail_102,
                "103": mail_103,
            }

            fake_imap = MagicMock()
            fake_imap.login.return_value = ("OK", [b"Logged in"])
            fake_imap.select.return_value = ("OK", [b"3"])

            def fake_uid(command: str, *args: object) -> tuple[str, list[object]]:
                cmd = command.lower()
                if cmd == "search":
                    return ("OK", [b"101 102 103"])
                if cmd == "fetch":
                    uid = str(args[0])
                    raw = uid_map[uid]
                    return ("OK", [(f"{uid} (UID {uid} BODY[] {{{len(raw)}}})".encode(), raw), b")"])
                raise AssertionError(f"Unexpected IMAP uid command: {command}")

            fake_imap.uid.side_effect = fake_uid
            fake_imap.logout.return_value = ("BYE", [b"Logout"])

            with patch("mail_fetcher.imaplib.IMAP4_SSL", return_value=fake_imap) as imap_cls:
                first_run = mail_fetcher.fetch_newsletters(settings, limit=5, scan_window=10)

            imap_cls.assert_called_once_with("imap.naver.com", 993)
            fake_imap.login.assert_called_once_with("tester", "app-password-1234")
            fake_imap.select.assert_called_once_with("INBOX", readonly=True)
            fake_imap.logout.assert_called_once()

            # 최신순(103 -> 101), 일반 메일(102)은 필터링됨
            self.assertEqual(len(first_run), 2)
            self.assertEqual([item["uid"] for item in first_run], ["103", "101"])

            latest = first_run[0]
            self.assertTrue(Path(latest["json_path"]).is_file())
            self.assertTrue(Path(latest["markdown_path"]).is_file())
            self.assertEqual(
                latest["parsed"]["webview_url"],
                "https://event.stibee.com/v2/click/latest-103",
            )
            self.assertEqual(latest["parsed"]["main_keywords"][0]["keyword"], "김장 재료")

            saved_json = json.loads(Path(latest["json_path"]).read_text(encoding="utf-8"))
            self.assertEqual(saved_json["subject"], "[주간 키워드] 11월 2주차 브리프")
            saved_md = Path(latest["markdown_path"]).read_text(encoding="utf-8")
            self.assertIn("# [주간 키워드] 11월 2주차 브리프", saved_md)

            history = mail_fetcher.load_history(settings.state_dir)
            self.assertIn("<latest-week@example.com>", history)
            self.assertIn("<old-week@stibee.com>", history)
            self.assertNotIn("<card-notice@card.example.com>", history)

            # 2회차 호출(include_seen=False): 이미 처리된 메일 건너뜀
            with patch("mail_fetcher.imaplib.IMAP4_SSL", return_value=fake_imap):
                second_run = mail_fetcher.fetch_newsletters(settings, limit=5, include_seen=False)
            self.assertEqual(second_run, [])

            # include_seen=True + subject_filter + limit=1 적용 검증
            with patch("mail_fetcher.imaplib.IMAP4_SSL", return_value=fake_imap):
                filtered_run = mail_fetcher.fetch_newsletters(
                    settings,
                    limit=1,
                    subject_filter="11월 1주차",
                    include_seen=True,
                )
            self.assertEqual(len(filtered_run), 1)
            self.assertEqual(filtered_run[0]["uid"], "101")
            self.assertEqual(len(filtered_run[0]["parsed"]["main_keywords"]), 3)

    def test_charset_fallback_decodes_cp949_and_euc_kr_via_imap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = _make_test_settings(Path(tmp))

            # 선언 charset이 누락되었거나 잘못된 cp949/euc-kr 본문 디코딩 검증
            cp949_body = (
                "이번 주 핵심 포인트\n"
                "김장철 핵심 요약입니다.\n\n"
                "① 김장 재료\n"
                "운영 포인트: 뷁처럼 cp949 확장 한글도 정상 디코딩됩니다.\n"
            ).encode("cp949")
            euc_kr_subject = Header("주간 키워드 브리프", "euc-kr").encode().encode("ascii")
            raw_msg = (
                b"From: Stibee <news@stibee.com>\r\n"
                b"Subject: " + euc_kr_subject + b"\r\n"
                b"Date: Wed, 11 Nov 2026 09:00:00 +0900\r\n"
                b"Message-ID: <cp949-test@stibee.com>\r\n"
                b"Content-Type: text/plain; charset=euc-kr\r\n"
                b"Content-Transfer-Encoding: 8bit\r\n"
                b"\r\n"
                + cp949_body
            )

            fake_imap = MagicMock()
            fake_imap.login.return_value = ("OK", [b"Logged in"])
            fake_imap.select.return_value = ("OK", [b"1"])
            fake_imap.uid.side_effect = [
                ("OK", [b"201"]),
                ("OK", [(b"201 (UID 201 BODY[] {100})", raw_msg), b")"]),
            ]
            fake_imap.logout.return_value = ("BYE", [b"Logout"])

            with patch("mail_fetcher.imaplib.IMAP4_SSL", return_value=fake_imap):
                results = mail_fetcher.fetch_newsletters(
                    settings,
                    sender_filter="stibee.com",
                    scan_window=5,
                )

            self.assertEqual(len(results), 1)
            parsed = results[0]["parsed"]
            self.assertEqual(parsed["subject"], "주간 키워드 브리프")
            self.assertEqual(parsed["main_keywords"][0]["keyword"], "김장 재료")
            self.assertIn("뷁처럼", parsed["main_keywords"][0]["raw_section"])


if __name__ == "__main__":
    unittest.main()
