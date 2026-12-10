"""Dynamic program discovery, SSRF-safe website inspection, rules parsing, and enrollment.

Supports B1 (no hardcoded programs) and B1a (student-added programs with preview,
confirmation, duplicate detection, safety checks, manual fallback, and verification).
"""
import asyncio
import hashlib
import html as html_lib
import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urljoin, urlparse

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logging import get_logger
from app.db.base import AsyncSessionLocal
from app.models.program import Program, ProgramYear, ScoringRule, UserProgramEnrollment
from app.models.project import (
    Project,
    ProjectRepositoryMapping,
    ProjectSourceRecord,
    SyncRun,
)
from app.models.repository import Repository
from app.models.user import User
from app.services import github_service
from app.services.audit_service import record_audit
from app.services.contribution_service import (
    evaluate_merged_pr,
    link_pr_to_issues,
    upsert_pull_request,
)
from app.services.project_sync_service import (
    _trigger_issue_monitoring_for_repos,
    _upsert_verified_repository,
    resolve_github_token,
)
from app.services.scoring_service import normalize_label
from app.services.user_sync_service import sync_open_issues_for_repos
from app.services.website_connectors import (
    ConnectorError,
    DiscoveredProject,
    RobotsDisallowedError,
    UnsafeUrlError,
    _http_get,
    _make_http_client,
    _parse_html_tree,
    check_robots_allowed,
    get_connector_for_program,
    normalize_project_url,
    validate_public_http_url,
)

logger = get_logger(__name__)

_LEVEL_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "level 1",
        re.compile(
            r"\blevel[\s:_-]*1\b[^0-9\n]{0,40}?(\d{1,4})\s*(?:pts?|points?)?",
            re.IGNORECASE,
        ),
    ),
    (
        "level 2",
        re.compile(
            r"\blevel[\s:_-]*2\b[^0-9\n]{0,40}?(\d{1,4})\s*(?:pts?|points?)?",
            re.IGNORECASE,
        ),
    ),
    (
        "level 3",
        re.compile(
            r"\blevel[\s:_-]*3\b[^0-9\n]{0,40}?(\d{1,4})\s*(?:pts?|points?)?",
            re.IGNORECASE,
        ),
    ),
]
_DIFFICULTY_WORD_MAP = [
    ("level 1", re.compile(r"\beasy\b[^0-9\n]{0,40}?(\d{1,4})\s*(?:pts?|points?)?", re.IGNORECASE)),
    ("level 2", re.compile(r"\bmedium\b[^0-9\n]{0,40}?(\d{1,4})\s*(?:pts?|points?)?", re.IGNORECASE)),
    ("level 3", re.compile(r"\bhard\b[^0-9\n]{0,40}?(\d{1,4})\s*(?:pts?|points?)?", re.IGNORECASE)),
]
_LABEL_TAG_RE = re.compile(r"^(?:level[\s:_-]*[123]|easy|medium|hard)$", re.IGNORECASE)
_SCRIPT_STYLE_RE = re.compile(r"<(?:script|style|noscript)[^>]*>.*?</(?:script|style|noscript)>", re.S | re.I)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_DATE_OR_PHASE_RE = re.compile(
    r"\b(?:phase\s*[1234]|round\s*[1234]|start\s*date|end\s*date|deadline|timeline|"
    r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
    r"aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?|"
    r"20\d{2}[-/]\d{1,2}[-/]\d{1,2})\b",
    re.IGNORECASE,
)
_LIMIT_RE = re.compile(
    r"\b(?:max(?:imum)?|at\s+most|limit(?:ed)?\s+to|simultaneous(?:ly)?|at\s+a\s+time|"
    r"per\s+week|per\s+day|issues?\s+(?:at\s+once|assigned))\b",
    re.IGNORECASE,
)


class ProgramDiscoveryError(RuntimeError):
    """Base error for program discovery and setup."""


class ProgramRateLimitError(ProgramDiscoveryError):
    """Raised when a student exceeds the daily program creation allowance."""


def slugify_program_name(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").strip().lower()).strip("-")
    if not slug:
        slug = "program"
    return slug[:48].strip("-") or "program"


def normalize_website_for_dedup(url: str | None) -> str | None:
    if not url or not url.strip():
        return None
    validated = validate_public_http_url(url)
    normalized = normalize_project_url(validated)
    return normalized[:512] if normalized else None


def _html_to_plain_text(raw_html: str) -> str:
    cleaned = _SCRIPT_STYLE_RE.sub(" ", raw_html or "")
    cleaned = re.sub(r"</(?:td|th)>", " ", cleaned, flags=re.I)
    cleaned = re.sub(r"</(?:tr|p|div|li|h[1-6])>", "\n", cleaned, flags=re.I)
    cleaned = _HTML_TAG_RE.sub(" ", cleaned)
    cleaned = html_lib.unescape(cleaned)
    return re.sub(r"[ \t]+", " ", cleaned)


def extract_rules_from_text(raw_text: str) -> list[dict[str, Any]]:
    """
    Extract scoring rules purely as validated numeric data.

    Text is never interpreted as instructions; numbers are validated against
    strict integer bounds (0 <= points <= 1000).
    """
    if not raw_text or not raw_text.strip():
        return []
    plain = _html_to_plain_text(raw_text) if "<" in raw_text else raw_text
    found: dict[str, int] = {}

    for level_name, pattern in _LEVEL_PATTERNS:
        match = pattern.search(plain)
        if match:
            pts = int(match.group(1))
            if 0 <= pts <= 1000:
                found[level_name] = pts

    if not found:
        for level_name, pattern in _DIFFICULTY_WORD_MAP:
            match = pattern.search(plain)
            if match:
                pts = int(match.group(1))
                if 0 <= pts <= 1000:
                    found[level_name] = pts

    return [
        {"difficulty_level": level, "points": points}
        for level, points in sorted(found.items())
    ]


def extract_rules_metadata_from_text(raw_text: str) -> dict[str, Any]:
    """
    Extract points rules, dates/phases, and issue/assignment limits purely as
    structured data from HTML or plain text.
    """
    rules = extract_rules_from_text(raw_text)
    if not raw_text or not raw_text.strip():
        return {"rules": rules, "dates_or_phases": [], "limits": [], "rules_hash": None}

    plain = _html_to_plain_text(raw_text) if "<" in raw_text else raw_text
    dates_or_phases: list[str] = []
    limits: list[str] = []
    seen_dates: set[str] = set()
    seen_limits: set[str] = set()

    for raw_line in plain.splitlines():
        line = re.sub(r"\s+", " ", raw_line).strip(" \t•-*|")
        if len(line) < 6 or len(line) > 200:
            continue
        lower = line.lower()
        if _DATE_OR_PHASE_RE.search(line) and lower not in seen_dates:
            seen_dates.add(lower)
            dates_or_phases.append(line)
        if _LIMIT_RE.search(line) and re.search(r"\d+", line) and lower not in seen_limits:
            seen_limits.add(lower)
            limits.append(line)

    dates_or_phases = dates_or_phases[:8]
    limits = limits[:8]
    digest_payload = {
        "rules": rules,
        "dates_or_phases": dates_or_phases,
        "limits": limits,
    }
    rules_hash = hashlib.sha256(
        json.dumps(digest_payload, sort_keys=True).encode("utf-8")
    ).hexdigest()
    return {
        "rules": rules,
        "dates_or_phases": dates_or_phases,
        "limits": limits,
        "rules_hash": rules_hash,
    }


def _discover_related_links(html: str, base_url: str) -> tuple[str | None, str | None]:
    """Scan links on the program homepage/projects page for rules & leaderboard URLs."""
    doc = _parse_html_tree(html)
    rules_candidate: str | None = None
    leaderboard_candidate: str | None = None
    base_host = urlparse(base_url).netloc.lower()

    for a in doc.find_all(tags={"a"}):
        href = (a.attrs.get("href") or "").strip()
        if not href or href.startswith("#"):
            continue
        text = a.text_content().strip().lower()
        combined = f"{href.lower()} {text}"
        full = urljoin(base_url, href)
        parsed = urlparse(full)
        if parsed.scheme not in ("http", "https"):
            continue
        if parsed.netloc.lower() != base_host:
            continue

        if rules_candidate is None and any(
            kw in combined for kw in ("rule", "point", "scoring", "guideline", "manual", "how-it-works")
        ):
            rules_candidate = full
        if leaderboard_candidate is None and any(
            kw in combined for kw in ("leaderboard", "scoreboard", "ranking", "standings")
        ):
            leaderboard_candidate = full

    return rules_candidate, leaderboard_candidate


async def find_existing_program(
    db: AsyncSession,
    *,
    name: str,
    website_url: str | None,
) -> Program | None:
    slug = slugify_program_name(name)
    norm_url = normalize_website_for_dedup(website_url) if website_url else None

    by_name_or_slug = (
        await db.execute(
            select(Program).where(
                (func.lower(Program.slug) == slug)
                | (func.lower(Program.name) == name.strip().lower())
            )
        )
    ).scalars().first()
    if by_name_or_slug is not None:
        return by_name_or_slug

    if norm_url:
        by_url = (
            await db.execute(
                select(Program).where(Program.normalized_website_url == norm_url)
            )
        ).scalars().first()
        if by_url is not None:
            return by_url

        # Fallback compare against existing website_url values
        all_progs = (await db.execute(select(Program))).scalars().all()
        for prog in all_progs:
            if prog.website_url:
                try:
                    if normalize_website_for_dedup(prog.website_url) == norm_url:
                        return prog
                except UnsafeUrlError:
                    continue
    return None


async def enforce_student_program_quota(db: AsyncSession, user: User) -> None:
    if user.is_admin:
        return
    cutoff = datetime.now(timezone.utc) - timedelta(days=1)
    recent_count = (
        await db.execute(
            select(func.count(Program.id)).where(
                Program.created_by_id == user.id,
                Program.created_at >= cutoff,
            )
        )
    ).scalar_one()
    limit = max(1, int(settings.MAX_STUDENT_PROGRAMS_PER_DAY))
    if int(recent_count or 0) >= limit:
        raise ProgramRateLimitError(
            f"You can add up to {limit} new programs per 24 hours. Please try again tomorrow."
        )


def parse_manual_repo_urls(raw_urls: list[str] | str | None) -> list[str]:
    if not raw_urls:
        return []
    lines = raw_urls.splitlines() if isinstance(raw_urls, str) else raw_urls
    urls: list[str] = []
    seen: set[str] = set()
    for line in lines:
        for token in re.split(r"[\s,]+", str(line).strip()):
            norm = github_service.normalize_github_repo_url(token)
            if norm and norm.lower() not in seen:
                seen.add(norm.lower())
                urls.append(norm)
    return urls


async def preview_program_discovery(
    db: AsyncSession,
    *,
    current_user: User,
    name: str,
    website_url: str | None = None,
    rules_url: str | None = None,
    official_leaderboard_url: str | None = None,
    manual_repo_urls: list[str] | None = None,
    manual_rules_text: str | None = None,
) -> dict[str, Any]:
    """
    Inspect a program website (or manual repo list/rules) and return a preview
    summary before saving anything to the database.
    """
    clean_name = name.strip()
    if len(clean_name) < 2:
        raise ValueError("Program name must be at least 2 characters.")

    validated_website = validate_public_http_url(website_url) if website_url and website_url.strip() else None
    validated_rules_url = validate_public_http_url(rules_url) if rules_url and rules_url.strip() else None
    validated_lb_url = (
        validate_public_http_url(official_leaderboard_url)
        if official_leaderboard_url and official_leaderboard_url.strip()
        else None
    )

    existing = await find_existing_program(
        db, name=clean_name, website_url=validated_website
    )
    if existing is not None:
        enrolled = (
            await db.execute(
                select(UserProgramEnrollment.id).where(
                    UserProgramEnrollment.user_id == current_user.id,
                    UserProgramEnrollment.program_id == existing.id,
                )
            )
        ).first() is not None
        return {
            "already_exists": True,
            "existing_program": {
                "id": str(existing.id),
                "slug": existing.slug,
                "name": existing.name,
                "description": existing.description,
                "website_url": existing.website_url,
                "rules_url": existing.rules_url,
                "official_leaderboard_url": existing.official_leaderboard_url,
                "verification_status": existing.verification_status,
                "is_active": existing.is_active,
                "is_enrolled": enrolled,
            },
            "suggested_slug": existing.slug,
            "normalized_website_url": existing.normalized_website_url,
            "discovered_rules_url": existing.rules_url,
            "official_leaderboard_url": existing.official_leaderboard_url,
            "found_projects_count": 0,
            "verified_repos_count": 0,
            "level_labels_found_count": 0,
            "extracted_rules": [],
            "dates_or_phases": [],
            "limits": [],
            "rules_hash": None,
            "discovered_projects": [],
            "warnings": [
                f"'{existing.name}' is already on OpenGit. Join it directly instead of creating a duplicate."
            ],
            "needs_manual_fallback": False,
            "summary_message": f"'{existing.name}' already exists on OpenGit. You can join it with one click.",
        }

    warnings: list[str] = []
    discovered_items: list[DiscoveredProject] = []
    detected_rules_url = validated_rules_url
    detected_lb_url = validated_lb_url
    slug = slugify_program_name(clean_name)

    parsed_manual = parse_manual_repo_urls(manual_repo_urls)
    if parsed_manual:
        now = datetime.now(timezone.utc)
        for repo_url in parsed_manual:
            repo_name = repo_url.rstrip("/").split("/")[-1]
            discovered_items.append(
                DiscoveredProject(
                    program_slug=slug,
                    name=repo_name,
                    source_url=validated_website or repo_url,
                    project_page_url=repo_url,
                    github_url=repo_url,
                    collected_at=now,
                    raw_payload={"manual": True, "github_url": repo_url},
                )
            )
    elif validated_website:
        try:
            connector = get_connector_for_program(slug, website_url=validated_website)
            discovered_items = await connector.fetch_projects()
        except RobotsDisallowedError as exc:
            warnings.append(
                f"Website robots.txt blocked automatic scanning ({exc}). Paste repository links below to continue."
            )
        except UnsafeUrlError:
            raise
        except Exception as exc:  # noqa: BLE001
            warnings.append(
                f"Could not read projects automatically ({str(exc)[:180]}). You can paste repository links below instead."
            )

        # Scan homepage/projects HTML for rules or leaderboard links if not given
        if not detected_rules_url or not detected_lb_url:
            try:
                async with _make_http_client() as client:
                    robots_cache: dict = {}
                    if await check_robots_allowed(client, validated_website, robots_cache):
                        resp = await _http_get(client, validated_website)
                        auto_rules, auto_lb = _discover_related_links(
                            resp.text, validated_website
                        )
                        if not detected_rules_url:
                            detected_rules_url = auto_rules
                        if not detected_lb_url:
                            detected_lb_url = auto_lb
            except Exception:  # noqa: BLE001
                pass
    else:
        warnings.append("No website URL provided. Using pasted repository links.")

    # Extract rules, dates/phases, and limits from manual text or rules_url / website_url
    extracted_rules: list[dict[str, Any]] = []
    dates_or_phases: list[str] = []
    limits: list[str] = []
    rules_hash: str | None = None
    if manual_rules_text and manual_rules_text.strip():
        meta = extract_rules_metadata_from_text(manual_rules_text)
        extracted_rules = meta["rules"]
        dates_or_phases = meta["dates_or_phases"]
        limits = meta["limits"]
        rules_hash = meta["rules_hash"]
    else:
        rules_target = detected_rules_url or validated_website
        if rules_target:
            try:
                async with _make_http_client() as client:
                    robots_cache = {}
                    if await check_robots_allowed(client, rules_target, robots_cache):
                        resp = await _http_get(client, rules_target)
                        ctype = (resp.headers.get("content-type") or "").lower()
                        if "pdf" in ctype or rules_target.lower().endswith(".pdf"):
                            warnings.append(
                                "The rules link appears to be a PDF. Paste the rules or enter points manually below."
                            )
                        else:
                            meta = extract_rules_metadata_from_text(resp.text)
                            extracted_rules = meta["rules"]
                            dates_or_phases = meta["dates_or_phases"]
                            limits = meta["limits"]
                            rules_hash = meta["rules_hash"]
            except Exception as exc:  # noqa: BLE001
                warnings.append(
                    f"Could not read rules automatically ({str(exc)[:140]}). Enter or paste rules below."
                )

    if not extracted_rules:
        warnings.append(
            "No scoring rules were extracted automatically. You can paste rules text or enter points before confirming (leave empty for ungraded/mentorship programs)."
        )

    # Verify discovered GitHub repositories & check level tags (bounded safely)
    token = await resolve_github_token(db, preferred_user_id=current_user.id)
    sem = asyncio.Semaphore(6)
    max_verify = 60
    to_verify = discovered_items[:max_verify]
    if len(discovered_items) > max_verify:
        warnings.append(
            f"Found {len(discovered_items)} projects; preview checked the first {max_verify} repositories. Remaining items will sync after confirmation."
        )

    async def _inspect_item(item: DiscoveredProject) -> dict[str, Any]:
        async with sem:
            ver = await github_service.verify_repository(token, item.github_url)
            has_level_labels = False
            matched_labels: list[str] = []
            if ver.get("verified") and ver.get("owner") and ver.get("name"):
                labels = await github_service.get_repository_labels(
                    token, ver["owner"], ver["name"]
                )
                matched_labels = [lbl for lbl in labels if _LABEL_TAG_RE.match(lbl.strip())]
                has_level_labels = len(matched_labels) > 0
            return {
                "name": item.name,
                "description": item.description,
                "technologies": item.technologies,
                "admin_name": item.admin_name,
                "admin_github": item.admin_github,
                "project_page_url": item.project_page_url,
                "github_url": ver.get("github_url") or item.github_url,
                "verified": bool(ver.get("verified")),
                "verification_status": ver.get("status", "missing_repo"),
                "verification_error": ver.get("error"),
                "has_level_labels": has_level_labels,
                "matched_level_labels": matched_labels[:5],
                "verification": ver,
            }

    inspected = await asyncio.gather(*(_inspect_item(it) for it in to_verify))
    verified_count = sum(1 for row in inspected if row["verified"])
    level_labels_count = sum(1 for row in inspected if row["has_level_labels"])

    if len(discovered_items) == 0:
        warnings.append(
            "No GitHub repository links were found automatically (the site may require sign-in or heavy JavaScript). Paste GitHub repository URLs below so you are not stuck."
        )

    rules_summary = (
        ", ".join(f"{r['difficulty_level'].title()} = {r['points']}" for r in extracted_rules)
        if extracted_rules
        else "None detected yet"
    )
    extra_parts: list[str] = []
    if dates_or_phases:
        extra_parts.append(f"{len(dates_or_phases)} date/phase note(s)")
    if limits:
        extra_parts.append(f"{len(limits)} limit rule(s)")
    extra_suffix = f" ({', '.join(extra_parts)})" if extra_parts else ""
    summary_message = (
        f"Found {len(discovered_items)} project(s) ({verified_count} verified on GitHub). "
        f"Level labels found in {level_labels_count}. "
        f"Rules found: {rules_summary}{extra_suffix}. Does this look right?"
    )

    return {
        "already_exists": False,
        "existing_program": None,
        "suggested_slug": slug,
        "normalized_website_url": (
            normalize_website_for_dedup(validated_website) if validated_website else None
        ),
        "discovered_rules_url": detected_rules_url,
        "official_leaderboard_url": detected_lb_url,
        "found_projects_count": len(discovered_items),
        "verified_repos_count": verified_count,
        "level_labels_found_count": level_labels_count,
        "extracted_rules": extracted_rules,
        "dates_or_phases": dates_or_phases,
        "limits": limits,
        "rules_hash": rules_hash,
        "discovered_projects": inspected,
        "warnings": warnings,
        "needs_manual_fallback": len(discovered_items) == 0,
        "summary_message": summary_message,
    }


async def confirm_and_create_program(
    db: AsyncSession,
    *,
    current_user: User,
    name: str,
    slug: str | None = None,
    description: str | None = None,
    website_url: str | None = None,
    rules_url: str | None = None,
    official_leaderboard_url: str | None = None,
    year: int | None = None,
    rules: list[dict[str, Any]] | None = None,
    dates_or_phases: list[str] | None = None,
    limits: list[str] | None = None,
    rules_hash: str | None = None,
    discovered_projects: list[dict[str, Any]] | None = None,
    manual_repo_urls: list[str] | None = None,
) -> Program:
    """Create a dynamic program after user preview confirmation (or admin creation)."""
    clean_name = name.strip()
    if len(clean_name) < 2:
        raise ValueError("Program name must be at least 2 characters.")

    validated_website = validate_public_http_url(website_url) if website_url and website_url.strip() else None
    validated_rules_url = validate_public_http_url(rules_url) if rules_url and rules_url.strip() else None
    validated_lb_url = (
        validate_public_http_url(official_leaderboard_url)
        if official_leaderboard_url and official_leaderboard_url.strip()
        else None
    )

    existing = await find_existing_program(
        db, name=clean_name, website_url=validated_website
    )
    if existing is not None:
        raise ValueError(f"Program '{existing.name}' already exists.")

    await enforce_student_program_quota(db, current_user)

    final_slug = slugify_program_name(slug or clean_name)
    now = datetime.now(timezone.utc)
    target_year = year or now.year
    verification_status = "verified" if current_user.is_admin else "unverified"

    cleaned_dates = [str(d).strip() for d in (dates_or_phases or []) if str(d).strip()][:12]
    cleaned_limits = [str(l).strip() for l in (limits or []) if str(l).strip()][:12]
    computed_rules_hash = rules_hash or hashlib.sha256(
        json.dumps(
            {
                "rules": sorted(
                    [
                        {
                            "difficulty_level": normalize_label(str(r.get("difficulty_level") or "")),
                            "points": int(r.get("points", 0)),
                        }
                        for r in (rules or [])
                        if str(r.get("difficulty_level") or "").strip()
                    ],
                    key=lambda x: x["difficulty_level"],
                ),
                "dates_or_phases": cleaned_dates,
                "limits": cleaned_limits,
            },
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()

    program = Program(
        slug=final_slug,
        name=clean_name,
        description=(description or "").strip() or None,
        website_url=validated_website,
        normalized_website_url=(
            normalize_website_for_dedup(validated_website) if validated_website else None
        ),
        rules_url=validated_rules_url,
        official_leaderboard_url=validated_lb_url,
        rules_metadata={
            "dates_or_phases": cleaned_dates,
            "limits": cleaned_limits,
            "rules_hash": computed_rules_hash,
        },
        verification_status=verification_status,
        created_by_id=current_user.id,
        verified_by_id=current_user.id if current_user.is_admin else None,
        verified_at=now if current_user.is_admin else None,
        is_active=True,
    )
    db.add(program)
    await db.flush()

    program_year = ProgramYear(
        program_id=program.id,
        year=target_year,
        label=str(target_year),
        is_active=True,
    )
    db.add(program_year)
    await db.flush()

    seen_levels: set[str] = set()
    for r in rules or []:
        level = normalize_label(str(r.get("difficulty_level") or ""))
        if not level or level in seen_levels:
            continue
        pts = int(r.get("points", 0))
        if pts < 0 or pts > 1000:
            raise ValueError("Scoring rule points must be between 0 and 1000.")
        seen_levels.add(level)
        db.add(
            ScoringRule(
                program_year_id=program_year.id,
                difficulty_level=level,
                points=pts,
                created_by_id=current_user.id,
            )
        )

    db.add(
        UserProgramEnrollment(
            user_id=current_user.id,
            program_id=program.id,
            is_confirmed=True,
        )
    )

    # Persist pre-verified or manually supplied repositories right away
    items_to_store: list[dict[str, Any]] = list(discovered_projects or [])
    if manual_repo_urls:
        token = await resolve_github_token(db, preferred_user_id=current_user.id)
        existing_urls = {
            (it.get("github_url") or "").lower() for it in items_to_store if it.get("github_url")
        }
        for url in parse_manual_repo_urls(manual_repo_urls):
            if url.lower() in existing_urls:
                continue
            ver = await github_service.verify_repository(token, url)
            items_to_store.append(
                {
                    "name": url.rstrip("/").split("/")[-1],
                    "github_url": ver.get("github_url") or url,
                    "project_page_url": url,
                    "verified": bool(ver.get("verified")),
                    "verification_status": ver.get("status", "inaccessible"),
                    "verification_error": ver.get("error"),
                    "verification": ver,
                }
            )

    verified_repo_ids: list[uuid.UUID] = []
    if items_to_store:
        sync_run = SyncRun(
            program_id=program.id,
            program_year_id=program_year.id,
            program_slug=program.slug,
            trigger_type="student_setup" if not current_user.is_admin else "manual",
            triggered_by_id=current_user.id,
            status="completed",
            source_url=validated_website or "manual",
            projects_discovered=len(items_to_store),
            projects_added=0,
            repos_verified=0,
            repos_failed_verification=0,
            started_at=now,
            completed_at=now,
        )
        db.add(sync_run)
        await db.flush()

        seen_dedup: set[str] = set()
        for item in items_to_store:
            item_name = str(item.get("name") or "").strip() or "Repository"
            item_github = github_service.normalize_github_repo_url(item.get("github_url"))
            ver = item.get("verification") or {}
            page_url = item.get("project_page_url") or validated_website or item_github
            slug_part = re.sub(r"[^a-z0-9]+", "-", item_name.lower()).strip("-") or "repo"
            dedup_key = f"url:{normalize_project_url(page_url)}" if normalize_project_url(page_url) else f"name:{slug_part}"
            if dedup_key in seen_dedup:
                dedup_key = f"{dedup_key}:{len(seen_dedup)}"
            seen_dedup.add(dedup_key)

            project = Project(
                program_id=program.id,
                program_year_id=program_year.id,
                normalized_project_url=normalize_project_url(page_url),
                dedup_key=dedup_key[:512],
                name=item_name,
                description=item.get("description"),
                technologies=list(item.get("technologies") or []),
                admin_name=item.get("admin_name"),
                admin_github=item.get("admin_github"),
                project_page_url=page_url,
                source_url=validated_website or page_url or "manual",
                discovered_github_url=item_github,
                verification_status=(
                    "verified" if ver.get("verified") else str(item.get("verification_status") or "missing_repo")
                ),
                verification_error=item.get("verification_error"),
                is_active=True,
                first_seen_at=now,
                last_seen_at=now,
                last_synced_at=now,
                collected_at=now,
            )
            db.add(project)
            await db.flush()
            sync_run.projects_added += 1

            if ver.get("verified"):
                repo = await _upsert_verified_repository(
                    db,
                    program_year_id=program_year.id,
                    verification=ver,
                    now=now,
                )
                db.add(
                    ProjectRepositoryMapping(
                        project_id=project.id,
                        repository_id=repo.id,
                        discovered_github_url=ver.get("github_url") or item_github or "",
                        is_active=True,
                        mapping_status="active",
                        verified_at=now,
                    )
                )
                sync_run.repos_verified += 1
                if repo.id not in verified_repo_ids:
                    verified_repo_ids.append(repo.id)
            else:
                sync_run.repos_failed_verification += 1

            db.add(
                ProjectSourceRecord(
                    project_id=project.id,
                    sync_run_id=sync_run.id,
                    source_url=validated_website or page_url or "manual",
                    project_page_url=page_url,
                    collected_at=now,
                    content_hash=dedup_key[:64],
                    change_type="created",
                    raw_payload={"name": item_name, "github_url": item_github},
                )
            )

    await record_audit(
        db,
        actor_id=current_user.id,
        action="program.create",
        entity_type="program",
        entity_id=program.id,
        after_state={
            "slug": program.slug,
            "name": program.name,
            "verification_status": program.verification_status,
            "website_url": program.website_url,
            "rules_count": len(seen_levels),
        },
    )
    await db.commit()
    await db.refresh(program)

    if settings.APP_ENV.lower() != "test" and verified_repo_ids:
        _trigger_issue_monitoring_for_repos(verified_repo_ids, str(current_user.id))
        asyncio.create_task(
            _background_sync_new_program_repos(verified_repo_ids, current_user.id)
        )

    return program


async def _background_sync_new_program_repos(
    repo_ids: list[uuid.UUID], user_id: uuid.UUID
) -> None:
    """Populate open issues and public merged PRs right after adding a program."""
    try:
        async with AsyncSessionLocal() as db:
            token = await resolve_github_token(db, preferred_user_id=user_id)
            await sync_open_issues_for_repos(
                db,
                repo_ids=set(repo_ids),
                access_token=token,
                max_pages=1,
            )
            repos = (
                await db.execute(
                    select(Repository).where(
                        Repository.id.in_(repo_ids),
                        Repository.is_monitored.is_(True),
                    )
                )
            ).scalars().all()
            for repo in repos[:25]:
                try:
                    raw_prs = await github_service.fetch_pull_requests(
                        token, repo.owner, repo.name, state="closed", max_pages=1
                    )
                    for raw_pr in raw_prs:
                        pr = await upsert_pull_request(db, repository=repo, data=raw_pr)
                        await link_pr_to_issues(
                            db, repository=repo, pr=pr, access_token=token
                        )
                        if pr.is_merged:
                            await evaluate_merged_pr(db, pr)
                except Exception as exc:  # noqa: BLE001
                    logger.debug(
                        "new_program_repo_pr_sync_skipped",
                        repo=repo.full_name,
                        error=str(exc),
                    )
            await db.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning("new_program_background_sync_failed", error=str(exc))


async def enroll_user_in_program(
    db: AsyncSession,
    *,
    user: User,
    program_id: uuid.UUID,
    confirm_program: bool = False,
) -> tuple[Program, bool]:
    """Enroll a student in a program; a 2nd distinct student can verify an unverified program."""
    program = (
        await db.execute(select(Program).where(Program.id == program_id))
    ).scalar_one_or_none()
    if program is None or not program.is_active:
        raise ValueError("Program not found")

    enrollment = (
        await db.execute(
            select(UserProgramEnrollment).where(
                UserProgramEnrollment.user_id == user.id,
                UserProgramEnrollment.program_id == program.id,
            )
        )
    ).scalar_one_or_none()

    if enrollment is None:
        enrollment = UserProgramEnrollment(
            user_id=user.id,
            program_id=program.id,
            is_confirmed=confirm_program,
        )
        db.add(enrollment)
    elif confirm_program:
        enrollment.is_confirmed = True

    became_verified = False
    if (
        confirm_program
        and program.verification_status == "unverified"
        and program.created_by_id is not None
        and program.created_by_id != user.id
    ):
        program.verification_status = "verified"
        program.verified_by_id = user.id
        program.verified_at = datetime.now(timezone.utc)
        became_verified = True
        await record_audit(
            db,
            actor_id=user.id,
            action="program.community_verified",
            entity_type="program",
            entity_id=program.id,
            before_state={"verification_status": "unverified"},
            after_state={"verification_status": "verified"},
        )

    await db.commit()
    await db.refresh(program)
    return program, became_verified


async def admin_verify_program(
    db: AsyncSession,
    *,
    admin_user: User,
    program_id: uuid.UUID,
    approve: bool = True,
) -> Program:
    """One-click administrator approval or rejection for a student-added program."""
    program = (
        await db.execute(select(Program).where(Program.id == program_id))
    ).scalar_one_or_none()
    if program is None:
        raise ValueError("Program not found")

    before = {
        "verification_status": program.verification_status,
        "is_active": program.is_active,
    }
    now = datetime.now(timezone.utc)
    if approve:
        program.verification_status = "verified"
        program.verified_by_id = admin_user.id
        program.verified_at = now
        program.is_active = True
    else:
        program.verification_status = "rejected"
        program.is_active = False

    await record_audit(
        db,
        actor_id=admin_user.id,
        action="program.admin_verify" if approve else "program.admin_reject",
        entity_type="program",
        entity_id=program.id,
        before_state=before,
        after_state={
            "verification_status": program.verification_status,
            "is_active": program.is_active,
        },
    )
    await db.commit()
    await db.refresh(program)
    return program
