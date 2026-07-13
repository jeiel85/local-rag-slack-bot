"""Slack Socket Mode 봇 엔트리포인트."""
import logging
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

from config import config, validate_config
from src.rag.pipeline import RagPipeline
from src.slack.handlers import register_handlers


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s | %(message)s")
    errors = validate_config(require_slack=True)
    if errors:
        raise SystemExit("설정 오류:\n- " + "\n- ".join(errors))

    app = App(token=config.slack_bot_token)
    pipeline = RagPipeline()
    register_handlers(app, pipeline)

    mode = "로컬" if config.llm_backend == "ollama" else "OpenAI 생성 + 로컬 임베딩"
    print(f"⚡ {config.bot_name} 시작 (Socket Mode / {mode})")
    SocketModeHandler(app, config.slack_app_token).start()


if __name__ == "__main__":
    main()
