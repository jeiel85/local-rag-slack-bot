"""슬랙 채널 과거 메시지 추출기.

채널의 메시지와 스레드 답변을 끌어와, 스레드(질문-답변) 단위 텍스트로 묶는다.

필요한 봇 스코프: channels:history (공개), groups:history (비공개), channels:read
그리고 봇이 해당 채널에 '초대'되어 있어야 한다.

주의: 슬랙 대화는 잡담/중복/미해결/오답이 섞여 있다.
      품질을 높이려면 아래 export 후 md 파일을 한 번 손보거나,
      SLACK_EXPORT_RESOLVED_ONLY=true 또는 --resolved-only로 해결 리액션 스레드만 채택할 수 있다.
"""
import html
import http.client
import re
import time
import urllib.error

from slack_sdk import WebClient
from slack_sdk.http_retry.builtin_handlers import (
    ConnectionErrorRetryHandler,
    RateLimitErrorRetryHandler,
)

from config import config
from src.security.pii import mask_pii

# 대용량 추출 중 흔한 네트워크 단절 계열(429와 별개) — 직접 재시도 대상
_NET_ERRORS = (
    http.client.HTTPException,   # IncompleteRead, RemoteDisconnected 등
    urllib.error.URLError,
    ConnectionError,
    TimeoutError,
    OSError,
)


def _call_with_retry(fn, *, tries: int = 5, **kwargs):
    """슬랙 API 호출을 네트워크 불안정에 견디게 감싼다.

    RateLimitErrorRetryHandler는 429만 다룬다. 수천 건 replies 호출 중 한 번이라도
    IncompleteRead/연결 끊김이 나면 추출 전체가 죽으므로, 네트워크 계열은 여기서
    지수 백오프로 재시도한다(권한 오류 등 비네트워크 예외는 즉시 전파).
    """
    for attempt in range(tries):
        try:
            return fn(**kwargs)
        except _NET_ERRORS:
            if attempt == tries - 1:
                raise
            time.sleep(min(2 ** attempt, 30))


# 슬랙 특수 마크업 정리용 정규식
_MENTION = re.compile(r"<@[UW][A-Z0-9]+>")               # 유저 멘션 <@U123>
_BROADCAST = re.compile(r"<!(?:channel|here|everyone)>")  # <!channel> 등
_CHAN_NAMED = re.compile(r"<#[CG][A-Z0-9]+\|([^>]+)>")    # <#C123|이름> -> #이름
_CHAN_BARE = re.compile(r"<#[CG][A-Z0-9]+>")              # <#C123> -> 제거
_LINK_NAMED = re.compile(r"<(https?://[^>|]+)\|([^>]+)>")  # <url|텍스트> -> 텍스트
_LINK_BARE = re.compile(r"<(https?://[^>]+)>")            # <url> -> url
_WS = re.compile(r"[ \t]{2,}")
_NL = re.compile(r"\n{3,}")

# 개인정보 마스킹은 src.security.pii.mask_pii를 공통 사용한다.


def clean_slack_text(text: str) -> str:
    """슬랙 특수 마크업을 사람이 읽는 형태로 정리한다.

    멘션(<@U..>)·브로드캐스트(<!channel>)·채널/URL 링크·HTML 엔티티(&amp; 등)를
    정리해 RAG 인덱싱 노이즈를 줄인다. user ID 노출도 방지.
    """
    if not text:
        return text
    text = _MENTION.sub("", text)
    text = _BROADCAST.sub("", text)
    text = _CHAN_NAMED.sub(r"#\1", text)
    text = _CHAN_BARE.sub("", text)
    text = _LINK_NAMED.sub(r"\2", text)
    text = _LINK_BARE.sub(r"\1", text)
    text = html.unescape(text)
    text = _WS.sub(" ", text)
    text = _NL.sub("\n\n", text)
    return mask_pii(text.strip())  # 마지막에 PII 마스킹(학습·외부전송 노출 방지)


_DUMP_MARKER = "************** 로드된 어셈블리"


def _compact_dump(text: str) -> str:
    """.NET 예외 덤프의 '로드된 어셈블리' 목록(수십 줄 노이즈)을 잘라낸다.

    예외 타입·호출 스택 앞부분은 진단에 유용하므로 남기고, 어셈블리 버전 나열만 제거.
    """
    idx = text.find(_DUMP_MARKER)
    if idx > 0:
        return text[:idx].rstrip() + "\n(…로드된 어셈블리 목록 생략…)"
    return text


def export_channel(
    channel_id: str,
    oldest: str | None = None,
    *,
    resolved_only: bool | None = None,
    resolved_reactions: set[str] | None = None,
) -> list[dict]:
    # 레이트리밋(429) + 연결 끊김 자동 재시도 — 대용량 채널 추출 중 끊김 방지
    client = WebClient(
        token=config.slack_bot_token,
        retry_handlers=[
            RateLimitErrorRetryHandler(max_retry_count=5),
            ConnectionErrorRetryHandler(max_retry_count=5),
        ],
    )
    threads: list[dict] = []
    cursor = None
    page = 0
    skip_noreply = 0   # 답글 없는 단독 제보/메모(잡음) 제외 수
    skip_short = 0     # 정제 후 단편 제외 수
    min_len = 30
    require_resolved = config.slack_export_resolved_only if resolved_only is None else resolved_only
    accepted_reactions = resolved_reactions or set(config.slack_resolved_reactions)
    skip_unresolved = 0

    while True:
        resp = _call_with_retry(
            client.conversations_history,
            channel=channel_id, limit=200, cursor=cursor, oldest=oldest,
        )
        page += 1
        for msg in resp.get("messages", []):
            if msg.get("subtype"):  # 입퇴장 등 시스템 메시지 스킵
                continue

            # 다듬기 ①: 답글 없는 단독 메시지(제보/메모)는 제외 — 실제 Q&A/논의만 학습
            if not msg.get("reply_count"):
                skip_noreply += 1
                continue

            # 스레드 부모+답변을 하나의 Q&A 덩어리로 합친다
            replies = _call_with_retry(
                client.conversations_replies,
                channel=channel_id, ts=msg.get("thread_ts", msg["ts"]),
            )
            reply_messages = replies.get("messages", [])
            if require_resolved:
                reaction_names = {
                    reaction.get("name")
                    for item in reply_messages
                    for reaction in item.get("reactions", [])
                    if reaction.get("name")
                }
                if not (reaction_names & accepted_reactions):
                    skip_unresolved += 1
                    continue
            text = "\n".join(m.get("text", "") for m in reply_messages)

            text = clean_slack_text(text)
            text = _compact_dump(text)  # 다듬기 ②: .NET 어셈블리 덤프 압축
            # 다듬기 ③: 정제 후 너무 짧은 단편은 제외
            if len(text.strip()) < min_len:
                skip_short += 1
                continue

            threads.append({"text": text, "ts": msg["ts"]})

        print(f"  추출 중… {page}페이지 (누적 {len(threads)}, 단독 {skip_noreply}, 단편 {skip_short}, 미해결 {skip_unresolved})", flush=True)
        cursor = resp.get("response_metadata", {}).get("next_cursor")
        if not cursor:
            break

    print(f"  다듬기 결과: 채택 {len(threads)} / 단독 제외 {skip_noreply} / 단편 제외 {skip_short} / 미해결 제외 {skip_unresolved}", flush=True)
    return threads
