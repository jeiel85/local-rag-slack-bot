"""환경변수 기반 설정.

.env 파일(.env.example 참고)을 읽어 한 곳에서 설정을 관리한다.
보안상 중요한 설정은 안전한 기본값을 사용한다.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()


def _csv(name: str) -> tuple[str, ...]:
    return tuple(x.strip() for x in os.getenv(name, "").split(",") if x.strip())


def _bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "y", "on"}


@dataclass(frozen=True)
class Config:
    # 봇 표시 이름
    bot_name: str = os.getenv("BOT_NAME", "RAG Helper")

    # LLM 백엔드: ollama(기본) | openai
    llm_backend: str = os.getenv("LLM_BACKEND", "ollama").strip().lower()
    # OpenAI 사용은 문서/질문 외부 전송을 수반하므로 별도 명시 동의가 필요하다.
    allow_external_llm: bool = _bool("ALLOW_EXTERNAL_LLM", False)
    mask_external_pii: bool = _bool("MASK_EXTERNAL_PII", True)

    # --- ollama (로컬) ---
    ollama_host: str = os.getenv("OLLAMA_HOST", "http://localhost:11434")
    ollama_chat_model: str = os.getenv("OLLAMA_CHAT_MODEL", "qwen2.5:7b")
    ollama_embed_model: str = os.getenv("OLLAMA_EMBED_MODEL", "bge-m3")
    ollama_num_thread: int = int(os.getenv("OLLAMA_NUM_THREAD", "0"))
    ollama_keep_alive: str = os.getenv("OLLAMA_KEEP_ALIVE", "24h")

    # --- OpenAI (생성만 클라우드, 임베딩은 기본적으로 ollama 유지) ---
    openai_api_key: str = os.getenv("OPENAI_API_KEY", "")
    openai_chat_model: str = os.getenv("OPENAI_CHAT_MODEL", "gpt-4o-mini")

    # --- 벡터 DB / 검색 ---
    chroma_path: str = os.getenv("CHROMA_PATH", "./data/chroma")
    collection_name: str = os.getenv("COLLECTION_NAME", "docs_qa")
    top_k: int = int(os.getenv("TOP_K", "5"))
    retrieval_overfetch: int = int(os.getenv("RETRIEVAL_OVERFETCH", "5"))
    distance_max: float = float(os.getenv("DISTANCE_MAX", "0.47"))
    fallback_distance_max: float = float(os.getenv("FALLBACK_DISTANCE_MAX", "0.40"))
    index_keep_versions: int = int(os.getenv("INDEX_KEEP_VERSIONS", "3"))
    min_chunk_ratio: float = float(os.getenv("MIN_CHUNK_RATIO", "0.80"))
    min_chunks: int = int(os.getenv("MIN_CHUNKS", "10"))
    rebuild_probe_file: str = os.getenv("REBUILD_PROBE_FILE", "./config/rebuild_probes.json")
    require_rebuild_probes: bool = _bool("REQUIRE_REBUILD_PROBES", False)

    # --- 기반 데이터 / 문서 ACL ---
    documents_path: str = os.getenv("DOCUMENTS_PATH", "./data/documents")
    document_acl_file: str = os.getenv("DOCUMENT_ACL_FILE", ".rag-acl.json")

    # --- Slack ---
    slack_bot_token: str = os.getenv("SLACK_BOT_TOKEN", "")
    slack_app_token: str = os.getenv("SLACK_APP_TOKEN", "")
    slack_workspace: str = os.getenv("SLACK_WORKSPACE", "")
    slack_channel_id: str = os.getenv("SLACK_CHANNEL_ID", "")
    report_slack_user: str = os.getenv("REPORT_SLACK_USER", "")
    slack_export_resolved_only: bool = _bool("SLACK_EXPORT_RESOLVED_ONLY", False)
    slack_resolved_reactions: tuple[str, ...] = field(default_factory=lambda: _csv("SLACK_RESOLVED_REACTIONS") or ("white_check_mark", "heavy_check_mark", "ballot_box_with_check"))
    slack_export_overlap_days: int = int(os.getenv("SLACK_EXPORT_OVERLAP_DAYS", "30"))

    # 접근제어: allowlist가 안전한 기본값. '*'를 지정하면 전체 허용.
    access_control_mode: str = os.getenv("ACCESS_CONTROL_MODE", "allowlist").strip().lower()
    allowed_user_ids: tuple[str, ...] = field(default_factory=lambda: _csv("ALLOWED_USER_IDS"))
    allowed_channel_ids: tuple[str, ...] = field(default_factory=lambda: _csv("ALLOWED_CHANNEL_IDS"))
    admin_user_ids: tuple[str, ...] = field(default_factory=lambda: _csv("ADMIN_USER_IDS"))

    # --- 처리량 제어 ---
    worker_count: int = int(os.getenv("WORKER_COUNT", "2"))
    worker_queue_size: int = int(os.getenv("WORKER_QUEUE_SIZE", "20"))

    # --- 로그 ---
    log_max_bytes: int = int(os.getenv("LOG_MAX_BYTES", str(5 * 1024 * 1024)))
    log_backup_count: int = int(os.getenv("LOG_BACKUP_COUNT", "14"))
    log_id_mode: str = os.getenv("LOG_ID_MODE", "hash").strip().lower()
    log_hash_salt: str = os.getenv("LOG_HASH_SALT", "change-me")


config = Config()


def validate_config(*, require_slack: bool = False) -> list[str]:
    """치명적 설정 오류 목록을 반환한다. 호출자가 출력/종료 정책을 결정한다."""
    errors: list[str] = []
    if config.llm_backend not in {"ollama", "openai"}:
        errors.append("LLM_BACKEND는 ollama 또는 openai여야 합니다.")
    if config.llm_backend == "openai":
        if not config.allow_external_llm:
            errors.append("OpenAI 사용 시 ALLOW_EXTERNAL_LLM=true를 명시해야 합니다.")
        if not config.openai_api_key:
            errors.append("OpenAI 사용 시 OPENAI_API_KEY가 필요합니다.")
    if config.access_control_mode not in {"allowlist", "allow_all"}:
        errors.append("ACCESS_CONTROL_MODE는 allowlist 또는 allow_all이어야 합니다.")
    if config.access_control_mode == "allowlist":
        if not config.allowed_user_ids and not config.admin_user_ids:
            errors.append("allowlist 모드에서는 ALLOWED_USER_IDS 또는 ADMIN_USER_IDS가 필요합니다.")
    if config.log_id_mode not in {"hash", "redact", "plain"}:
        errors.append("LOG_ID_MODE는 hash, redact 또는 plain이어야 합니다.")
    if config.log_id_mode == "hash":
        unsafe_salts = {"", "change-me", "replace-with-random-secret"}
        if config.log_hash_salt in unsafe_salts or len(config.log_hash_salt) < 16:
            errors.append("LOG_ID_MODE=hash 사용 시 16자 이상의 고유한 LOG_HASH_SALT가 필요합니다.")
    if config.worker_count < 1:
        errors.append("WORKER_COUNT는 1 이상이어야 합니다.")
    if config.worker_queue_size < 0:
        errors.append("WORKER_QUEUE_SIZE는 0 이상이어야 합니다.")
    if config.top_k < 1:
        errors.append("TOP_K는 1 이상이어야 합니다.")
    if config.retrieval_overfetch < 1:
        errors.append("RETRIEVAL_OVERFETCH는 1 이상이어야 합니다.")
    if not 0 < config.min_chunk_ratio <= 1.5:
        errors.append("MIN_CHUNK_RATIO는 0보다 크고 1.5 이하여야 합니다.")
    if require_slack and (not config.slack_bot_token or not config.slack_app_token):
        errors.append("SLACK_BOT_TOKEN / SLACK_APP_TOKEN이 필요합니다.")
    return errors
