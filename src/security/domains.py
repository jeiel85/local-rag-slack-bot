"""보안 도메인별 인가 정책 (opt-in, `SECURITY_DOMAIN_ISOLATION=true`일 때만 사용).

도메인은 별도의 Chroma 컬렉션으로 물리 분리되므로, 허용되지 않은 도메인의
컬렉션에는 검색 자체가 닿지 않는다. 문서 ACL(사용자/채널) 필터는 도메인
안에서도 계속 방어선으로 유지된다.

정책 파일 예시(config/security-domains.example.json 참고):
{
  "domains": {
    "public": {"users": ["*"], "channels": ["*"]},
    "finance": {"users": ["U_FINANCE_1"], "channels": ["C_FINANCE"]}
  }
}
"""
from __future__ import annotations

import json
from pathlib import Path

from config import config

DEFAULT_DOMAIN = "public"
_DEFAULT_POLICY = {"domains": {DEFAULT_DOMAIN: {"users": ["*"], "channels": ["*"]}}}


def _contains(values: tuple[str, ...], value: str | None) -> bool:
    return "*" in values or bool(value and value in values)


def load_domain_policy() -> dict:
    path = Path(config.security_domain_policy_file)
    if not path.exists():
        return _DEFAULT_POLICY
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"보안 도메인 정책 파일을 읽을 수 없습니다: {path} ({exc})") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("domains"), dict) or not raw["domains"]:
        raise ValueError(f"보안 도메인 정책 형식이 올바르지 않습니다(domains 객체 필요): {path}")
    return raw


def known_domains(policy: dict | None = None) -> tuple[str, ...]:
    policy = policy if policy is not None else load_domain_policy()
    return tuple(policy.get("domains", {}).keys()) or (DEFAULT_DOMAIN,)


def allowed_domains(
    user_id: str | None,
    channel_id: str | None,
    *,
    admin: bool = False,
    policy: dict | None = None,
) -> set[str]:
    policy = policy if policy is not None else load_domain_policy()
    domains = policy.get("domains") or _DEFAULT_POLICY["domains"]
    if admin:
        return set(domains.keys())
    allowed: set[str] = set()
    for name, rule in domains.items():
        users = tuple(str(x) for x in (rule.get("users") or ["*"]))
        channels = tuple(str(x) for x in (rule.get("channels") or ["*"]))
        if _contains(users, user_id) and _contains(channels, channel_id):
            allowed.add(name)
    return allowed
