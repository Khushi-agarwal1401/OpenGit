"""
GitHub REST API integration service.

Handles OAuth, repository data fetching, issue/PR retrieval, webhook
registration, and comment posting. Implements retries and rate-limit handling.
"""
import base64
import re
from datetime import datetime
from typing import Any

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

GITHUB_API_BASE = "https://api.github.com"
ISSUE_LINK_PATTERN = re.compile(
    r"\b(fix(?:e[sd])?|close[sd]?|resolve[sd]?)\b\s*:?\s+#(\d+)",
    re.IGNORECASE,
)


class GitHubError(Exception):
    """Base error for GitHub REST API failures."""


class GitHubAPIError(GitHubError):
    pass


class GitHubRateLimitError(GitHubError):
    pass


class GitHubAuthError(GitHubError):
    pass


class GitHubNotFoundError(GitHubError):
    pass


class GitHubConfigurationError(RuntimeError):
    pass


def _make_client(token: str | None) -> httpx.AsyncClient:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "OpenGit-ContributionTracker/1.0",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return httpx.AsyncClient(
        base_url=GITHUB_API_BASE,
        headers=headers,
        timeout=30.0,
        follow_redirects=True,
    )


def _check_response(response: httpx.Response) -> None:
    if response.status_code == 401:
        raise GitHubAuthError("GitHub token is invalid or expired")
    if response.status_code == 404:
        raise GitHubNotFoundError(f"Resource not found: {response.url}")
    if response.status_code == 429:
        raise GitHubRateLimitError("GitHub API rate limit exceeded")
    if response.status_code == 403:
        remaining = response.headers.get("x-ratelimit-remaining")
        if remaining == "0" or "rate limit" in response.text.lower():
            raise GitHubRateLimitError("GitHub API rate limit exceeded")
    if response.is_error:
        raise GitHubAPIError(f"GitHub API error {response.status_code}: {response.text[:300]}")


@retry(
    retry=retry_if_exception_type(GitHubRateLimitError),
    wait=wait_exponential(multiplier=2, min=4, max=90),
    stop=stop_after_attempt(5),
)
async def _get(client: httpx.AsyncClient, path: str, params: dict | None = None) -> Any:
    response = await client.get(path, params=params)
    _check_response(response)
    return response.json()


# ------ OAuth ------

def build_oauth_url(state: str) -> str:
    if not settings.is_github_configured:
        raise GitHubConfigurationError("GitHub OAuth is not configured")
    from urllib.parse import urlencode

    params = {
        "client_id": settings.GITHUB_CLIENT_ID,
        "redirect_uri": settings.GITHUB_OAUTH_CALLBACK_URL,
        "scope": "read:user user:email repo",
        "state": state,
    }
    return f"{settings.GITHUB_OAUTH_AUTHORIZE_URL}?{urlencode(params)}"


async def exchange_code_for_token(code: str) -> dict:
    """Exchange an OAuth authorization code for an access token."""
    if not settings.is_github_configured:
        raise GitHubConfigurationError("GitHub OAuth is not configured")
    async with httpx.AsyncClient() as client:
        response = await client.post(
            settings.GITHUB_OAUTH_TOKEN_URL,
            json={
                "client_id": settings.GITHUB_CLIENT_ID,
                "client_secret": settings.GITHUB_CLIENT_SECRET,
                "code": code,
                "redirect_uri": settings.GITHUB_OAUTH_CALLBACK_URL,
            },
            headers={"Accept": "application/json"},
            timeout=30.0,
        )
        response.raise_for_status()
        data = response.json()
        if "error" in data:
            raise GitHubAuthError(
                f"GitHub OAuth error: {data.get('error_description', data['error'])}"
            )
        return data


async def refresh_access_token(refresh_token: str) -> dict:
    """Refresh an expiring GitHub App OAuth user access token."""
    if not settings.is_github_configured:
        raise GitHubConfigurationError("GitHub OAuth is not configured")
    async with httpx.AsyncClient() as client:
        response = await client.post(
            settings.GITHUB_OAUTH_TOKEN_URL,
            json={
                "client_id": settings.GITHUB_CLIENT_ID,
                "client_secret": settings.GITHUB_CLIENT_SECRET,
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
            },
            headers={"Accept": "application/json"},
            timeout=30.0,
        )
        response.raise_for_status()
        data = response.json()
        if "error" in data or not data.get("access_token"):
            raise GitHubAuthError(
                f"GitHub token refresh failed: {data.get('error_description', data.get('error', 'missing token'))}"
            )
        return data


# ------ User profile ------

async def get_authenticated_user(access_token: str) -> dict:
    async with _make_client(access_token) as client:
        return await _get(client, "/user")


async def get_user_emails(access_token: str) -> list[dict]:
    try:
        async with _make_client(access_token) as client:
            return await _get(client, "/user/emails")
    except (GitHubAuthError, GitHubNotFoundError):
        return []


# ------ Repository ------

_RESERVED_GITHUB_OWNERS = {
    "about", "apps", "blog", "collections", "contact", "customer-stories",
    "enterprise", "events", "explore", "features", "issues", "login",
    "marketplace", "new", "notifications", "orgs", "organizations", "pricing",
    "pulls", "search", "security", "settings", "signup", "sponsors", "topics",
    "trending", "users",
}


def parse_github_owner_repo(url: str | None) -> tuple[str, str] | None:
    """Strictly parse (owner, repo) from an explicit GitHub repository URL.

    Never guesses a repository from a project name. Rejects org/profile URLs.
    """
    if not url or not isinstance(url, str):
        return None
    from urllib.parse import urlparse

    raw = url.strip()
    if not raw:
        return None
    if raw.startswith("git@github.com:"):
        raw = "https://github.com/" + raw[len("git@github.com:"):]
    if raw.startswith("github.com/"):
        raw = "https://" + raw
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https"):
        return None
    host = (parsed.netloc or "").lower()
    if host not in ("github.com", "www.github.com"):
        return None
    parts = [p for p in parsed.path.strip("/").split("/") if p]
    if len(parts) < 2:
        return None
    owner, repo = parts[0], parts[1]
    if owner.lower() in _RESERVED_GITHUB_OWNERS:
        return None
    if repo.endswith(".git"):
        repo = repo[:-4]
    if not re.match(r"^[A-Za-z0-9_.-]+$", owner) or not re.match(r"^[A-Za-z0-9_.-]+$", repo):
        return None
    if repo in (".", ".."):
        return None
    return owner, repo


def normalize_github_repo_url(url: str | None) -> str | None:
    parsed = parse_github_owner_repo(url)
    if not parsed:
        return None
    owner, repo = parsed
    return f"https://github.com/{owner}/{repo}"


async def get_repository(access_token: str | None, owner: str, repo: str) -> dict:
    async with _make_client(access_token) as client:
        return await _get(client, f"/repos/{owner}/{repo}")


async def get_repository_labels(
    access_token: str | None, owner: str, repo: str
) -> list[str]:
    """Fetch repository label names for level-tag discovery."""
    try:
        async with _make_client(access_token) as client:
            data = await _get(
                client,
                f"/repos/{owner}/{repo}/labels",
                params={"per_page": 100},
            )
            if isinstance(data, list):
                return [
                    str(item.get("name") or "").strip()
                    for item in data
                    if isinstance(item, dict) and str(item.get("name") or "").strip()
                ]
    except Exception:  # noqa: BLE001
        return []
    return []


async def verify_repository(access_token: str | None, github_url: str | None) -> dict[str, Any]:
    """Validate a discovered GitHub repository URL via the GitHub API."""
    parsed = parse_github_owner_repo(github_url)
    if not parsed:
        return {
            "verified": False,
            "status": "invalid_url",
            "error": "No valid GitHub owner/repository URL could be extracted.",
        }
    owner, repo = parsed
    try:
        data = await get_repository(access_token, owner, repo)
    except GitHubNotFoundError:
        return {
            "verified": False,
            "status": "inaccessible",
            "error": f"GitHub repository {owner}/{repo} was not found or is private/inaccessible.",
            "owner": owner,
            "name": repo,
        }
    except GitHubAuthError as exc:
        return {
            "verified": False,
            "status": "inaccessible",
            "error": f"GitHub authentication error verifying {owner}/{repo}: {exc}",
            "owner": owner,
            "name": repo,
        }
    except GitHubError as exc:
        return {
            "verified": False,
            "status": "inaccessible",
            "error": f"GitHub verification failed for {owner}/{repo}: {exc}",
            "owner": owner,
            "name": repo,
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "verified": False,
            "status": "inaccessible",
            "error": f"Unexpected error verifying {owner}/{repo}: {exc}",
            "owner": owner,
            "name": repo,
        }

    is_archived = bool(data.get("archived", False))
    has_issues = bool(data.get("has_issues", True))
    is_private = bool(data.get("private", False))
    visibility = data.get("visibility") or ("private" if is_private else "public")

    if is_archived:
        status = "archived"
        verified = False
        error = f"Repository {data.get('full_name')} is archived."
    elif not has_issues:
        status = "issues_disabled"
        verified = False
        error = f"GitHub Issues are disabled on {data.get('full_name')}."
    else:
        status = "verified"
        verified = True
        error = None

    owner_obj = data.get("owner") or {}
    return {
        "verified": verified,
        "status": status,
        "error": error,
        "github_repo_id": data.get("id"),
        "owner": owner_obj.get("login") or owner,
        "name": data.get("name") or repo,
        "full_name": data.get("full_name") or f"{owner}/{repo}",
        "github_url": data.get("html_url") or f"https://github.com/{owner}/{repo}",
        "description": data.get("description"),
        "default_branch": data.get("default_branch"),
        "language": data.get("language"),
        "visibility": visibility,
        "is_private": is_private,
        "has_issues": has_issues,
    }


async def get_repository_readme(access_token: str, owner: str, repo: str) -> str:
    """Fetch decoded README content, returning an empty string on failure."""
    try:
        async with _make_client(access_token) as client:
            data = await _get(client, f"/repos/{owner}/{repo}/readme")
        return base64.b64decode(data.get("content", "")).decode("utf-8", errors="replace")
    except Exception as exc:  # noqa: BLE001 - context is optional
        logger.debug("readme_fetch_failed", owner=owner, repo=repo, error=str(exc))
        return ""


async def get_repository_contributing(access_token: str, owner: str, repo: str) -> str:
    """Fetch contribution guidance from common GitHub locations."""
    candidates = (
        "CONTRIBUTING.md",
        ".github/CONTRIBUTING.md",
        "docs/CONTRIBUTING.md",
        "CONTRIBUTING.rst",
    )
    async with _make_client(access_token) as client:
        for path in candidates:
            try:
                data = await _get(client, f"/repos/{owner}/{repo}/contents/{path}")
                content = data.get("content") if isinstance(data, dict) else None
                if content:
                    return base64.b64decode(content).decode("utf-8", errors="replace")
            except GitHubNotFoundError:
                continue
            except GitHubAuthError:
                break
            except Exception:
                continue
    return ""


def _decode_content(data: dict) -> str:
    content = data.get("content") if isinstance(data, dict) else None
    if not content:
        return ""
    try:
        return base64.b64decode(content).decode("utf-8", errors="replace")
    except Exception:
        return ""


async def get_repository_code_context(
    access_token: str,
    owner: str,
    repo: str,
    issue_text: str,
    max_files: int = 5,
) -> str:
    """Fetch a small set of source files likely relevant to the issue.

    This is best-effort: README and issue context remain sufficient if the
    repository tree is unavailable or too large.
    """
    try:
        async with _make_client(access_token) as client:
            repo_data = await _get(client, f"/repos/{owner}/{repo}")
            branch = repo_data.get("default_branch") or "main"
            tree_data = await _get(
                client,
                f"/repos/{owner}/{repo}/git/trees/{branch}",
                params={"recursive": "1"},
            )
    except Exception as exc:  # noqa: BLE001
        logger.debug("code_context_tree_failed", owner=owner, repo=repo, error=str(exc))
        return ""

    excluded_parts = {
        "node_modules", ".git", "vendor", "dist", "build", ".next", "target",
        "__pycache__", "coverage", "package-lock.json", "yarn.lock", "pnpm-lock.yaml",
    }
    code_extensions = {
        ".py", ".js", ".jsx", ".ts", ".tsx", ".go", ".rs", ".java", ".kt",
        ".rb", ".php", ".c", ".cc", ".cpp", ".h", ".hpp", ".cs", ".swift",
        ".md", ".sql", ".sh", ".yaml", ".yml",
    }
    words = {
        word.lower()
        for word in re.findall(r"[A-Za-z][A-Za-z0-9_\-]{2,}", issue_text)
        if len(word) > 3
    }
    mentioned_paths = {
        match.lower().lstrip("./")
        for match in re.findall(r"[A-Za-z0-9_./-]+\.[A-Za-z0-9]{1,8}", issue_text)
    }

    candidates: list[tuple[int, str]] = []
    for item in tree_data.get("tree", []):
        if item.get("type") != "blob":
            continue
        path = item.get("path", "")
        lower = path.lower()
        if any(part in lower for part in excluded_parts):
            continue
        ext = "." + lower.rsplit(".", 1)[-1] if "." in lower else ""
        if ext not in code_extensions:
            continue
        path_words = set(re.findall(r"[a-z0-9_\-]+", lower))
        score = len(words.intersection(path_words))
        if any(lower == m or lower.endswith("/" + m) for m in mentioned_paths):
            score += 10
        if "test" in lower:
            score -= 1
        if score > 0:
            candidates.append((score, path))

    candidates.sort(key=lambda item: (-item[0], item[1]))
    selected = [path for _, path in candidates[:max_files]]
    if not selected:
        return ""

    chunks: list[str] = []
    async with _make_client(access_token) as client:
        for path in selected:
            try:
                data = await _get(client, f"/repos/{owner}/{repo}/contents/{path}")
                text = _decode_content(data)
                if text:
                    chunks.append(f"--- {path} ---\n{text[:4000]}")
            except Exception:
                continue
    return "\n\n".join(chunks)


get_relevant_code_context = get_repository_code_context


# ------ Issues ------

async def fetch_open_issues(
    access_token: str | None,
    owner: str,
    repo: str,
    since: datetime | None = None,
    max_pages: int | None = None,
) -> list[dict]:
    """Fetch open issues from a repository, handling pagination."""
    issues = []
    page = 1
    params: dict = {"state": "open", "per_page": 100, "page": page}
    if since:
        params["since"] = since.isoformat()

    async with _make_client(access_token) as client:
        while True:
            params["page"] = page
            batch = await _get(client, f"/repos/{owner}/{repo}/issues", params=params)
            if not batch:
                break
            # GitHub returns PRs in the issues endpoint — filter them out.
            issues.extend(item for item in batch if "pull_request" not in item)
            if len(batch) < 100 or (max_pages is not None and page >= max_pages):
                break
            page += 1

    return issues


async def get_issue(access_token: str, owner: str, repo: str, issue_number: int) -> dict:
    async with _make_client(access_token) as client:
        return await _get(client, f"/repos/{owner}/{repo}/issues/{issue_number}")


async def get_issue_comments(
    access_token: str,
    owner: str,
    repo: str,
    issue_number: int,
    max_pages: int | None = None,
) -> list[dict]:
    comments = []
    page = 1
    async with _make_client(access_token) as client:
        while True:
            batch = await _get(
                client,
                f"/repos/{owner}/{repo}/issues/{issue_number}/comments",
                params={"per_page": 100, "page": page},
            )
            if not batch:
                break
            comments.extend(batch)
            if len(batch) < 100 or (max_pages is not None and page >= max_pages):
                break
            page += 1
    return comments


async def verify_issue_assignment(
    access_token: str, owner: str, repo: str, issue_number: int, github_username: str
) -> bool:
    """Verify with the GitHub API that a user is currently assigned."""
    issue = await get_issue(access_token, owner, repo, issue_number)
    assignees = issue.get("assignees") or []
    return any(
        str(assignee.get("login", "")).lower() == github_username.lower()
        for assignee in assignees
    )


async def get_issue_events(
    access_token: str | None, owner: str, repo: str, issue_number: int
) -> list[dict]:
    events: list[dict] = []
    page = 1
    async with _make_client(access_token) as client:
        while page <= 5:
            batch = await _get(
                client,
                f"/repos/{owner}/{repo}/issues/{issue_number}/events",
                params={"per_page": 100, "page": page},
            )
            if not batch:
                break
            events.extend(batch)
            if len(batch) < 100:
                break
            page += 1
    return events


async def get_issue_timeline(
    access_token: str, owner: str, repo: str, issue_number: int
) -> list[dict]:
    timeline: list[dict] = []
    page = 1
    async with _make_client(access_token) as client:
        while True:
            batch = await _get(
                client,
                f"/repos/{owner}/{repo}/issues/{issue_number}/timeline",
                params={"per_page": 100, "page": page},
            )
            if not batch:
                break
            timeline.extend(batch)
            if len(batch) < 100:
                break
            page += 1
    return timeline


async def verify_pr_closes_issue(
    access_token: str,
    owner: str,
    repo: str,
    issue_number: int,
    pr_number: int,
) -> bool:
    """Check issue timeline for a cross-reference from the given PR."""
    try:
        timeline = await get_issue_timeline(access_token, owner, repo, issue_number)
    except Exception:
        return False
    for event in timeline:
        source = event.get("source") or {}
        source_issue = source.get("issue") or {}
        if (
            event.get("event") == "cross-referenced"
            and source_issue.get("number") == pr_number
            and source_issue.get("pull_request")
        ):
            return True
    return False


async def get_issue_cross_referenced_prs(
    access_token: str, owner: str, repo: str, issue_number: int
) -> list[str]:
    """Return human-readable summaries of PRs cross-referenced on the issue."""
    try:
        timeline = await get_issue_timeline(access_token, owner, repo, issue_number)
    except Exception:
        return []
    summaries: list[str] = []
    seen_numbers: set[int] = set()
    for event in timeline:
        if event.get("event") != "cross-referenced":
            continue
        source_issue = (event.get("source") or {}).get("issue") or {}
        if not source_issue.get("pull_request"):
            continue
        pr_number = source_issue.get("number")
        if not pr_number or pr_number in seen_numbers:
            continue
        seen_numbers.add(pr_number)
        pr_title = (source_issue.get("title") or "").strip()
        pr_state = source_issue.get("state") or "unknown"
        pr_author = ((source_issue.get("user") or {}).get("login") or "unknown").strip()
        summaries.append(f"PR #{pr_number}: {pr_title} (state={pr_state}, author=@{pr_author})")
    return summaries[:10]


async def post_issue_comment(
    access_token: str, owner: str, repo: str, issue_number: int, body: str
) -> dict:
    """Post a comment using the authenticated contributor's token."""
    async with _make_client(access_token) as client:
        response = await client.post(
            f"/repos/{owner}/{repo}/issues/{issue_number}/comments",
            json={"body": body},
        )
        _check_response(response)
        return response.json()


async def search_user_pull_requests(
    access_token: str | None, github_username: str, max_pages: int = 10
) -> list[dict]:
    """Search GitHub for all pull requests authored by a user."""
    items: list[dict] = []
    page = 1
    async with _make_client(access_token) as client:
        while page <= max_pages:
            data = await _get(
                client,
                "/search/issues",
                params={"q": f"is:pr author:{github_username}", "per_page": 100, "page": page},
            )
            batch = data.get("items") or []
            if not batch:
                break
            items.extend(batch)
            if len(batch) < 100 or len(items) >= int(data.get("total_count") or 0):
                break
            page += 1
    return items


async def search_user_assigned_issues(
    access_token: str | None, github_username: str, max_pages: int = 5
) -> list[dict]:
    """Search GitHub for open issues currently assigned to a user."""
    items: list[dict] = []
    page = 1
    async with _make_client(access_token) as client:
        while page <= max_pages:
            data = await _get(
                client,
                "/search/issues",
                params={
                    "q": f"is:issue is:open assignee:{github_username}",
                    "per_page": 100,
                    "page": page,
                },
            )
            batch = data.get("items") or []
            if not batch:
                break
            items.extend(batch)
            if len(batch) < 100 or len(items) >= int(data.get("total_count") or 0):
                break
            page += 1
    return items


# ------ Pull Requests ------

async def get_pull_request(
    access_token: str | None, owner: str, repo: str, pr_number: int
) -> dict:
    async with _make_client(access_token) as client:
        return await _get(client, f"/repos/{owner}/{repo}/pulls/{pr_number}")


async def fetch_pull_requests(
    access_token: str | None,
    owner: str,
    repo: str,
    state: str = "all",
) -> list[dict]:
    prs = []
    page = 1
    async with _make_client(access_token) as client:
        while True:
            batch = await _get(
                client,
                f"/repos/{owner}/{repo}/pulls",
                params={"state": state, "per_page": 100, "page": page},
            )
            if not batch:
                break
            prs.extend(batch)
            if len(batch) < 100:
                break
            page += 1
    return prs


# ------ Webhook management ------

async def register_webhook(
    access_token: str,
    owner: str,
    repo: str,
    webhook_url: str,
    secret: str,
) -> dict:
    async with _make_client(access_token) as client:
        response = await client.post(
            f"/repos/{owner}/{repo}/hooks",
            json={
                "name": "web",
                "active": True,
                "events": ["issues", "issue_comment", "pull_request", "label"],
                "config": {
                    "url": webhook_url,
                    "content_type": "json",
                    "secret": secret,
                    "insecure_ssl": "0",
                },
            },
        )
        _check_response(response)
        return response.json()


async def delete_webhook(
    access_token: str, owner: str, repo: str, hook_id: int
) -> None:
    async with _make_client(access_token) as client:
        response = await client.delete(f"/repos/{owner}/{repo}/hooks/{hook_id}")
        if response.status_code not in (204, 404):
            _check_response(response)


# ------ PR → Issue link extraction ------

def _canonical_keyword(keyword: str) -> str:
    lowered = keyword.lower()
    if lowered.startswith("fix"):
        return "fixes"
    if lowered.startswith("close"):
        return "closes"
    if lowered.startswith("resolve"):
        return "resolves"
    return lowered


def extract_issue_links_from_text(text: str | None) -> list[tuple[int, str]]:
    """Parse a PR body for closing keywords such as ``Fixes #42``."""
    if not text:
        return []
    matches: list[tuple[int, str]] = []
    seen: set[tuple[int, str]] = set()
    for match in ISSUE_LINK_PATTERN.finditer(text):
        keyword = _canonical_keyword(match.group(1))
        issue_num = int(match.group(2))
        pair = (issue_num, keyword)
        if pair not in seen:
            seen.add(pair)
            matches.append(pair)
    return matches


CROSS_REPO_ISSUE_LINK_PATTERN = re.compile(
    r"\b(fix(?:e[sd])?|close[sd]?|resolve[sd]?)\b\s*:?\s*([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)#(\d+)",
    re.IGNORECASE,
)


def extract_cross_repo_links(text: str | None) -> list[tuple[str, str, int, str]]:
    """Parse cross-repo closing keywords such as ``Fixes owner/repo#42``."""
    if not text:
        return []
    matches: list[tuple[str, str, int, str]] = []
    seen: set[tuple[str, str, int, str]] = set()
    for match in CROSS_REPO_ISSUE_LINK_PATTERN.finditer(text):
        keyword = _canonical_keyword(match.group(1))
        owner = match.group(2)
        repo_name = match.group(3)
        issue_num = int(match.group(4))
        item = (owner, repo_name, issue_num, keyword)
        if item not in seen:
            seen.add(item)
            matches.append(item)
    return matches
