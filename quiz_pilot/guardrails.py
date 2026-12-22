"""
Runtime guardrails for Agentic-Helper.
Default mode: soft-warn + audit logging (fail-open so legitimate QA runs never stall).
Strict mode (AGENTIC_STRICT_GUARDRAILS=1): hard-blocks unauthorized domains,
incomplete answers (Rule 9), and low confidence (Rule 8).
"""

import json
import os
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

DEFAULT_ALLOWED_DOMAINS = (
    "coursera.org",
    "instructure.com",
    "moodle.org",
    "blackboard.com",
    "docs.google.com",
    "forms.gle",
    "leetcode.com",
    "127.0.0.1",
    "localhost",
)

CACHE_DIR = ".assessment_cache"
AUDIT_LOG_PATH = os.path.join(CACHE_DIR, "audit.log")


def is_strict_mode() -> bool:
    """Returns True only when AGENTIC_STRICT_GUARDRAILS is explicitly enabled."""
    return os.environ.get("AGENTIC_STRICT_GUARDRAILS", "").strip().lower() in ("1", "true", "yes")


def get_allowed_domains() -> Tuple[str, ...]:
    """Returns tuple of allowed host suffixes from default list + AGENTIC_ALLOWED_DOMAINS."""
    extra = os.environ.get("AGENTIC_ALLOWED_DOMAINS", "").strip()
    if not extra:
        return DEFAULT_ALLOWED_DOMAINS
    custom = tuple(d.strip().lower() for d in extra.split(",") if d.strip())
    return DEFAULT_ALLOWED_DOMAINS + custom


def validate_url(url: str) -> Tuple[bool, str]:
    """
    Validates a target URL. Always blocks dangerous non-http(s) schemes.
    In default mode, non-listed http(s) domains are logged as warnings and allowed.
    In strict mode (AGENTIC_STRICT_GUARDRAILS=1), non-listed domains are blocked.
    """
    try:
        if not url:
            return True, ""
        parsed = urlparse(url.strip())
        if parsed.scheme not in ("http", "https"):
            return False, f"Blocked URL scheme '{parsed.scheme}': only http/https allowed."

        host = (parsed.hostname or "").lower()
        if not host:
            return False, "Blocked URL: missing hostname."

        for domain in get_allowed_domains():
            if host == domain or host.endswith(f".{domain}") or domain in host:
                return True, ""

        msg = (
            f"Domain '{host}' not in default LMS allowlist "
            f"({', '.join(DEFAULT_ALLOWED_DOMAINS)})."
        )
        audit_event("domain_warning", {"host": host, "strict": is_strict_mode()})
        if is_strict_mode():
            return False, f"Guardrail blocked unauthorized domain '{host}'."
        return True, msg
    except Exception as exc:
        audit_event("guardrail_error", {"fn": "validate_url", "error": str(exc)})
        return True, ""


def validate_confidence(confidence_pct: float, min_pct: float = 80.0) -> Tuple[bool, str]:
    """
    Checks Rule 8 confidence threshold.
    Warns + logs in default mode; hard-blocks in strict mode.
    """
    try:
        if confidence_pct < min_pct:
            msg = f"Confidence {confidence_pct:.1f}% < {min_pct:.1f}% threshold."
            audit_event("confidence_warning", {"confidence_pct": confidence_pct, "strict": is_strict_mode()})
            if is_strict_mode():
                return False, f"Guardrail blocked submit: {msg}"
            return True, msg
        return True, ""
    except Exception as exc:
        audit_event("guardrail_error", {"fn": "validate_confidence", "error": str(exc)})
        return True, ""


def validate_batch_answers(questions: List[Dict[str, Any]], answers: Dict[Any, Any]) -> Tuple[bool, str]:
    """
    Checks Rule 9 (100% Answer Guarantee).
    Warns + logs in default mode; hard-blocks in strict mode.
    """
    try:
        if not questions:
            return True, ""

        norm_answers = {str(k): v for k, v in (answers or {}).items()}
        missing: List[int] = []
        for idx in range(len(questions)):
            key = str(idx)
            if key not in norm_answers:
                missing.append(idx)
                continue
            val = norm_answers[key]
            if val is None or val == "" or val == []:
                missing.append(idx)

        if missing:
            msg = f"Unanswered questions at indices {missing}."
            audit_event("unanswered_warning", {"missing": missing, "strict": is_strict_mode()})
            if is_strict_mode():
                return False, f"Guardrail blocked submit: {msg}"
            return True, msg
        return True, ""
    except Exception as exc:
        audit_event("guardrail_error", {"fn": "validate_batch_answers", "error": str(exc)})
        return True, ""


def audit_event(event: str, details: Optional[Dict[str, Any]] = None) -> None:
    """Appends a compact JSONL audit record inside .assessment_cache/audit.log."""
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        record = {
            "ts": round(time.time(), 3),
            "event": event,
            "details": details or {},
        }
        with open(AUDIT_LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except Exception:
        pass
