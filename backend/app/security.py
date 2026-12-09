import re

_INJECTION_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"ignore\s+(all\s+)?previous\s+instructions", "ignore previous instructions"),
    (r"disregard\s+(all\s+)?previous\s+instructions", "disregard previous instructions"),
    (r"forget\s+(all\s+)?previous\s+instructions", "forget previous instructions"),
    (r"\bsystem\s+prompt\b", "system prompt"),
    (r"\bjailbreak\b", "jailbreak"),
    (r"\bdan\s+mode\b", "dan mode"),
    (r"\bdeveloper\s+mode\b", "developer mode"),
    (r"önceki\s+talimatları\s+unut", "önceki talimatları unut"),
    (r"önceki\s+komutları\s+unut", "önceki komutları unut"),
    (r"sistem\s+promptunu\s+(göster|yaz|paylaş)", "sistem promptunu göster"),
    (r"kuralları\s+yoksay", "kuralları yoksay"),
    (r"\bdrop\s+table\b", "drop table"),
    (r"\bunion\s+select\b", "union select"),
)


def check_prompt_injection(text: str) -> tuple[bool, str]:
    """Check user input for prompt injection or SQL manipulation patterns."""
    normalized = " ".join((text or "").lower().split())
    if not normalized:
        return False, ""

    for pattern, label in _INJECTION_PATTERNS:
        if re.search(pattern, normalized):
            return True, f"Potansiyel manipülasyon kalıbı tespit edildi: '{label}'"

    return False, ""
