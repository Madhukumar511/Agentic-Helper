"""
Regression tests for:
1. Async PeerReviewManager.detect_peer_task when attached to an async Playwright Page.
2. Coursera protection / 'too-many-requests' detection (recording which assignment
   triggered it) and automatic fallback from multi-tab parallel to single-tab sequential mode.
"""

import asyncio
from quiz_pilot.peer_review_solver import PeerReviewManager
from quiz_pilot.rate_limit import (
    detect_rate_limit_in_text,
    is_rate_limited_response,
    check_page_rate_limited,
)
from quiz_pilot import course_orchestrator as co


class AsyncPeerPage:
    def __init__(self, url, body_text):
        self.url = url
        self._body_text = body_text

    async def evaluate(self, script):
        return self._body_text


def test_detect_peer_task_async_page():
    page = AsyncPeerPage(
        url="https://www.coursera.org/learn/cloud-computing/peer/abc/project/give-feedback",
        body_text="Review fellow learners. 3 left to complete.",
    )
    prm = PeerReviewManager(page=page)
    coro = prm.detect_peer_task(page.url)
    assert asyncio.iscoroutine(coro)
    info = asyncio.run(coro)
    assert info["is_peer"] is True
    assert info["mode"] == "review"
    assert info["reviews_left"] == 3


def test_rate_limit_text_and_response_detection():
    assert detect_rate_limit_in_text(
        '{"message":"too-many-requests","explanation":"You are temporarily blocked as you have made too many requests."}'
    ) == "too-many-requests"
    assert detect_rate_limit_in_text("Normal quiz page with questions") is None
    assert is_rate_limited_response(429, "") == "http-429"
    assert is_rate_limited_response(200, '{"message":"too-many-requests"}') == "too-many-requests"
    assert is_rate_limited_response(200, '{"elements": []}') is None


def test_check_page_rate_limited_safe_on_fake_and_async_pages():
    class NoEvalPage:
        url = "https://www.coursera.org/"

    assert asyncio.run(check_page_rate_limited(NoEvalPage())) is None

    blocked = AsyncPeerPage(
        url="https://www.coursera.org/learn/cloud-computing/exam/q1",
        body_text='{"message":"too-many-requests","explanation":"You are temporarily blocked"}',
    )
    res = asyncio.run(check_page_rate_limited(blocked))
    assert res is not None
    assert res["rate_limited"] is True
    assert res["reason"] == "too-many-requests"
    assert "exam/q1" in res["url"]


def test_orchestrator_detects_assignment_and_switches_to_sequential(monkeypatch):
    class FakeTab:
        def __init__(self, url="https://www.coursera.org/"):
            self.url = url
            self.closed = False

        async def close(self):
            self.closed = True

    class FakeContext:
        def __init__(self, main):
            self.pages = [main]

        async def new_page(self):
            p = FakeTab()
            self.pages.append(p)
            return p

    main_page = FakeTab("https://www.coursera.org/learn/cloud-computing")
    ctx = FakeContext(main_page)
    items = [
        {"title": "Quiz 1", "type": "quiz", "url": "https://www.coursera.org/learn/cloud-computing/exam/q1"},
        {"title": "Quiz 2", "type": "quiz", "url": "https://www.coursera.org/learn/cloud-computing/exam/q2"},
        {"title": "Quiz 3", "type": "quiz", "url": "https://www.coursera.org/learn/cloud-computing/exam/q3"},
    ]

    calls = []

    async def fake_solve(self, page, item, direct_api=None):
        calls.append((item["title"], direct_api is not None))
        # Parallel attempt on Quiz 2 hits Coursera protection (when direct_api is active)
        if item["title"] == "Quiz 2" and len([c for c in calls if c[0] == "Quiz 2"]) == 1:
            return {
                "title": "Quiz 2",
                "type": "quiz",
                "url": item["url"],
                "status": "rate_limited",
                "rate_limited": True,
                "protection_reason": "too-many-requests",
            }
        return {
            "title": item["title"],
            "type": "quiz",
            "url": item["url"],
            "status": "submitted",
            "passed": True,
        }

    monkeypatch.setattr(co.CourseOrchestrator, "_solve_item_on_page", fake_solve)

    orch = co.CourseOrchestrator(
        cdp_url="http://127.0.0.1:9222",
        max_concurrency=4,
        rate_limit_cooldown=0.0,
        sequential_item_delay=0.0,
    )
    dummy_api = object()
    results = asyncio.run(orch._solve_items_with_pool(ctx, main_page, items, direct_api=dummy_api))

    assert orch.execution_mode == "sequential_fallback"
    assert orch.max_concurrency == 1
    assert len(orch.rate_limited_assignments) == 1
    assert orch.rate_limited_assignments[0]["title"] == "Quiz 2"
    assert orch.rate_limited_assignments[0]["reason"] == "too-many-requests"
    # Retried sequentially with direct_api=None and passed
    assert ("Quiz 2", False) in calls
    assert all(r.get("passed") is True for r in results)
