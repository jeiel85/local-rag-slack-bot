"""운영 전 설정/의존성/로컬 서비스 사전 점검."""
from __future__ import annotations

import importlib
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from config import __version__, config, validate_config  # noqa: E402
from src.ingest.acl import load_acl_policy  # noqa: E402
from src.security.domains import known_domains, load_domain_policy  # noqa: E402


DEPENDENCIES = {
    "slack_bolt": "slack-bolt",
    "slack_sdk": "slack-sdk",
    "ollama": "ollama",
    "chromadb": "chromadb",
    "dotenv": "python-dotenv",
    "docx": "python-docx",
    "openpyxl": "openpyxl",
    "pptx": "python-pptx",
}


def check(label: str, ok: bool, detail: str = "") -> bool:
    marker = "✅" if ok else "❌"
    print(f"{marker} {label}" + (f": {detail}" if detail else ""))
    return ok


def main() -> int:
    print(f"버전: {__version__}")
    all_ok = True

    errors = validate_config(require_slack=True)
    all_ok &= check("환경설정", not errors, "; ".join(errors) if errors else "정상")

    missing: list[str] = []
    for module, package in DEPENDENCIES.items():
        try:
            importlib.import_module(module)
        except Exception:  # noqa: BLE001
            missing.append(package)
    all_ok &= check("Python 의존성", not missing, ", ".join(missing) if missing else "모두 설치됨")

    docs = Path(config.documents_path)
    all_ok &= check("문서 경로", docs.exists(), str(docs.resolve()))
    if docs.exists():
        try:
            policy = load_acl_policy(docs if docs.is_dir() else docs.parent)
            check("문서 ACL", True, f"규칙 {len(policy.get('rules', []))}개")
        except Exception as exc:  # noqa: BLE001
            all_ok &= check("문서 ACL", False, str(exc))

    if config.security_domain_isolation:
        try:
            policy = load_domain_policy()
            all_ok &= check("보안 도메인 정책", True, f"도메인 {len(known_domains(policy))}개: {', '.join(known_domains(policy))}")
        except ValueError as exc:
            all_ok &= check("보안 도메인 정책", False, str(exc))

    probe_path = Path(config.rebuild_probe_file)
    try:
        raw = json.loads(probe_path.read_text(encoding="utf-8")) if probe_path.exists() else {"probes": []}
        probe_count = len(raw.get("probes", [])) if isinstance(raw, dict) else 0
        probe_ok = not config.require_rebuild_probes or probe_count > 0
        all_ok &= check("재구축 probe", probe_ok, f"{probe_count}개 / 필수={config.require_rebuild_probes}")
    except Exception as exc:  # noqa: BLE001
        all_ok &= check("재구축 probe", False, str(exc))

    host = config.ollama_host.rstrip("/")
    try:
        with urllib.request.urlopen(f"{host}/api/tags", timeout=5) as response:  # noqa: S310 - localhost 설정값
            payload = json.loads(response.read().decode("utf-8"))
        models = [m.get("name", "") for m in payload.get("models", [])]
        embed_ok = any(name.startswith(config.ollama_embed_model) for name in models)
        chat_ok = config.llm_backend == "openai" or any(name.startswith(config.ollama_chat_model) for name in models)
        all_ok &= check("Ollama 임베딩 모델", embed_ok, config.ollama_embed_model)
        all_ok &= check("Ollama 생성 모델", chat_ok, config.ollama_chat_model if config.llm_backend == "ollama" else "OpenAI 사용")
    except (OSError, urllib.error.URLError, json.JSONDecodeError) as exc:
        all_ok &= check("Ollama 연결", False, str(exc))

    if missing:
        print("\n설치 명령: pip install -r requirements.txt")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
