import datetime
import json
import os
import re
from typing import Any, Dict, List, Optional


def _safe_id(val: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]", "_", val or "")


def _strip_slug_suffix(title: str, slug: str) -> str:
    if slug and title.endswith(f" [{slug}]"):
        return title[: -len(f" [{slug}]")].strip()
    return (title or "").strip()


class CompletionLedger:
    """Compact persistent ledger of passed courses and items to avoid re-opening Coursera."""

    def __init__(
        self,
        ledger_path: str = "completed_courses.json",
        md_path: str = "COMPLETED.md",
    ):
        self.ledger_path = ledger_path
        self.md_path = md_path
        self.data: Dict[str, Any] = {"courses": []}
        self.load()

    def load(self) -> Dict[str, Any]:
        if os.path.exists(self.ledger_path):
            try:
                with open(self.ledger_path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict) and isinstance(loaded.get("courses"), list):
                    self.data = loaded
                    return self.data
            except (OSError, json.JSONDecodeError):
                pass
        self.data = {"courses": []}
        return self.data

    def save(self) -> None:
        parent = os.path.dirname(os.path.abspath(self.ledger_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(self.ledger_path, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=2)

        md_parent = os.path.dirname(os.path.abspath(self.md_path))
        if md_parent:
            os.makedirs(md_parent, exist_ok=True)
        lines = [
            "# Completed Courses Ledger",
            "",
            "Read this first. Do not open Coursera to re-check anything listed as PASSED.",
            "",
            "slug | type | title | score% | attempts | date | PASSED",
            "--- | --- | --- | --- | --- | --- | ---",
        ]
        for course in self.data.get("courses", []):
            slug = course.get("slug", "")
            date_str = course.get("completed_on", "")
            status = course.get("status", "IN_PROGRESS")
            items = course.get("items") or []
            if items:
                for it in items:
                    sc = it.get("score_pct")
                    sc_str = f"{sc}%" if sc is not None else "-"
                    att = it.get("attempts") if it.get("attempts") is not None else "-"
                    lines.append(
                        f"{slug} | {it.get('type', 'quiz')} | {it.get('title', '')} | {sc_str} | {att} | {date_str} | PASSED"
                    )
            elif status == "PASSED":
                sc = course.get("score_pct")
                sc_str = f"{sc}%" if sc is not None else "-"
                lines.append(
                    f"{slug} | course | {course.get('title', slug)} | {sc_str} | - | {date_str} | PASSED"
                )
        with open(self.md_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")

    def is_course_completed(self, slug: str) -> bool:
        if not slug:
            return False
        for c in self.data.get("courses", []):
            if c.get("slug") == slug and c.get("status") == "PASSED" and (c.get("items") or []):
                return True
        return False

    def is_item_completed(self, slug: str, title: str) -> bool:
        if not slug or not title:
            return False
        norm = _strip_slug_suffix(title, slug)
        for c in self.data.get("courses", []):
            if c.get("slug") != slug:
                continue
            for it in c.get("items", []):
                it_norm = _strip_slug_suffix(it.get("title", ""), slug)
                if it_norm == norm:
                    return True
        return False

    def record_item(
        self,
        slug: str,
        item: Dict[str, Any],
        course_title: str = "",
        specialization: str = "",
        attempt_mgr: Any = None,
    ) -> Dict[str, Any]:
        """Tick a single passed item immediately and purge its local cache/context."""
        it_type = item.get("type", "quiz")
        if it_type not in ("quiz", "assignment", "peer"):
            it_type = "assignment" if it_type == "programming" else "quiz"
        raw_title = item.get("title", "")
        norm_title = _strip_slug_suffix(raw_title, slug)
        clean_item = {
            "type": it_type,
            "title": norm_title,
            "score_pct": item.get("score_pct"),
            "attempts": item.get("attempts", 1),
        }

        course = next((c for c in self.data.get("courses", []) if c.get("slug") == slug), None)
        if course is None:
            course = {
                "slug": slug,
                "title": course_title or slug,
                "specialization": specialization or "",
                "status": "IN_PROGRESS",
                "completed_on": datetime.date.today().isoformat(),
                "score_pct": None,
                "items": [],
            }
            self.data.setdefault("courses", []).append(course)

        existing = [
            it for it in course.get("items", [])
            if _strip_slug_suffix(it.get("title", ""), slug) != norm_title
        ]
        existing.append(clean_item)
        course["items"] = existing
        self.save()

        if attempt_mgr is not None and hasattr(attempt_mgr, "purge_cache"):
            for qid in {raw_title, norm_title}:
                if qid:
                    try:
                        attempt_mgr.purge_cache(qid)
                    except Exception:
                        pass
        return clean_item

    def summary_text(self) -> str:
        lines: List[str] = []
        for c in self.data.get("courses", []):
            if c.get("status") != "PASSED":
                continue
            sc = c.get("score_pct")
            sc_str = f" ({sc}%)" if sc is not None else ""
            lines.append(
                f"{c.get('slug')}: {c.get('title', c.get('slug'))}{sc_str} - PASSED ({c.get('completed_on', '')})"
            )
        return "\n".join(lines)

    def record_course(
        self,
        slug: str,
        title: str,
        items: List[Dict[str, Any]],
        score_pct: Optional[float] = None,
        specialization: str = "",
    ) -> Dict[str, Any]:
        clean_items: List[Dict[str, Any]] = []
        for it in items or []:
            it_type = it.get("type", "quiz")
            if it_type not in ("quiz", "assignment", "peer"):
                it_type = "assignment" if it_type == "programming" else "quiz"
            clean_items.append(
                {
                    "type": it_type,
                    "title": _strip_slug_suffix(it.get("title", ""), slug),
                    "score_pct": it.get("score_pct"),
                    "attempts": it.get("attempts", 1),
                }
            )

        if not clean_items:
            # Never record a course as PASSED with zero verified graded items.
            return {}

        entry = {
            "slug": slug,
            "title": title or slug,
            "specialization": specialization or "",
            "status": "PASSED",
            "completed_on": datetime.date.today().isoformat(),
            "score_pct": score_pct,
            "items": clean_items,
        }
        courses = [c for c in self.data.get("courses", []) if c.get("slug") != slug]
        courses.append(entry)
        self.data["courses"] = courses
        self.save()
        return entry

    def archive_course(
        self,
        attempt_mgr: Any,
        quiz_ids: List[str],
        quiz_analysis_path: str = "quiz_analysis.md",
    ) -> Dict[str, int]:
        counts = {
            "cache_purged": 0,
            "packets_removed": 0,
            "screenshots_removed": 0,
            "analysis_removed": 0,
        }
        ids = [qid for qid in (quiz_ids or []) if qid]
        safe_ids = [_safe_id(qid) for qid in ids]

        for qid in ids:
            if attempt_mgr is not None and hasattr(attempt_mgr, "purge_cache"):
                try:
                    attempt_mgr.purge_cache(qid)
                    counts["cache_purged"] += 1
                except Exception:
                    pass

        base_cache = getattr(attempt_mgr, "base_cache_dir", ".assessment_cache")
        packets_dir = os.path.join(base_cache, "packets")
        if os.path.isdir(packets_dir):
            for fname in os.listdir(packets_dir):
                if any(qid in fname or sid in fname for qid, sid in zip(ids, safe_ids)):
                    try:
                        os.remove(os.path.join(packets_dir, fname))
                        counts["packets_removed"] += 1
                    except OSError:
                        pass

        screenshots_dir = getattr(
            attempt_mgr, "screenshot_dir", os.path.join(base_cache, "screenshots")
        )
        if os.path.isdir(screenshots_dir):
            for fname in os.listdir(screenshots_dir):
                if any(qid in fname or sid in fname for qid, sid in zip(ids, safe_ids)):
                    try:
                        os.remove(os.path.join(screenshots_dir, fname))
                        counts["screenshots_removed"] += 1
                    except OSError:
                        pass

        if quiz_analysis_path and os.path.exists(quiz_analysis_path) and ids:
            try:
                with open(quiz_analysis_path, "r", encoding="utf-8", errors="ignore") as f:
                    head = f.read(2000)
                if any(qid in head for qid in ids):
                    os.remove(quiz_analysis_path)
                    counts["analysis_removed"] = 1
            except OSError:
                pass

        return counts


def archive_completed_course(
    ledger_path: str,
    attempt_mgr: Any,
    slug: str,
    title: str,
    items: List[Dict[str, Any]],
    quiz_ids: List[str],
    score_pct: Optional[float] = None,
    specialization: str = "",
    md_path: str = "COMPLETED.md",
) -> Dict[str, Any]:
    """Record a passed course in the ledger and purge its old quiz artifacts."""
    ledger = CompletionLedger(ledger_path=ledger_path, md_path=md_path)
    entry = ledger.record_course(
        slug=slug,
        title=title,
        items=items,
        score_pct=score_pct,
        specialization=specialization,
    )
    archived = ledger.archive_course(attempt_mgr=attempt_mgr, quiz_ids=quiz_ids)
    return {"entry": entry, "archived": archived}
