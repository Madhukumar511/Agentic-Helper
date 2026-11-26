"""
Coursera / LMS rate-limit & protection detection helpers.
Detects HTTP 429 / 'too-many-requests' / temporary block pages so orchestrators
can record the affected assignment and fall back to sequential single-tab mode.
"""

import inspect
from typing import Any, Dict, Optional

RATE_LIMIT_PATTERNS = (
    "too-many-requests",
    "temporarily blocked",
    "made too many requests",
    "too many requests",
    "rate limit exceeded",
)


def detect_rate_limit_in_text(text: str) -> Optional[str]:
    """Return the matched protection pattern if text indicates rate limiting, else None."""
    if not text:
        return None
    low = text.lower()
    for pat in RATE_LIMIT_PATTERNS:
        if pat in low:
            return pat
    return None


def is_rate_limited_response(status_code: int = 0, body: str = "") -> Optional[str]:
    """Return a reason string if an HTTP response indicates rate limiting, else None."""
    if status_code == 429:
        return detect_rate_limit_in_text(body) or "http-429"
    return detect_rate_limit_in_text(body)


async def check_page_rate_limited(page: Any) -> Optional[Dict[str, Any]]:
    """Inspect a Playwright page (async, sync, or test fake) for rate-limit block."""
    if page is None or not hasattr(page, "evaluate"):
        return None
    url = getattr(page, "url", "") or ""
    try:
        res = page.evaluate(
            "() => (document.body && document.body.innerText) ? document.body.innerText.slice(0, 1500) : ''"
        )
        if inspect.isawaitable(res):
            text = await res
        else:
            text = res
    except Exception:
        return None

    reason = detect_rate_limit_in_text(text if isinstance(text, str) else "")
    if reason:
        return {
            "rate_limited": True,
            "url": url,
            "reason": reason,
        }
    return None
