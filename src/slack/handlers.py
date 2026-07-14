"""Slack 이벤트 핸들러.

접근제어, 중복 이벤트 방지, 제한된 worker pool, 회전 로그, 피드백 수집을 담당한다.
"""
from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from logging.handlers import RotatingFileHandler

from slack_bolt import App

from config import config
from src.ingest.slack_exporter import clean_slack_text
from src.rag.pipeline import RagPipeline
from src.security.access import is_admin, safe_log_id, slack_access_allowed
from src.security.pii import mask_pii
from src.slack.event_store import cleanup_older_than, is_duplicate
from src.slack.rate_limiter import RateLimiter

_STATUS_KEYWORDS = {"ping", "핑", "status", "상태", "헬스", "헬스체크", "살아있니", "/ping", "/status"}
_QA_LOG = os.path.join("data", "logs", "qa.log")
_FEEDBACK_LOG = os.path.join("data", "logs", "feedback.log")
_ERROR_LOG = os.path.join("data", "logs", "errors.log")
_NEG_REACTIONS = {"-1", "thumbsdown", "thumbsdown_face"}


def _file_logger(name: str, path: str) -> logging.Logger:
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger
    os.makedirs(os.path.dirname(path), exist_ok=True)
    handler = RotatingFileHandler(
        path,
        maxBytes=config.log_max_bytes,
        backupCount=config.log_backup_count,
        encoding="utf-8",
    )
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.setLevel(logging.INFO)
    logger.propagate = False
    logger.addHandler(handler)
    return logger


_QA_LOGGER = _file_logger("rag.qa", _QA_LOG)
_FEEDBACK_LOGGER = _file_logger("rag.feedback", _FEEDBACK_LOG)
_ERROR_LOGGER = _file_logger("rag.errors", _ERROR_LOG)


def _fmt_duration(seconds: float) -> str:
    total = int(round(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}시간 {minutes}분 {secs}초"
    if minutes:
        return f"{minutes}분 {secs}초"
    return f"{seconds:.1f}초"


def _one_line(text: str, limit: int) -> str:
    return " ".join(mask_pii(text or "").split())[:limit]


def _log_qa(user: str | None, channel: str | None, question: str, answer: str, elapsed: float) -> None:
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    _QA_LOGGER.info(
        "[%s] %s@%s | Q: %s | A: %s | %.1f초",
        timestamp,
        safe_log_id(user),
        safe_log_id(channel),
        _one_line(question, 120),
        _one_line(answer, 180),
        elapsed,
    )


def _log_feedback(user: str | None, channel: str | None, ts: str, answer: str) -> None:
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    _FEEDBACK_LOGGER.info(
        "[%s] 👎 %s@%s | ts=%s | A: %s",
        timestamp,
        safe_log_id(user),
        safe_log_id(channel),
        safe_log_id(ts),
        _one_line(answer, 220),
    )


def _augment_with_thread(client, event: dict, question: str, max_chars: int = 2000) -> str:
    try:
        response = client.conversations_replies(
            channel=event.get("channel"),
            ts=event.get("thread_ts"),
            limit=50,
        )
        current_ts = event.get("ts")
        parts: list[str] = []
        for message in response.get("messages", []):
            if message.get("ts") == current_ts or message.get("bot_id"):
                continue
            text = clean_slack_text(message.get("text", "")).strip()
            if text:
                parts.append(text)
        context = "\n".join(parts)[:max_chars]
        if context:
            return f"[요청]\n{question}\n\n[이 스레드의 대화 맥락]\n{context}"
    except Exception:  # noqa: BLE001
        pass
    return question


def register_handlers(app: App, pipeline: RagPipeline) -> None:
    cleanup_older_than(config.event_store_retention_days)

    executor = ThreadPoolExecutor(max_workers=config.worker_count, thread_name_prefix="rag-worker")
    capacity = threading.BoundedSemaphore(config.worker_count + config.worker_queue_size)
    limiter = RateLimiter()

    try:
        auth = app.client.auth_test()
        bot_user_id = auth.get("user_id")
        bot_id = auth.get("bot_id")
    except Exception:  # noqa: BLE001
        bot_user_id = None
        bot_id = None

    def denied(say, thread_ts: str | None) -> None:
        say("⛔ 이 봇을 사용할 권한이 없습니다. 관리자에게 사용자·채널 허용 목록 등록을 요청해 주세요.", thread_ts=thread_ts)

    def answer_job(
        question: str,
        say,
        started: float,
        user: str | None,
        channel: str | None,
        thread_ts: str | None,
    ) -> None:
        try:
            answer = pipeline.answer(
                question,
                user_id=user,
                channel_id=channel,
                admin=is_admin(user),
            )
            elapsed = time.monotonic() - started
            say(f"{answer}\n\n_⏱️ 응답 시간 {_fmt_duration(elapsed)}_", thread_ts=thread_ts)
            _log_qa(user, channel, question, answer, elapsed)
        except Exception as exc:  # noqa: BLE001
            elapsed = time.monotonic() - started
            incident = uuid.uuid4().hex[:10]
            _ERROR_LOGGER.exception(
                "[%s] incident=%s user=%s channel=%s error=%s",
                time.strftime("%Y-%m-%d %H:%M:%S"),
                incident,
                safe_log_id(user),
                safe_log_id(channel),
                mask_pii(str(exc)),
            )
            say(
                f"⚠️ 답변 생성 중 오류가 발생했습니다. 잠시 후 다시 시도해 주세요. "
                f"(오류 ID: `{incident}`, {_fmt_duration(elapsed)})",
                thread_ts=thread_ts,
            )
            _log_qa(user, channel, question, f"[오류 ID {incident}]", elapsed)
        finally:
            capacity.release()
            limiter.release_concurrency(user)

    def status_reply() -> str:
        health = pipeline.health()
        if health.get("ollama_ok") and health.get("chunks", 0) > 0:
            index_line = f"• 활성 인덱스: {health.get('chunks')}청크"
            domains = health.get("domains")
            if domains:
                per_domain = ", ".join(f"{name} {info.get('chunks', '?')}청크" for name, info in sorted(domains.items()))
                index_line = f"• 활성 인덱스(도메인별): {per_domain}"
            else:
                activated = str(health.get("activated_at") or "?")
                if activated != "?":
                    activated = activated[:19].replace("T", " ") + " UTC"
                index_line += f" / 갱신 {activated}"
            return (
                f"✅ {config.bot_name} 정상 동작 중입니다. (v{health.get('version', '?')})\n"
                f"• 생성: {health['chat_model']} ({health['backend']})\n"
                f"• 임베딩: {health['embed_model']} (ollama)\n"
                f"{index_line}"
            )
        return (
            "⚠️ 봇 프로세스는 실행 중이지만 임베딩 서버 또는 인덱스 상태가 비정상입니다.\n"
            f"• 인덱스: {health.get('chunks')}청크\n"
            "관리자는 Ollama와 data/chroma 상태를 확인해 주세요."
        )

    def handle_query(
        question: str,
        say,
        user: str | None,
        channel: str | None,
        thread_ts: str | None,
        *,
        is_dm: bool,
    ) -> None:
        if not slack_access_allowed(user, channel, is_dm=is_dm):
            denied(say, thread_ts)
            return
        started = time.monotonic()
        normalized = question.strip().lower().rstrip("?!.~ ").strip()
        if normalized in _STATUS_KEYWORDS:
            say(status_reply(), thread_ts=thread_ts)
            return
        if not limiter.allow(user, admin=is_admin(user)):
            say("⏳ 질문이 너무 잦습니다. 잠시 후 다시 시도해 주세요.", thread_ts=thread_ts)
            return
        if not limiter.try_acquire_concurrency(user):
            say("⏳ 이미 처리 중인 질문이 있습니다. 완료 후 다시 시도해 주세요.", thread_ts=thread_ts)
            return
        if not capacity.acquire(blocking=False):
            limiter.release_concurrency(user)
            say(
                "⏳ 현재 처리 대기열이 가득 찼습니다. 잠시 후 다시 질문해 주세요.",
                thread_ts=thread_ts,
            )
            return
        say("🔎 자료를 찾는 중입니다…", thread_ts=thread_ts)
        try:
            executor.submit(answer_job, question, say, started, user, channel, thread_ts)
        except Exception:  # noqa: BLE001
            limiter.release_concurrency(user)
            capacity.release()
            raise

    @app.event("app_mention")
    def handle_mention(event, say, client):
        if is_duplicate(event.get("client_msg_id") or event.get("ts")):
            return
        thread_ts = event.get("thread_ts") or event.get("ts")
        user = event.get("user")
        channel = event.get("channel")
        if not slack_access_allowed(user, channel, is_dm=False):
            denied(say, thread_ts)
            return
        text = event.get("text", "")
        question = text.split(">", 1)[-1].strip() if ">" in text else text.strip()
        if not question:
            say("질문을 입력해 주세요. 예) `@봇 대상과 증상을 포함한 질문`", thread_ts=thread_ts)
            return
        if event.get("thread_ts"):
            question = _augment_with_thread(client, event, question)
        handle_query(question, say, user, channel, thread_ts, is_dm=False)

    @app.event("message")
    def handle_dm(event, say):
        if event.get("bot_id") or event.get("subtype") or event.get("channel_type") != "im":
            return
        if is_duplicate(event.get("client_msg_id") or event.get("ts")):
            return
        question = event.get("text", "").strip()
        if question:
            handle_query(
                question,
                say,
                event.get("user"),
                event.get("channel"),
                event.get("thread_ts"),
                is_dm=True,
            )

    @app.event("reaction_added")
    def handle_reaction(event, client):
        if event.get("reaction") not in _NEG_REACTIONS:
            return
        item = event.get("item") or {}
        if item.get("type") != "message":
            return
        channel, ts = item.get("channel"), item.get("ts")
        try:
            response = client.conversations_replies(channel=channel, ts=ts, limit=200)
            target = next((m for m in response.get("messages", []) if m.get("ts") == ts), None)
            if not target:
                return
            own_message = target.get("user") == bot_user_id or (bot_id and target.get("bot_id") == bot_id)
            if not own_message:
                return
            _log_feedback(event.get("user"), channel, ts, clean_slack_text(target.get("text", "")))
        except Exception:  # noqa: BLE001
            pass

    @app.event("app_home_opened")
    def handle_home_opened(event, client):
        user = event.get("user")
        try:
            if not slack_access_allowed(user, None, is_dm=True):
                blocks = [
                    {"type": "header", "text": {"type": "plain_text", "text": f"🤖 {config.bot_name}"}},
                    {"type": "section", "text": {"type": "mrkdwn", "text": "⛔ 현재 계정은 사용 허용 목록에 없습니다."}},
                ]
                client.views_publish(user_id=user, view={"type": "home", "blocks": blocks})
                return
            health = pipeline.health()
            chunks = health.get("chunks", "?")
            status = "🟢 정상 동작 중" if health.get("ollama_ok") else "🟡 점검 필요"
            activated = str(health.get("activated_at") or "?")
            if activated != "?":
                activated = activated[:10]
            blocks = [
                {"type": "header", "text": {"type": "plain_text", "text": f"🤖 {config.bot_name}", "emoji": True}},
                {"type": "section", "text": {"type": "mrkdwn", "text": "*사내 문서 기반 Q&A 봇*입니다. 허용된 문서만 검색하고 검증된 출처 목록을 함께 표시합니다."}},
                {"type": "divider"},
                {"type": "section", "text": {"type": "mrkdwn", "text": "*💬 질문 작성 팁*\n• 대상, 증상, 발생 상황을 함께 적어주세요\n• 스레드에서 멘션하면 앞선 대화 맥락도 함께 검색합니다"}},
                {"type": "section", "text": {"type": "mrkdwn", "text": "*🛠 알아두면 좋아요*\n• `상태`로 동작 상태를 확인할 수 있습니다\n• 부정확한 답변에 👎를 누르면 담당자 품질 리포트에 기록됩니다"}},
            ]
            if config.slack_workspace and config.slack_channel_id:
                blocks.append({
                    "type": "actions",
                    "elements": [{
                        "type": "button",
                        "text": {"type": "plain_text", "text": "📋 학습 채널 열기", "emoji": True},
                        "url": f"https://{config.slack_workspace}.slack.com/archives/{config.slack_channel_id}",
                    }],
                })
            blocks.extend([
                {"type": "divider"},
                {"type": "context", "elements": [{"type": "mrkdwn", "text": f"📚 활성 인덱스 *{chunks}*청크 · {status} · 마지막 활성화 {activated}"}]},
            ])
            client.views_publish(user_id=user, view={"type": "home", "blocks": blocks})
        except Exception:  # noqa: BLE001
            pass
