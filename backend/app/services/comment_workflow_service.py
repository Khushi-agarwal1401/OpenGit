"""Helpers for context gathering, issue snapshots, and substantial-change detection."""
import hashlib
import json
import re
from datetime import datetime, timezone
from difflib import SequenceMatcher
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.models.ai import AIIssueAnalysis
from app.models.issue import Issue, IssueLabel
from app.models.repository import Repository
from app.services import ai_service, github_service

logger = get_logger(__name__)

_ASSIGNMENT_REQUEST_KEYWORDS = (
    "assign",
    "work on this",
    "work on it",
    "can i take",
    "take this up",
    "like to work on",
)


def parse_github_timestamp(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not value or not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _normalize_text(text: str | None) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def compute_issue_content_hash(
    title: str, body: str | None, labels: list[str] | None = None
) -> str:
    payload = {
        "title": _normalize_text(title),
        "body": _normalize_text(body),
        "labels": sorted(label.strip().lower() for label in (labels or []) if label.strip()),
    }
    encoded = json.dumps(payload, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def extract_label_names(raw_labels: list[Any] | None) -> list[str]:
    names: list[str] = []
    for item in raw_labels or []:
        if isinstance(item, dict):
            name = item.get("name")
        else:
            name = getattr(item, "name", item)
        if name and str(name).strip():
            names.append(str(name).strip())
    return names


def build_issue_snapshot(
    *,
    title: str,
    body: str | None,
    labels: list[str] | None,
    updated_at: datetime | None,
    comments: list[dict] | None = None,
) -> dict[str, Any]:
    comment_ids = [
        int(c["id"])
        for c in (comments or [])
        if isinstance(c, dict) and c.get("id") is not None
    ]
    return {
        "title": _normalize_text(title),
        "body": _normalize_text(body),
        "labels": sorted(label.strip().lower() for label in (labels or []) if label.strip()),
        "updated_at": updated_at.isoformat() if updated_at else None,
        "comment_count": len(comments or []),
        "last_comment_id": max(comment_ids) if comment_ids else None,
    }


def detect_substantial_issue_change(
    old_snapshot: dict[str, Any] | None,
    latest_issue: dict[str, Any] | None,
    latest_comments: list[dict] | None = None,
) -> tuple[bool, list[str]]:
    """Determine whether an issue changed substantially since draft generation."""
    if not old_snapshot or not latest_issue:
        return False, []

    reasons: list[str] = []

    old_title = _normalize_text(old_snapshot.get("title")).lower()
    new_title = _normalize_text(latest_issue.get("title")).lower()
    if new_title and old_title != new_title:
        reasons.append("Issue title changed")

    old_body = _normalize_text(old_snapshot.get("body"))
    new_body = _normalize_text(latest_issue.get("body"))
    if old_body != new_body:
        if (not old_body and len(new_body) >= 20) or (len(old_body) >= 20 and not new_body):
            reasons.append("Issue description was added or cleared")
        elif old_body and new_body:
            similarity = SequenceMatcher(None, old_body.lower(), new_body.lower()).ratio()
            length_delta = abs(len(new_body) - len(old_body))
            if similarity < 0.85 or length_delta >= 120:
                reasons.append("Issue description changed substantially")

    old_labels = sorted(str(l).strip().lower() for l in (old_snapshot.get("labels") or []))
    new_labels = sorted(
        label.strip().lower()
        for label in extract_label_names(latest_issue.get("labels"))
    )
    if latest_issue.get("labels") is not None and old_labels != new_labels:
        reasons.append("Issue labels changed")

    if latest_comments is not None:
        old_last_id = old_snapshot.get("last_comment_id")
        old_count = int(old_snapshot.get("comment_count") or 0)
        new_ids = [
            int(c["id"])
            for c in latest_comments
            if isinstance(c, dict) and c.get("id") is not None
        ]
        if new_ids and old_last_id is not None:
            if max(new_ids) > int(old_last_id):
                reasons.append("New comments were posted on the issue")
        elif len(latest_comments) > old_count:
            reasons.append("New comments were posted on the issue")

    return len(reasons) > 0, reasons


def has_user_already_requested_assignment(
    raw_comments: list[dict], github_username: str, candidate_body: str | None = None
) -> bool:
    username_lower = (github_username or "").strip().lower()
    normalized_candidate = _normalize_text(candidate_body).lower() if candidate_body else ""
    for comment in raw_comments:
        author = ((comment.get("user") or {}).get("login") or "").strip().lower()
        if author != username_lower:
            continue
        body = (comment.get("body") or "").strip()
        lowered = body.lower()
        if any(kw in lowered for kw in _ASSIGNMENT_REQUEST_KEYWORDS):
            return True
        if normalized_candidate and _normalize_text(body).lower() == normalized_candidate:
            return True
    return False


async def sync_issue_from_github_payload(
    db: AsyncSession, issue: Issue, latest: dict[str, Any]
) -> None:
    """Keep local Issue metadata aligned with live GitHub issue data."""
    if latest.get("title"):
        issue.title = latest["title"]
    if "body" in latest:
        issue.body = latest.get("body")
    if latest.get("state") in ("open", "closed"):
        issue.state = latest["state"]
    assignees = latest.get("assignees") or []
    if not assignees and latest.get("assignee"):
        assignees = [latest["assignee"]]
    issue.is_assigned = len(assignees) > 0
    issue.assignee_github_username = (
        assignees[0].get("login") if assignees and isinstance(assignees[0], dict) else None
    )
    updated_at = parse_github_timestamp(latest.get("updated_at"))
    if updated_at is not None:
        issue.updated_at = updated_at

    if latest.get("labels") is not None:
        incoming = {
            str(lbl["name"]).strip(): lbl.get("color")
            for lbl in latest.get("labels") or []
            if isinstance(lbl, dict) and lbl.get("name")
        }
        existing_labels = (
            await db.execute(select(IssueLabel).where(IssueLabel.issue_id == issue.id))
        ).scalars().all()
        existing_by_name = {lbl.name: lbl for lbl in existing_labels}
        for lbl in existing_labels:
            if lbl.name not in incoming:
                await db.delete(lbl)
        for name, color in incoming.items():
            if name not in existing_by_name:
                db.add(IssueLabel(issue_id=issue.id, name=name, color=color))


async def gather_issue_context(
    *,
    access_token: str,
    repository: Repository,
    issue: Issue,
    prefetched_comments: list[dict] | None = None,
) -> dict[str, Any]:
    """Fetch comments, linked PRs, README, CONTRIBUTING, and relevant code best-effort."""
    raw_comments: list[dict] = list(prefetched_comments) if prefetched_comments is not None else []
    if prefetched_comments is None:
        try:
            raw_comments = await github_service.get_issue_comments(
                access_token,
                repository.owner,
                repository.name,
                issue.github_issue_number,
                max_pages=2,
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("draft_comments_fetch_failed", error=str(exc))

    readme = ""
    contributing = ""
    code_context = ""
    previous_attempts: list[str] = []

    try:
        readme = await github_service.get_repository_readme(
            access_token, repository.owner, repository.name
        )
    except Exception:  # noqa: BLE001
        pass

    try:
        contributing = await github_service.get_repository_contributing(
            access_token, repository.owner, repository.name
        )
    except Exception:  # noqa: BLE001
        pass

    try:
        issue_search_text = f"{issue.title}\n{issue.body or ''}"
        code_context = await github_service.get_repository_code_context(
            access_token, repository.owner, repository.name, issue_search_text
        )
    except Exception:  # noqa: BLE001
        pass

    try:
        previous_attempts = await github_service.get_issue_cross_referenced_prs(
            access_token, repository.owner, repository.name, issue.github_issue_number
        )
    except Exception:  # noqa: BLE001
        pass

    return {
        "raw_comments": raw_comments,
        "readme": readme,
        "contributing": contributing,
        "code_context": code_context,
        "previous_attempts": previous_attempts,
    }


async def ensure_issue_analysis(
    db: AsyncSession,
    *,
    issue: Issue,
    labels: list[str],
    context: dict[str, Any],
    repository: Repository | None = None,
    force_refresh: bool = False,
    raise_on_error: bool = False,
) -> dict[str, Any] | None:
    """Return cached AIIssueAnalysis by content hash, or re-analyze via Gemini when needed."""
    existing = (
        await db.execute(
            select(AIIssueAnalysis).where(AIIssueAnalysis.issue_id == issue.id)
        )
    ).scalar_one_or_none()

    content_hash = compute_issue_content_hash(issue.title, issue.body, labels)
    cache_matches = (
        existing is not None
        and (existing.issue_content_hash is None or existing.issue_content_hash == content_hash)
    )

    if cache_matches and not force_refresh:
        return {
            "plain_explanation": existing.plain_explanation,
            "expected_outcome": existing.expected_outcome,
            "skills_required": existing.skills_required or [],
            "implementation_approach": existing.implementation_approach,
            "files_to_investigate": existing.files_to_investigate or [],
        }

    if not force_refresh and existing is None:
        return None

    repo = repository or issue.__dict__.get("repository")
    program_name = getattr(repo, "program_slug", "") or ""
    project_name = getattr(repo, "name", "") or ""
    repo_full_name = getattr(repo, "full_name", "") or ""
    repo_description = getattr(repo, "description", "") or ""

    try:
        analysis_data = await ai_service.analyze_issue(
            title=issue.title,
            body=issue.body or "",
            labels=labels,
            comments=context.get("raw_comments") or [],
            readme_excerpt=context.get("readme") or "",
            contributing_excerpt=context.get("contributing") or "",
            code_context=context.get("code_context") or "",
            program_name=program_name,
            project_name=project_name,
            repository_full_name=repo_full_name,
            repository_description=repo_description,
            previous_attempts=context.get("previous_attempts") or [],
        )
        filtered = {
            field: value
            for field, value in analysis_data.items()
            if hasattr(AIIssueAnalysis, field)
        }
        filtered["issue_content_hash"] = content_hash

        if existing is not None:
            for field, value in filtered.items():
                setattr(existing, field, value)
            existing.analyzed_at = datetime.now(timezone.utc)
        else:
            db.add(AIIssueAnalysis(issue_id=issue.id, **filtered))
        await db.flush()
        return analysis_data
    except ai_service.AIConfigurationError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.warning("inline_reanalysis_failed", issue_id=str(issue.id), error=str(exc))
        if raise_on_error:
            raise
        return None
