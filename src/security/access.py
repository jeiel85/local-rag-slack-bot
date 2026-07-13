"""Slack 진입점과 문서 청크에 적용하는 접근제어."""
from __future__ import annotations

import hashlib

from config import config


def _contains(values: tuple[str, ...] | list[str] | set[str], value: str | None) -> bool:
    return "*" in values or bool(value and value in values)


def is_admin(user_id: str | None) -> bool:
    return _contains(config.admin_user_ids, user_id)


def slack_access_allowed(user_id: str | None, channel_id: str | None, *, is_dm: bool) -> bool:
    if is_admin(user_id):
        return True
    if config.access_control_mode == "allow_all":
        return True
    if not _contains(config.allowed_user_ids, user_id):
        return False
    if is_dm:
        return True
    return _contains(config.allowed_channel_ids, channel_id)


def _parse_acl(value: object) -> tuple[str, ...]:
    if value is None:
        return ("*",)
    if isinstance(value, str):
        parts = tuple(x.strip() for x in value.split(",") if x.strip())
        return parts or ("*",)
    return tuple(str(x).strip() for x in value if str(x).strip()) or ("*",)


def document_access_allowed(
    metadata: dict,
    user_id: str | None,
    channel_id: str | None,
    *,
    admin: bool = False,
) -> bool:
    """청크 메타데이터의 사용자/채널 ACL을 모두 만족해야 접근을 허용한다."""
    if admin:
        return True
    users = _parse_acl(metadata.get("acl_users"))
    channels = _parse_acl(metadata.get("acl_channels"))
    return _contains(users, user_id) and _contains(channels, channel_id)


def safe_log_id(value: str | None) -> str:
    if not value:
        return "?"
    if config.log_id_mode == "plain":
        return value
    if config.log_id_mode == "redact":
        return "[redacted]"
    digest = hashlib.sha256(f"{config.log_hash_salt}:{value}".encode("utf-8")).hexdigest()
    return digest[:12]
