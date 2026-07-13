"""일일 질의응답 리포트 — 답변 품질 개선 루프.

data/logs/qa.log(질의응답 로그)를 분석해 '막힌 질문(관련 자료 없음)'을 찾고,
LLM이 학습 갭 보강 제안을 달아 담당자에게 슬랙 DM으로 보낸다.
새벽 스케줄러(qa_report.ps1)가 매일 실행한다.

실사용 질문 → 막힌 질문 수집 → 자료 보강 → 재학습으로 이어지는 선순환을 만든다.
"""
import datetime
import os
import re
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from config import config  # noqa: E402

QA_LOG = os.path.join("data", "logs", "qa.log")
FEEDBACK_LOG = os.path.join("data", "logs", "feedback.log")
SLACK_USER = config.report_slack_user
# 봇이 '근거 없음'으로 답했음을 나타내는 표지(= 학습 갭 후보)
NO_ANSWER = ("확인되지 않", "찾지 못", "확인할 수 없")
_GUIDE_MARK = "사내 문서 기반 Q&A 봇입니다"      # 봇 자기소개(_GUIDE) 응답 표지 — 긴 질문에 뜨면 필터 오분류 의심
_FALLBACK_MARK = "비슷한 사례"  # 폴백(유사 사례 링크) 응답 표지 — 직답 없음(자료 보강 후보)
_LINE = re.compile(
    r"\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\] (\S+?)@(\S+?) \| Q: (.*?) \| A: (.*?) \| [\d.]+초\s*$"
)
_FB_LINE = re.compile(
    r"\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\] 👎 (\S+?)@(\S+?) \| ts=(\S+) \| A: (.*)$"
)


def log(m: str) -> None:
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {m}", flush=True)



def _log_paths(base: str) -> list[str]:
    """현재 로그와 회전 백업을 오래된 순서로 반환한다."""
    paths = [f"{base}.{i}" for i in range(config.log_backup_count, 0, -1)]
    paths.append(base)
    return [path for path in paths if os.path.exists(path)]

def parse_recent(hours: int = 24) -> list[dict]:
    """qa.log에서 최근 N시간 질의응답을 파싱한다."""
    cutoff = time.time() - hours * 3600
    rows = []
    for path in _log_paths(QA_LOG):
        with open(path, encoding="utf-8") as f:
            for line in f:
                m = _LINE.match(line)
                if not m:
                    continue
                try:
                    ts = time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"))
                except Exception:  # noqa: BLE001
                    continue
                if ts < cutoff:
                    continue
                rows.append({"time": m.group(1), "user": m.group(2),
                             "q": m.group(4).strip(), "a": m.group(5).strip()})
    return rows


def parse_feedback(hours: int = 24) -> list[dict]:
    """feedback.log 에서 최근 N시간 👎(불만족 답변)를 파싱한다."""
    cutoff = time.time() - hours * 3600
    rows = []
    for path in _log_paths(FEEDBACK_LOG):
        with open(path, encoding="utf-8") as f:
            for line in f:
                m = _FB_LINE.match(line)
                if not m:
                    continue
                try:
                    ts = time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"))
                except Exception:  # noqa: BLE001
                    continue
                if ts < cutoff:
                    continue
                rows.append({"time": m.group(1), "user": m.group(2), "answer": m.group(5).strip()})
    return rows


def llm_suggest(unanswered: list[dict]) -> str:
    """막힌 질문들을 LLM에게 보내 보강 제안을 받는다(잡담은 무시 분류)."""
    try:
        from src.providers import get_llm
        qs = "\n".join(f"- {r['q'][:120]}" for r in unanswered[:25])
        sysmsg = "당신은 사내 RAG 챗봇의 품질 개선 분석가입니다. 한국어로 간결하게 답합니다."
        usr = (
            "아래는 챗봇이 '관련 자료 없음'으로 답한 질문들입니다.\n"
            "① 단순 잡담/인사/오타/봇 테스트는 '무시'로 분류하고,\n"
            "② 실제 업무 질문만 주제별로 묶어 어떤 자료(FAQ/트러블슈팅/시스템)를\n"
            "보강하면 좋을지 3개 이내로 우선순위와 함께 제안하세요.\n\n"
            f"{qs}"
        )
        return get_llm().chat(sysmsg, usr).strip()
    except Exception as e:  # noqa: BLE001
        return f"(LLM 제안 생략: {e})"


def notify(msg: str) -> None:
    """담당자 DM으로 리포트 발송(im:write 없어 기존 DM 채널을 찾아 발송)."""
    try:
        from slack_sdk import WebClient
        wc = WebClient(token=config.slack_bot_token)
        ims = wc.conversations_list(types="im", limit=200)["channels"]
        dm = next((x for x in ims if x.get("user") == SLACK_USER), None)
        if dm:
            wc.chat_postMessage(channel=dm["id"], text=msg)
            log("슬랙 DM 발송")
        else:
            log("DM 채널 못 찾음")
    except Exception as e:  # noqa: BLE001
        log(f"슬랙 통보 실패: {e}")


def main() -> None:
    rows = parse_recent(24)
    today = datetime.date.today().isoformat()
    if not rows:
        notify(f"📊 {config.bot_name} 일일 리포트 ({today})\n지난 24시간 들어온 질문이 없습니다.")
        log("질문 없음")
        return
    total = len(rows)
    # 응답 패턴으로 분류(사람이 qa.log 눈으로 보던 진단을 자동화):
    #  - misroute: 긴 질문(스레드 요청 등)인데 봇 자기소개로 답함 → 필터/코드 오분류 의심(버그)
    #  - fallback: '유사 사례'만 제공(직답 없음) → FAQ화하면 답할 수 있는 자료 보강 후보
    #  - vague:    게이트 차단('못 찾음') → 모호하거나 무관한 질문
    misroute = [r for r in rows if _GUIDE_MARK in r["a"] and len(r["q"]) > 15]
    fallback = [r for r in rows if _FALLBACK_MARK in r["a"]]
    vague = [r for r in rows
             if any(k in r["a"] for k in NO_ANSWER) and _FALLBACK_MARK not in r["a"]]
    gap = fallback + vague  # 자료/검색 관점에서 막힌 질문
    answered = total - len(misroute) - len(gap)

    stat = f"• 최근 24시간: 질문 {total}건 / 정상 {answered}건 / 막힘 {len(gap)}건"
    if misroute:
        stat += f" / ⚠️오분류 *{len(misroute)}건*"
    lines = [f"📊 *{config.bot_name} 일일 리포트* ({today})", stat]

    if misroute:
        lines.append("\n⚠️ *가이드 오분류 의심 — 필터/코드 점검 필요* (긴 질문인데 봇 자기소개로 응답):")
        for r in misroute[:6]:
            lines.append(f"  • {r['q'][:60]}")
    if fallback:
        lines.append(f"\n🟡 *자료 보강 후보 {len(fallback)}건* (유사 사례만 — FAQ화하면 직답 가능):")
        for r in fallback[:8]:
            lines.append(f"  • {r['q'][:60]}")
    if vague:
        lines.append(f"\n*모호·무관 질문 {len(vague)}건* (게이트 차단):")
        for r in vague[:6]:
            lines.append(f"  • {r['q'][:60]}")
    if gap:
        lines.append("\n*🤖 보강 제안:*")
        lines.append(llm_suggest(gap))
    if not (misroute or gap):
        lines.append("\n막힌 질문 없음 — 잘 답하고 있습니다 👍")

    # 👎 불만족 답변(오답 후보) — '관련 자료 없음'으로는 안 잡히는 그럴듯한 오답까지 사람 눈에
    feedback = parse_feedback(24)
    if feedback:
        lines.append(f"\n*👎 불만족 표시된 답변 {len(feedback)}건 (오답 점검 필요):*")
        for r in feedback[:8]:
            lines.append(f"  • {r['answer'][:70]}")

    notify("\n".join(lines))
    log(f"리포트 완료: 질문 {total} / 정상 {answered} / 막힘 {len(gap)} / 오분류 {len(misroute)} / 👎 {len(feedback)}")


if __name__ == "__main__":
    main()
