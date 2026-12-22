"""Unit tests for Agentic-Helper soft-warn (default) and strict opt-in guardrails."""

import asyncio
import json
import os
import unittest

from quiz_pilot.guardrails import (
    validate_batch_answers,
    validate_confidence,
    validate_url,
)
from quiz_pilot.mcp_server import TOOLS, handle_call_tool


class TestGuardrails(unittest.TestCase):
    def setUp(self):
        os.environ.pop("AGENTIC_STRICT_GUARDRAILS", None)

    def tearDown(self):
        os.environ.pop("AGENTIC_STRICT_GUARDRAILS", None)

    def test_default_mode_allows_http_domains_and_blocks_bad_schemes(self):
        ok_lms, warn_lms = validate_url("https://www.coursera.org/learn/test")
        ok_lc, warn_lc = validate_url("https://leetcode.com/problemset/")
        ok_other, warn = validate_url("https://example.org/test")
        self.assertTrue(ok_lms)
        self.assertEqual(warn_lms, "")
        self.assertTrue(ok_lc)
        self.assertEqual(warn_lc, "")
        self.assertTrue(ok_other)
        self.assertIn("not in default LMS allowlist", warn)

        for bad in ("javascript:alert(1)", "file:///etc/passwd"):
            ok_bad, _ = validate_url(bad)
            self.assertFalse(ok_bad, f"Expected scheme {bad} blocked")

    def test_strict_mode_blocks_non_allowlisted_domain_and_low_confidence(self):
        os.environ["AGENTIC_STRICT_GUARDRAILS"] = "1"
        ok_domain, _ = validate_url("https://unauthorized.example.com")
        ok_conf, _ = validate_confidence(75.0)
        self.assertFalse(ok_domain)
        self.assertFalse(ok_conf)

        res = asyncio.run(handle_call_tool("launch_browser", {"url": "https://unauthorized.example.com"}))
        self.assertTrue(res.get("isError"))

    def test_default_mode_soft_warns_without_blocking(self):
        questions = [{"prompt": "Q0"}, {"prompt": "Q1"}]
        ok_conf, warn_conf = validate_confidence(70.0)
        ok_ans, warn_ans = validate_batch_answers(questions, {0: 1})
        self.assertTrue(ok_conf)
        self.assertIn("< 80.0%", warn_conf)
        self.assertTrue(ok_ans)
        self.assertIn("Unanswered questions", warn_ans)

    def test_strict_mode_blocks_unanswered_questions(self):
        os.environ["AGENTIC_STRICT_GUARDRAILS"] = "1"
        questions = [{"prompt": "Q0"}, {"prompt": "Q1"}, {"prompt": "Q2"}]
        ok_missing, _ = validate_batch_answers(questions, {0: 1, 2: 0})
        ok_empty, _ = validate_batch_answers(questions, {0: 1, 1: [], 2: 0})
        ok_full, _ = validate_batch_answers(questions, {0: 1, 1: [0, 2], 2: "ans"})
        self.assertFalse(ok_missing)
        self.assertFalse(ok_empty)
        self.assertTrue(ok_full)

    def test_mcp_purge_cache_tool(self):
        names = {t["name"] for t in TOOLS}
        self.assertIn("purge_cache", names)
        purge_res = asyncio.run(handle_call_tool("purge_cache", {}))
        self.assertEqual(json.loads(purge_res["content"][0]["text"]), {"purged": True})


if __name__ == "__main__":
    unittest.main()
