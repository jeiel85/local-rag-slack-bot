"""문서 경로 기반 ACL sidecar 로더.

DOCUMENTS_PATH/.rag-acl.json 예시:
{
  "defaults": {"users": ["*"], "channels": ["*"], "sensitivity": "internal"},
  "rules": [
    {"pattern": "finance/**", "users": ["U123"], "channels": ["C_FINANCE"], "domain": "finance"}
  ]
}

"domain"은 SECURITY_DOMAIN_ISOLATION=true일 때만 의미가 있다(config/security-domains.json
정책과 함께 별도 Chroma 컬렉션 라우팅에 사용된다). 지정하지 않으면 "public"이 기본값이다.
"""
from __future__ import annotations

import fnmatch
import json
from pathlib import Path

from config import config


def _join(values: object, default: str = "*") -> str:
    if values is None:
        return default
    if isinstance(values, str):
        return values.strip() or default
    items = [str(x).strip() for x in values if str(x).strip()]
    return ",".join(items) if items else default


def load_acl_policy(base: Path) -> dict:
    path = base / config.document_acl_file
    if not path.exists():
        return {"defaults": {}, "rules": []}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"문서 ACL 파일을 읽을 수 없습니다: {path} ({exc})") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("rules", []), list):
        raise ValueError(f"문서 ACL 형식이 올바르지 않습니다: {path}")
    return raw


def resolve_acl(policy: dict, relative_path: str) -> dict[str, str]:
    defaults = policy.get("defaults") or {}
    resolved = {
        "acl_users": _join(defaults.get("users")),
        "acl_channels": _join(defaults.get("channels")),
        "sensitivity": str(defaults.get("sensitivity", "internal")),
        "domain": str(defaults.get("domain") or "public"),
    }
    # 규칙은 위에서 아래로 적용하며, 뒤 규칙이 앞 규칙을 덮어쓴다.
    for rule in policy.get("rules", []):
        if not isinstance(rule, dict):
            continue
        pattern = str(rule.get("pattern", "")).strip()
        if not pattern:
            continue
        if fnmatch.fnmatch(relative_path, pattern) or fnmatch.fnmatch(Path(relative_path).name, pattern):
            if "users" in rule:
                resolved["acl_users"] = _join(rule.get("users"))
            if "channels" in rule:
                resolved["acl_channels"] = _join(rule.get("channels"))
            if "sensitivity" in rule:
                resolved["sensitivity"] = str(rule.get("sensitivity") or "internal")
            if "domain" in rule:
                resolved["domain"] = str(rule.get("domain") or "public")
    return resolved
