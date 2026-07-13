"""로그/학습 데이터에 공통 적용하는 보수적 PII 마스킹."""
from __future__ import annotations

import re

# \b는 한글도 유니코드 word 문자로 취급하여 `user@example.com이고` 같은 문자열에서
# 이메일 뒤 경계를 놓칠 수 있다. 이메일 허용 문자에 대한 명시적 lookaround를 사용한다.
_EMAIL_CHAR = r"A-Z0-9._%+\-"
_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?<!\d)\d{4}[-\s]\d{4}[-\s]\d{4}[-\s]\d{4}(?!\d)"), "[카드번호]"),
    (re.compile(r"(?<!\d)\d{6}[-\s][1-4]\d{6}(?!\d)"), "[주민등록번호]"),
    (re.compile(r"(?<!\d)\d{3}-\d{2}-\d{5}(?!\d)"), "[사업자등록번호]"),
    (re.compile(r"(?<!\d)01[016789][-\.\s]?\d{3,4}[-\.\s]?\d{4}(?!\d)"), "[전화번호]"),
    (re.compile(r"(?<!\d)0(2|3[1-3]|4[1-4]|5[1-5]|6[1-4])[-\.\s]?\d{3,4}[-\.\s]?\d{4}(?!\d)"), "[전화번호]"),
    (
        re.compile(
            rf"(?<![{_EMAIL_CHAR}])[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{{2,}}(?![{_EMAIL_CHAR}])",
            re.IGNORECASE,
        ),
        "[이메일]",
    ),
    # 계좌라는 문맥이 있는 경우에만 긴 숫자열을 마스킹하여 주문번호 오탐을 줄인다.
    (re.compile(r"((?:계좌(?:번호)?|account)\s*[:：]?\s*)\d[\d-]{7,25}", re.IGNORECASE), r"\1[계좌번호]"),
)


def mask_pii(text: str) -> str:
    if not text:
        return text
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text
