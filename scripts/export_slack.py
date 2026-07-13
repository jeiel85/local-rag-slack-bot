"""Slack 채널 과거 스레드를 Markdown으로 추출한다.

전체 추출과 증분 병합을 지원한다. 증분 모드는 최근 체크포인트보다 일정 기간 앞에서
다시 읽어 늦게 달린 답글을 일부 보완하며, 기존 파일과 ts 기준으로 병합한다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from config import config  # noqa: E402
from src.ingest.slack_exporter import export_channel  # noqa: E402

_THREAD_HEADER = re.compile(r"^## (\d{10}\.\d+)\s*$", re.MULTILINE)


def _parse_oldest(raw: str | None) -> str | None:
    if not raw:
        return None
    try:
        parsed = dt.datetime.strptime(raw, "%Y-%m-%d")
        return str(parsed.timestamp())
    except ValueError:
        float(raw)  # 잘못된 ts면 ValueError를 그대로 알린다.
        return raw


def _read_existing(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8", errors="replace")
    matches = list(_THREAD_HEADER.finditer(text))
    result: dict[str, str] = {}
    for index, match in enumerate(matches):
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        result[match.group(1)] = text[start:end].strip()
    return result


def _write_atomic(path: Path, channel_id: str, threads: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = [f"# 슬랙 채널 {channel_id} 추출본\n"]
    for timestamp in sorted(threads, key=float):
        content.append(f"## {timestamp}\n\n{threads[timestamp].strip()}\n")
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write("\n".join(content).rstrip() + "\n")
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def _checkpoint_path(channel_id: str) -> Path:
    return Path("data") / "state" / f"slack_export_{channel_id}.json"


def _load_checkpoint(channel_id: str) -> float | None:
    try:
        raw = json.loads(_checkpoint_path(channel_id).read_text(encoding="utf-8"))
        return float(raw["latest_parent_ts"])
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None


def _save_checkpoint(channel_id: str, latest: float) -> None:
    path = _checkpoint_path(channel_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps({"latest_parent_ts": latest, "updated_at": dt.datetime.now(dt.timezone.utc).isoformat()}, indent=2),
        encoding="utf-8",
    )
    os.replace(tmp, path)


def main() -> int:
    parser = argparse.ArgumentParser(description="Slack 스레드 추출")
    parser.add_argument("channel_id")
    parser.add_argument("start", nargs="?", help="전체 추출 시작 날짜(YYYY-MM-DD) 또는 Unix ts")
    parser.add_argument("--incremental", action="store_true", help="기존 파일과 병합하고 체크포인트 사용")
    parser.add_argument("--resolved-only", action="store_true", help="해결 리액션이 있는 스레드만 채택")
    parser.add_argument("--out-dir", default=os.getenv("EXPORT_OUT_DIR", config.documents_path))
    args = parser.parse_args()

    out_path = Path(args.out_dir) / f"slack_{args.channel_id}.md"
    existing = _read_existing(out_path) if args.incremental else {}
    oldest = _parse_oldest(args.start)

    if args.incremental and oldest is None:
        checkpoint = _load_checkpoint(args.channel_id)
        if checkpoint is None and existing:
            checkpoint = max(float(ts) for ts in existing)
        if checkpoint is not None:
            overlap = max(0, config.slack_export_overlap_days) * 86400
            oldest = str(max(0.0, checkpoint - overlap))
            print(f"증분 추출: 체크포인트 {checkpoint} / 겹침 {config.slack_export_overlap_days}일 / oldest={oldest}")

    threads = export_channel(
        args.channel_id,
        oldest=oldest,
        resolved_only=True if args.resolved_only else None,
    )
    if not threads:
        if args.incremental:
            print("새로 병합할 스레드가 없습니다. 기존 파일을 유지합니다.")
            return 0
        print("⚠️ 추출된 스레드가 0개 — 기존 파일을 덮지 않습니다.")
        return 1

    merged = dict(existing)
    for item in threads:
        merged[str(item["ts"])] = str(item["text"]).strip()
    _write_atomic(out_path, args.channel_id, merged)
    latest = max(float(item["ts"]) for item in threads)
    _save_checkpoint(args.channel_id, latest)

    print(f"이번 추출 {len(threads)}개 / 병합 결과 {len(merged)}개 → {out_path}")
    print("이제 'python scripts/ingest.py'로 인덱싱하세요.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
