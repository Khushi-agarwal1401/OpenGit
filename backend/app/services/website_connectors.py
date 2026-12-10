"""Official program website connectors for NSOC and WOCS.

Prefers official structured APIs or embedded structured payloads when available,
follows official project detail pages when present, handles pagination,
respects robots.txt and polite rate limits, retries transient failures with
exponential backoff, and falls back to Playwright only for JS-rendered pages.
"""
import asyncio
import hashlib
import importlib
import ipaddress
import json
import re
import socket
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse
from urllib.robotparser import RobotFileParser

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.core.config import settings
from app.core.logging import get_logger
from app.services.github_service import normalize_github_repo_url

logger = get_logger(__name__)

USER_AGENT = "OpenGit-ContributionTracker/1.0 (+https://github.com/opengit)"
GITHUB_REPO_IN_TEXT_RE = re.compile(
    r"https?://(?:www\.)?github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)",
    re.IGNORECASE,
)


class ConnectorError(RuntimeError):
    """Raised when an official website connector fails to collect projects."""


class RobotsDisallowedError(ConnectorError):
    """Raised when robots.txt disallows scraping a target path."""


class UnsafeUrlError(ConnectorError):
    """Raised when a URL points to a private, local, or disallowed network target."""


_BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata.google.internal",
    "metadata",
}


def _is_ip_public(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    ):
        return False
    return True


def validate_public_http_url(url: str | None, *, resolve_dns: bool = True) -> str:
    """Ensure a URL is a public http/https endpoint and not an internal/private SSRF target."""
    if not url or not isinstance(url, str):
        raise UnsafeUrlError("A valid public http or https URL is required.")
    raw = url.strip()
    parsed = urlparse(raw)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise UnsafeUrlError("Only http and https URLs are allowed.")
    if parsed.username or parsed.password:
        raise UnsafeUrlError("URLs containing embedded credentials are not allowed.")

    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise UnsafeUrlError("URL must include a hostname.")
    if host in _BLOCKED_HOSTNAMES or host.endswith((".local", ".internal", ".localhost")):
        raise UnsafeUrlError(f"Access to internal host '{host}' is not allowed.")

    try:
        ip_obj = ipaddress.ip_address(host)
    except ValueError:
        ip_obj = None

    if ip_obj is not None:
        if not _is_ip_public(ip_obj):
            raise UnsafeUrlError("Private, loopback, or link-local IP addresses are not allowed.")
        return raw

    if resolve_dns:
        try:
            infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
            for info in infos:
                sockaddr = info[4]
                if not sockaddr:
                    continue
                ip_str = sockaddr[0].split("%")[0]
                try:
                    resolved_ip = ipaddress.ip_address(ip_str)
                except ValueError:
                    continue
                if not _is_ip_public(resolved_ip):
                    raise UnsafeUrlError(
                        f"Host '{host}' resolves to a private or internal address."
                    )
        except OSError:
            # DNS may be unavailable in offline/mocked tests; literal private targets are already blocked.
            pass

    return raw


class _TransientHTTPError(Exception):
    """Internal marker for retryable HTTP 429/5xx responses."""


@dataclass
class DiscoveredProject:
    program_slug: str
    name: str
    source_url: str
    collected_at: datetime
    external_id: str | None = None
    description: str | None = None
    technologies: list[str] = field(default_factory=list)
    admin_name: str | None = None
    admin_github: str | None = None
    mentors: list[dict[str, str]] = field(default_factory=list)
    difficulty: str | None = None
    project_page_url: str | None = None
    github_url: str | None = None
    raw_payload: dict[str, Any] = field(default_factory=dict)

    @property
    def normalized_project_url(self) -> str | None:
        return normalize_project_url(self.project_page_url)

    @property
    def dedup_key(self) -> str:
        if self.external_id and self.external_id.strip():
            return f"id:{self.external_id.strip()}"
        if self.normalized_project_url:
            return f"url:{self.normalized_project_url}"
        slug = re.sub(r"[^a-z0-9]+", "-", self.name.lower()).strip("-")
        return f"name:{slug or 'project'}"

    @property
    def content_hash(self) -> str:
        payload = {
            "name": (self.name or "").strip(),
            "description": (self.description or "").strip(),
            "technologies": sorted(t.strip() for t in self.technologies if t.strip()),
            "admin_name": (self.admin_name or "").strip(),
            "admin_github": (self.admin_github or "").strip(),
            "mentors": self.mentors,
            "difficulty": (self.difficulty or "").strip(),
            "project_page_url": self.normalized_project_url or "",
            "github_url": (self.github_url or "").strip(),
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def normalize_project_url(url: str | None) -> str | None:
    if not url or not isinstance(url, str):
        return None
    raw = url.strip()
    if not raw:
        return None
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    clean_query = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if not k.lower().startswith("utm_")
    ]
    path = parsed.path.rstrip("/") or "/"
    return urlunparse(
        (
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            path,
            "",
            urlencode(clean_query),
            parsed.fragment,
        )
    )


def normalize_github_handle(value: str | None) -> str | None:
    if not value or not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    if raw.startswith("@"):
        raw = raw[1:]
    m = re.search(r"github\.com/([A-Za-z0-9-]+)", raw, re.IGNORECASE)
    if m:
        return m.group(1)
    if re.match(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$", raw):
        return raw
    return raw


def _make_http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json, text/html;q=0.9, */*;q=0.8",
        },
        timeout=25.0,
        follow_redirects=True,
    )


@retry(
    retry=retry_if_exception_type((_TransientHTTPError, httpx.RequestError)),
    wait=wait_exponential(multiplier=1, min=1, max=8),
    stop=stop_after_attempt(3),
    reraise=True,
)
async def _http_get(
    client: httpx.AsyncClient, url: str, params: dict[str, Any] | None = None
) -> httpx.Response:
    validate_public_http_url(url)
    response = await client.get(url, params=params)
    # Re-validate final URL after any redirects to prevent open-redirect SSRF.
    if response.url is not None:
        validate_public_http_url(str(response.url))
    if response.status_code == 429 or response.status_code >= 500:
        raise _TransientHTTPError(f"HTTP {response.status_code} for {url}")
    response.raise_for_status()
    return response


async def check_robots_allowed(
    client: httpx.AsyncClient,
    target_url: str,
    robots_cache: dict[str, RobotFileParser | None],
) -> bool:
    """Respect robots.txt when present; allow if missing (404) or HTML SPA fallback."""
    parsed = urlparse(target_url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    if origin not in robots_cache:
        robots_url = f"{origin}/robots.txt"
        parser: RobotFileParser | None = None
        try:
            resp = await client.get(robots_url, timeout=10.0)
            content_type = (resp.headers.get("content-type") or "").lower()
            if resp.status_code == 200 and "html" not in content_type and "<html" not in resp.text[:200].lower():
                rp = RobotFileParser()
                rp.parse(resp.text.splitlines())
                parser = rp
        except Exception as exc:  # noqa: BLE001
            logger.debug("robots_fetch_skipped", url=robots_url, error=str(exc))
        robots_cache[origin] = parser

    cached = robots_cache[origin]
    if cached is None:
        return True
    return cached.can_fetch(USER_AGENT, target_url)


async def _polite_delay() -> None:
    delay = max(0.0, float(settings.WEBSITE_SYNC_REQUEST_DELAY_SECONDS))
    if delay > 0:
        await asyncio.sleep(delay)


def _extract_balanced_json_object(text: str, start_idx: int) -> dict[str, Any] | None:
    depth = 0
    in_str = False
    escaped = False
    for i in range(start_idx, len(text)):
        ch = text[i]
        if escaped:
            escaped = False
            continue
        if ch == "\\":
            escaped = True
            continue
        if ch == '"':
            in_str = not in_str
            continue
        if not in_str:
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start_idx : i + 1])
                    except json.JSONDecodeError:
                        return None
    return None


def _decode_nextjs_rsc_payload(html: str) -> str:
    """Decode Next.js App Router self.__next_f.push([1, "..."]) chunks safely."""
    chunks: list[str] = []
    for match in re.finditer(r"self\.__next_f\.push\((\[.*?\])\)</script>", html, re.S):
        try:
            arr = json.loads(match.group(1))
            if isinstance(arr, list) and len(arr) >= 2 and isinstance(arr[1], str):
                chunks.append(arr[1])
        except json.JSONDecodeError:
            continue
    return "".join(chunks)


class _HtmlNode:
    """Lightweight stdlib HTML DOM node for scraping without extra parser dependencies."""

    __slots__ = ("tag", "attrs", "parent", "children", "text_parts")

    def __init__(self, tag: str, attrs: dict[str, str], parent: "_HtmlNode | None") -> None:
        self.tag = tag.lower()
        self.attrs = attrs
        self.parent = parent
        self.children: list[_HtmlNode] = []
        self.text_parts: list[str] = []

    @property
    def classes(self) -> set[str]:
        return {c for c in (self.attrs.get("class") or "").split() if c}

    def text_content(self) -> str:
        buf = list(self.text_parts)
        for child in self.children:
            buf.append(child.text_content())
        return "".join(buf)

    def iter_descendants(self) -> list["_HtmlNode"]:
        out: list[_HtmlNode] = []
        stack = list(reversed(self.children))
        while stack:
            node = stack.pop()
            out.append(node)
            stack.extend(reversed(node.children))
        return out

    def find_all(self, *, tags: set[str] | None = None, class_name: str | None = None) -> list["_HtmlNode"]:
        matches: list[_HtmlNode] = []
        for node in self.iter_descendants():
            if tags is not None and node.tag not in tags:
                continue
            if class_name is not None and class_name not in node.classes:
                continue
            matches.append(node)
        return matches


class _TreeBuilder(HTMLParser):
    _VOID_TAGS = {
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _HtmlNode("document", {}, None)
        self.current = self.root

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        node = _HtmlNode(tag, attr_map, self.current)
        self.current.children.append(node)
        if tag.lower() not in self._VOID_TAGS:
            self.current = node

    def handle_endtag(self, tag: str) -> None:
        target = tag.lower()
        cursor: _HtmlNode | None = self.current
        while cursor is not None and cursor is not self.root:
            if cursor.tag == target:
                self.current = cursor.parent or self.root
                return
            cursor = cursor.parent

    def handle_data(self, data: str) -> None:
        self.current.text_parts.append(data)


def _parse_html_tree(html: str) -> _HtmlNode:
    builder = _TreeBuilder()
    builder.feed(html or "")
    builder.close()
    return builder.root


def _load_async_playwright():
    try:
        mod = importlib.import_module("playwright.async_api")
        return mod.async_playwright
    except ImportError as exc:
        raise ConnectorError(
            "Playwright is required to render this JavaScript page but is not installed."
        ) from exc


def _extract_github_url_from_html(html: str) -> str | None:
    try:
        doc = _parse_html_tree(html)
        for anchor in doc.find_all(tags={"a"}):
            normalized = normalize_github_repo_url(anchor.attrs.get("href"))
            if normalized:
                return normalized
    except Exception:  # noqa: BLE001
        pass
    m = GITHUB_REPO_IN_TEXT_RE.search(html)
    if m:
        return normalize_github_repo_url(m.group(0))
    return None


async def _render_page_with_playwright(url: str, wait_selector: str | None = None) -> str:
    """Render a JS-driven page with Playwright only when static/API extraction is insufficient."""
    validate_public_http_url(url)
    async_playwright = _load_async_playwright()

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        try:
            page = await browser.new_page(user_agent=USER_AGENT)
            await page.goto(url, wait_until="networkidle", timeout=30000)
            if wait_selector:
                try:
                    await page.wait_for_selector(wait_selector, timeout=15000)
                except Exception:  # noqa: BLE001
                    pass
            return await page.content()
        finally:
            await browser.close()


async def _enrich_from_detail_page(
    client: httpx.AsyncClient,
    project: DiscoveredProject,
    robots_cache: dict[str, RobotFileParser | None],
) -> None:
    """Follow an official project detail page if distinct from the directory URL."""
    page_url = project.project_page_url
    if not page_url:
        return
    parsed_page = urlparse(page_url)
    parsed_src = urlparse(project.source_url)
    # Skip fragment-only links on the same listing page
    if (
        parsed_page.netloc.lower() == parsed_src.netloc.lower()
        and parsed_page.path.rstrip("/") == parsed_src.path.rstrip("/")
        and parsed_page.query == parsed_src.query
    ):
        return
    if not await check_robots_allowed(client, page_url, robots_cache):
        return

    try:
        await _polite_delay()
        resp = await _http_get(client, page_url)
        html = resp.text
        if not project.github_url:
            project.github_url = _extract_github_url_from_html(html)
        doc = _parse_html_tree(html)
        if not project.description:
            for meta in doc.find_all(tags={"meta"}):
                if meta.attrs.get("name", "").lower() == "description":
                    content = meta.attrs.get("content", "").strip()
                    if content:
                        project.description = content
                        break
        if not project.github_url and ("__next" in html or "loading" in html.lower()):
            rendered = await _render_page_with_playwright(page_url)
            project.github_url = _extract_github_url_from_html(rendered)
    except Exception as exc:  # noqa: BLE001
        logger.debug("detail_page_enrich_failed", url=page_url, error=str(exc))


class NSOCConnector:
    """Connector for official NSOC projects (https://www.nsoc.in/projects)."""

    program_slug = "nsoc"

    def __init__(
        self,
        source_url: str | None = None,
        api_url: str | None = None,
    ) -> None:
        self.source_url = source_url or settings.NSOC_PROJECTS_URL
        self.api_url = api_url or settings.NSOC_PROJECTS_API_URL

    async def fetch_projects(self) -> list[DiscoveredProject]:
        robots_cache: dict[str, RobotFileParser | None] = {}
        async with _make_http_client() as client:
            if not await check_robots_allowed(client, self.source_url, robots_cache):
                raise RobotsDisallowedError(
                    f"robots.txt disallows accessing {self.source_url}"
                )

            try:
                if await check_robots_allowed(client, self.api_url, robots_cache):
                    projects = await self._fetch_via_official_api(client)
                    if projects:
                        for proj in projects:
                            await _enrich_from_detail_page(client, proj, robots_cache)
                        return projects
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "nsoc_api_fetch_failed_trying_playwright",
                    api_url=self.api_url,
                    error=str(exc),
                )

            # Fallback to Playwright for JS-rendered directory + pagination
            projects = await self._fetch_via_playwright()
            for proj in projects:
                await _enrich_from_detail_page(client, proj, robots_cache)
            return projects

    async def _fetch_via_official_api(
        self, client: httpx.AsyncClient
    ) -> list[DiscoveredProject]:
        collected_at = datetime.now(timezone.utc)
        all_projects: list[DiscoveredProject] = []
        seen_keys: set[str] = set()
        page = 1
        max_pages = 50

        while page <= max_pages:
            if page > 1:
                await _polite_delay()
            resp = await _http_get(
                client, self.api_url, params={"page": page, "limit": 100}
            )
            payload = resp.json()
            data = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(data, dict):
                raise ConnectorError("Unexpected NSOC API response structure")

            raw_items = data.get("projects") or []
            for item in raw_items:
                if not isinstance(item, dict):
                    continue
                proj = self._map_api_item(item, collected_at)
                if proj and proj.dedup_key not in seen_keys:
                    seen_keys.add(proj.dedup_key)
                    all_projects.append(proj)

            pagination = data.get("pagination") or {}
            total_pages = int(pagination.get("totalPages") or 1)
            has_next = bool(pagination.get("hasNext"))
            if not has_next and page >= total_pages:
                break
            if not raw_items:
                break
            page += 1

        logger.info("nsoc_api_discovered", count=len(all_projects), pages=page)
        return all_projects

    def _map_api_item(
        self, item: dict[str, Any], collected_at: datetime
    ) -> DiscoveredProject | None:
        title = str(item.get("title") or item.get("name") or "").strip()
        if not title:
            return None
        external_id = str(item.get("_id") or item.get("id") or "").strip() or None
        raw_github = item.get("githubLink") or item.get("githubUrl") or item.get("repository")
        github_url = normalize_github_repo_url(raw_github)

        admin = item.get("admin") if isinstance(item.get("admin"), dict) else {}
        admin_name = str(admin.get("name") or "").strip() or None
        admin_github = normalize_github_handle(admin.get("github"))

        mentors: list[dict[str, str]] = []
        if admin_name or admin_github:
            mentor_entry: dict[str, str] = {"role": "Project Admin"}
            if admin_name:
                mentor_entry["name"] = admin_name
            if admin_github:
                mentor_entry["github"] = admin_github
            mentors.append(mentor_entry)

        for m in item.get("mentors") or []:
            if isinstance(m, dict) and (m.get("name") or m.get("github")):
                entry = {"role": "Mentor"}
                if m.get("name"):
                    entry["name"] = str(m["name"]).strip()
                if m.get("github"):
                    entry["github"] = normalize_github_handle(m["github"]) or ""
                mentors.append(entry)

        tech_stack = [
            str(t).strip()
            for t in (item.get("techStack") or item.get("technologies") or [])
            if str(t).strip()
        ]
        detail_url = item.get("projectUrl") or item.get("url")
        if detail_url:
            project_page_url = urljoin(self.source_url, str(detail_url))
        elif external_id:
            project_page_url = f"{self.source_url.rstrip('/')}#{external_id}"
        else:
            project_page_url = self.source_url

        return DiscoveredProject(
            program_slug="nsoc",
            external_id=external_id,
            name=title,
            description=str(item.get("description") or "").strip() or None,
            technologies=tech_stack,
            admin_name=admin_name,
            admin_github=admin_github,
            mentors=mentors,
            project_page_url=project_page_url,
            source_url=self.source_url,
            github_url=github_url,
            collected_at=collected_at,
            raw_payload=item,
        )

    async def _fetch_via_playwright(self) -> list[DiscoveredProject]:
        async_playwright = _load_async_playwright()

        collected_at = datetime.now(timezone.utc)
        discovered: list[DiscoveredProject] = []
        seen_keys: set[str] = set()

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            try:
                page = await browser.new_page(user_agent=USER_AGENT)
                await page.goto(self.source_url, wait_until="networkidle", timeout=35000)
                await page.wait_for_selector(".project-card", timeout=15000)

                for _ in range(50):
                    html = await page.content()
                    for proj in self._parse_cards_from_html(html, collected_at):
                        if proj.dedup_key not in seen_keys:
                            seen_keys.add(proj.dedup_key)
                            discovered.append(proj)

                    next_btn = page.locator(
                        'button[aria-label="Go to next project page"]'
                    )
                    if await next_btn.count() == 0 or await next_btn.is_disabled():
                        break
                    await next_btn.click()
                    await page.wait_for_timeout(1200)
                    await page.wait_for_selector(".project-card", timeout=15000)
            finally:
                await browser.close()

        return discovered

    def _parse_cards_from_html(
        self, html: str, collected_at: datetime
    ) -> list[DiscoveredProject]:
        doc = _parse_html_tree(html)
        results: list[DiscoveredProject] = []
        for card in doc.find_all(tags={"article"}, class_name="project-card"):
            if "project-card--loading" in card.classes:
                continue
            title_els = card.find_all(tags={"h3"})
            name = title_els[0].text_content().strip() if title_els else ""
            if not name:
                continue
            desc_els = card.find_all(class_name="project-card__description")
            description = desc_els[0].text_content().strip() if desc_els else None
            technologies: list[str] = []
            for stack_el in card.find_all(class_name="project-card__stack"):
                for span in stack_el.find_all(tags={"span"}):
                    text = span.text_content().strip()
                    if text and not text.startswith("+"):
                        technologies.append(text)
            admin_name = None
            for maint_el in card.find_all(class_name="project-card__maintainer"):
                strongs = maint_el.find_all(tags={"strong"})
                if strongs:
                    admin_name = strongs[0].text_content().strip() or None
                    break
            admin_github = None
            for socials_el in card.find_all(class_name="project-card__socials"):
                for anchor in socials_el.find_all(tags={"a"}):
                    href = anchor.attrs.get("href", "")
                    if "github.com" in href.lower():
                        admin_github = normalize_github_handle(href)
                        if admin_github:
                            break
                if admin_github:
                    break
            repo_links = card.find_all(tags={"a"}, class_name="project-card__repo")
            github_url = (
                normalize_github_repo_url(repo_links[0].attrs.get("href"))
                if repo_links
                else None
            )
            slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
            results.append(
                DiscoveredProject(
                    program_slug="nsoc",
                    external_id=None,
                    name=name,
                    description=description,
                    technologies=technologies,
                    admin_name=admin_name,
                    admin_github=admin_github,
                    mentors=(
                        [{"name": admin_name or "", "github": admin_github or "", "role": "Project Admin"}]
                        if (admin_name or admin_github)
                        else []
                    ),
                    project_page_url=f"{self.source_url.rstrip('/')}#{slug}",
                    source_url=self.source_url,
                    github_url=github_url,
                    collected_at=collected_at,
                    raw_payload={"name": name, "github_url": github_url},
                )
            )
        return results


class WOCSConnector:
    """Connector for official WOCS projects (https://woc.codesocial.tech/projects)."""

    program_slug = "wocs"

    def __init__(self, source_url: str | None = None) -> None:
        self.source_url = source_url or settings.WOCS_PROJECTS_URL

    async def fetch_projects(self) -> list[DiscoveredProject]:
        robots_cache: dict[str, RobotFileParser | None] = {}
        async with _make_http_client() as client:
            if not await check_robots_allowed(client, self.source_url, robots_cache):
                raise RobotsDisallowedError(
                    f"robots.txt disallows accessing {self.source_url}"
                )

            collected_at = datetime.now(timezone.utc)
            all_projects: list[DiscoveredProject] = []
            seen_keys: set[str] = set()
            visited_urls: set[str] = set()
            urls_to_visit: list[str] = [self.source_url]

            while urls_to_visit and len(visited_urls) < 25:
                current_url = urls_to_visit.pop(0)
                norm_url = normalize_project_url(current_url) or current_url
                if norm_url in visited_urls:
                    continue
                if not await check_robots_allowed(client, current_url, robots_cache):
                    continue
                visited_urls.add(norm_url)

                if len(visited_urls) > 1:
                    await _polite_delay()

                resp = await _http_get(client, current_url)
                html = resp.text

                page_projects = self._extract_from_rsc(html, current_url, collected_at)
                if not page_projects:
                    page_projects = self._extract_from_html_cards(
                        html, current_url, collected_at
                    )

                for proj in page_projects:
                    if proj.dedup_key not in seen_keys:
                        seen_keys.add(proj.dedup_key)
                        all_projects.append(proj)

                for next_url in self._find_pagination_urls(html, current_url):
                    norm_next = normalize_project_url(next_url) or next_url
                    if norm_next not in visited_urls and next_url not in urls_to_visit:
                        urls_to_visit.append(next_url)

            # Fallback to Playwright only if static HTML/RSC yielded nothing
            if not all_projects:
                rendered_html = await _render_page_with_playwright(
                    self.source_url, wait_selector='a[href*="github.com"]'
                )
                all_projects = self._extract_from_rsc(
                    rendered_html, self.source_url, collected_at
                ) or self._extract_from_html_cards(
                    rendered_html, self.source_url, collected_at
                )

            for proj in all_projects:
                await _enrich_from_detail_page(client, proj, robots_cache)

            logger.info("wocs_discovered", count=len(all_projects))
            return all_projects

    def _extract_from_rsc(
        self, html: str, page_url: str, collected_at: datetime
    ) -> list[DiscoveredProject]:
        decoded = _decode_nextjs_rsc_payload(html)
        if not decoded:
            return []

        projects: list[DiscoveredProject] = []
        for match in re.finditer(r'\{"projects"\s*:\s*\[', decoded):
            obj = _extract_balanced_json_object(decoded, match.start())
            if not obj or not isinstance(obj.get("projects"), list):
                continue
            for item in obj["projects"]:
                if not isinstance(item, dict):
                    continue
                mapped = self._map_wocs_item(item, page_url, collected_at)
                if mapped:
                    projects.append(mapped)
        return projects

    def _map_wocs_item(
        self, item: dict[str, Any], page_url: str, collected_at: datetime
    ) -> DiscoveredProject | None:
        title = str(item.get("title") or item.get("name") or "").strip()
        if not title:
            return None
        external_id = str(item.get("id") or item.get("_id") or "").strip() or None
        raw_repo = item.get("repository") or item.get("github") or item.get("githubUrl")
        github_url = normalize_github_repo_url(raw_repo)

        mentors: list[dict[str, str]] = []
        seen_mentors: set[tuple[str, str]] = set()
        for role, key in (("Project Admin", "maintainers"), ("Mentor", "mentors")):
            for person in item.get(key) or []:
                if not isinstance(person, dict):
                    continue
                p_name = str(person.get("name") or "").strip()
                p_github = normalize_github_handle(person.get("github")) or ""
                if not p_name and not p_github:
                    continue
                sig = (p_name.lower(), p_github.lower())
                if sig in seen_mentors:
                    continue
                seen_mentors.add(sig)
                mentors.append({"name": p_name or p_github, "github": p_github, "role": role})

        primary_admin = mentors[0] if mentors else {}
        tags = [
            str(t).strip()
            for t in (item.get("tags") or item.get("techStack") or item.get("technologies") or [])
            if str(t).strip()
        ]

        detail_href = item.get("url") or item.get("projectUrl")
        if detail_href:
            project_page_url = urljoin(page_url, str(detail_href))
        elif external_id:
            project_page_url = f"{self.source_url.rstrip('/')}#project-{external_id}"
        else:
            project_page_url = page_url

        return DiscoveredProject(
            program_slug="wocs",
            external_id=external_id,
            name=title,
            description=str(item.get("description") or "").strip() or None,
            technologies=tags,
            admin_name=primary_admin.get("name") or None,
            admin_github=primary_admin.get("github") or None,
            mentors=mentors,
            difficulty=str(item.get("difficulty") or "").strip() or None,
            project_page_url=project_page_url,
            source_url=self.source_url,
            github_url=github_url,
            collected_at=collected_at,
            raw_payload=item,
        )

    def _extract_from_html_cards(
        self, html: str, page_url: str, collected_at: datetime
    ) -> list[DiscoveredProject]:
        doc = _parse_html_tree(html)
        results: list[DiscoveredProject] = []
        seen_names: set[str] = set()

        for repo_link in doc.find_all(tags={"a"}):
            href_val = repo_link.attrs.get("href", "")
            if "github.com/" not in href_val.lower():
                continue
            github_url = normalize_github_repo_url(href_val)
            if not github_url:
                continue
            card = repo_link.parent
            for _ in range(5):
                if card is None:
                    break
                if card.find_all(tags={"h2", "h3", "h4"}):
                    break
                card = card.parent
            if card is None:
                continue
            headings = card.find_all(tags={"h2", "h3", "h4"})
            name = headings[0].text_content().strip() if headings else ""
            if not name or name.lower() in seen_names:
                continue
            seen_names.add(name.lower())

            paragraphs = [
                p.text_content().strip()
                for p in card.find_all(tags={"p"})
                if p.text_content().strip()
            ]
            description = max(paragraphs, key=len) if paragraphs else None
            tags = [
                el.text_content().strip()
                for el in card.find_all(tags={"span"})
                if 1 <= len(el.text_content().strip()) <= 30
                and el.text_content().strip() != name
            ][:10]

            detail_link = None
            for anchor in card.find_all(tags={"a"}):
                href = anchor.attrs.get("href", "")
                if "/projects/" in href:
                    detail_link = urljoin(page_url, href)
                    break

            slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
            results.append(
                DiscoveredProject(
                    program_slug="wocs",
                    external_id=None,
                    name=name,
                    description=description,
                    technologies=tags,
                    project_page_url=detail_link or f"{self.source_url.rstrip('/')}#{slug}",
                    source_url=self.source_url,
                    github_url=github_url,
                    collected_at=collected_at,
                    raw_payload={"name": name, "github_url": github_url},
                )
            )
        return results

    def _find_pagination_urls(self, html: str, base_url: str) -> list[str]:
        doc = _parse_html_tree(html)
        urls: list[str] = []
        base_host = urlparse(base_url).netloc.lower()
        for a in doc.find_all(tags={"a"}):
            href = a.attrs.get("href", "")
            if not href:
                continue
            rel = a.attrs.get("rel", "").lower().split()
            if "next" in rel or re.search(r"[?&]page=\d+", href):
                full = urljoin(base_url, href)
                if urlparse(full).netloc.lower() == base_host:
                    urls.append(full)
        return urls


class GenericWebsiteConnector:
    """Best-effort connector for arbitrary public open-source program project pages."""

    def __init__(
        self,
        program_slug: str,
        source_url: str,
        *,
        max_pages: int = 15,
    ) -> None:
        self.program_slug = program_slug.strip().lower()
        self.source_url = validate_public_http_url(source_url)
        self.max_pages = max_pages

    async def fetch_projects(self) -> list[DiscoveredProject]:
        robots_cache: dict[str, RobotFileParser | None] = {}
        async with _make_http_client() as client:
            if not await check_robots_allowed(client, self.source_url, robots_cache):
                raise RobotsDisallowedError(
                    f"robots.txt disallows accessing {self.source_url}"
                )

            collected_at = datetime.now(timezone.utc)
            all_projects: list[DiscoveredProject] = []
            seen_keys: set[str] = set()
            seen_repos: set[str] = set()
            visited_urls: set[str] = set()
            urls_to_visit: list[str] = [self.source_url]

            while urls_to_visit and len(visited_urls) < self.max_pages:
                current_url = urls_to_visit.pop(0)
                validate_public_http_url(current_url)
                norm_url = normalize_project_url(current_url) or current_url
                if norm_url in visited_urls:
                    continue
                if not await check_robots_allowed(client, current_url, robots_cache):
                    continue
                visited_urls.add(norm_url)

                if len(visited_urls) > 1:
                    await _polite_delay()

                resp = await _http_get(client, current_url)
                html = resp.text

                page_projects = self._extract_projects_from_html(
                    html, current_url, collected_at
                )
                for proj in page_projects:
                    repo_key = (proj.github_url or "").lower()
                    if repo_key and repo_key in seen_repos:
                        continue
                    if proj.dedup_key not in seen_keys:
                        seen_keys.add(proj.dedup_key)
                        if repo_key:
                            seen_repos.add(repo_key)
                        all_projects.append(proj)

                for next_url in self._find_candidate_links(html, current_url):
                    norm_next = normalize_project_url(next_url) or next_url
                    if norm_next not in visited_urls and next_url not in urls_to_visit:
                        urls_to_visit.append(next_url)

            if not all_projects:
                try:
                    rendered_html = await _render_page_with_playwright(
                        self.source_url, wait_selector='a[href*="github.com"]'
                    )
                    for proj in self._extract_projects_from_html(
                        rendered_html, self.source_url, collected_at
                    ):
                        repo_key = (proj.github_url or "").lower()
                        if repo_key and repo_key in seen_repos:
                            continue
                        if proj.dedup_key not in seen_keys:
                            seen_keys.add(proj.dedup_key)
                            if repo_key:
                                seen_repos.add(repo_key)
                            all_projects.append(proj)
                except ConnectorError:
                    # Playwright may be absent in lightweight environments; return static findings.
                    pass

            for proj in all_projects:
                if not proj.github_url:
                    await _enrich_from_detail_page(client, proj, robots_cache)

            logger.info(
                "generic_program_discovered",
                program=self.program_slug,
                count=len(all_projects),
            )
            return all_projects

    def _extract_projects_from_html(
        self, html: str, page_url: str, collected_at: datetime
    ) -> list[DiscoveredProject]:
        # 1. Try embedded Next.js RSC project arrays first (structured data)
        rsc_projects = self._extract_from_rsc(html, page_url, collected_at)
        if rsc_projects:
            return rsc_projects

        # 2. Extract structured cards or GitHub repo links from HTML
        doc = _parse_html_tree(html)
        results: list[DiscoveredProject] = []
        seen_repos: set[str] = set()

        for anchor in doc.find_all(tags={"a"}):
            href = anchor.attrs.get("href", "")
            github_url = normalize_github_repo_url(href)
            if not github_url:
                continue
            repo_key = github_url.lower()
            if repo_key in seen_repos:
                continue
            seen_repos.add(repo_key)

            card = anchor.parent
            for _ in range(5):
                if card is None:
                    break
                if card.find_all(tags={"h1", "h2", "h3", "h4"}):
                    break
                card = card.parent

            name = ""
            description = None
            tags: list[str] = []
            if card is not None and card is not doc:
                headings = card.find_all(tags={"h2", "h3", "h4", "h1"})
                if headings:
                    name = headings[0].text_content().strip()
                paragraphs = [
                    p.text_content().strip()
                    for p in card.find_all(tags={"p"})
                    if p.text_content().strip()
                ]
                description = max(paragraphs, key=len) if paragraphs else None
                tags = [
                    el.text_content().strip()
                    for el in card.find_all(tags={"span"})
                    if 1 <= len(el.text_content().strip()) <= 30
                    and el.text_content().strip() != name
                ][:8]

            if not name:
                link_text = anchor.text_content().strip()
                if link_text and link_text.lower() not in {"github", "repo", "repository", "view", "code", "source"}:
                    name = link_text
                else:
                    # Derive display name from owner/repo
                    name = github_url.rstrip("/").split("/")[-1]

            results.append(
                DiscoveredProject(
                    program_slug=self.program_slug,
                    external_id=None,
                    name=name[:200],
                    description=description,
                    technologies=tags,
                    project_page_url=f"{self.source_url.rstrip('/')}#{re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-') or 'repo'}",
                    source_url=self.source_url,
                    github_url=github_url,
                    collected_at=collected_at,
                    raw_payload={"name": name, "github_url": github_url, "page_url": page_url},
                )
            )

        # 3. Text-only fallback for GitHub URLs not wrapped in <a> tags
        if not results:
            for m in GITHUB_REPO_IN_TEXT_RE.finditer(html):
                github_url = normalize_github_repo_url(m.group(0))
                if not github_url or github_url.lower() in seen_repos:
                    continue
                seen_repos.add(github_url.lower())
                repo_name = github_url.rstrip("/").split("/")[-1]
                results.append(
                    DiscoveredProject(
                        program_slug=self.program_slug,
                        external_id=None,
                        name=repo_name,
                        project_page_url=f"{self.source_url.rstrip('/')}#{repo_name.lower()}",
                        source_url=self.source_url,
                        github_url=github_url,
                        collected_at=collected_at,
                        raw_payload={"name": repo_name, "github_url": github_url},
                    )
                )

        return results

    def _extract_from_rsc(
        self, html: str, page_url: str, collected_at: datetime
    ) -> list[DiscoveredProject]:
        decoded = _decode_nextjs_rsc_payload(html)
        if not decoded:
            return []
        wocs_helper = WOCSConnector(source_url=self.source_url)
        projects: list[DiscoveredProject] = []
        for match in re.finditer(r'\{"projects"\s*:\s*\[', decoded):
            obj = _extract_balanced_json_object(decoded, match.start())
            if not obj or not isinstance(obj.get("projects"), list):
                continue
            for item in obj["projects"]:
                if not isinstance(item, dict):
                    continue
                mapped = wocs_helper._map_wocs_item(item, page_url, collected_at)
                if mapped:
                    mapped.program_slug = self.program_slug
                    projects.append(mapped)
        return projects

    def _find_candidate_links(self, html: str, base_url: str) -> list[str]:
        doc = _parse_html_tree(html)
        urls: list[str] = []
        base_host = urlparse(base_url).netloc.lower()
        for a in doc.find_all(tags={"a"}):
            href = (a.attrs.get("href") or "").strip()
            if not href:
                continue
            rel = (a.attrs.get("rel") or "").lower().split()
            text = a.text_content().strip().lower()
            is_pagination = "next" in rel or bool(re.search(r"[?&]page=\d+", href))
            is_projects_nav = (
                "/project" in href.lower()
                and urlparse(urljoin(base_url, href)).path.rstrip("/")
                != urlparse(base_url).path.rstrip("/")
            ) or text in {"projects", "all projects", "view projects", "explore projects"}
            if is_pagination or is_projects_nav:
                full = urljoin(base_url, href)
                parsed = urlparse(full)
                if parsed.scheme in ("http", "https") and parsed.netloc.lower() == base_host:
                    urls.append(full)
        return urls[:15]


def get_connector_for_program(
    program_slug: str, website_url: str | None = None
) -> NSOCConnector | WOCSConnector | GenericWebsiteConnector:
    slug = program_slug.strip().lower()
    if slug == "nsoc":
        return NSOCConnector(source_url=website_url)
    if slug == "wocs":
        return WOCSConnector(source_url=website_url)
    if not website_url:
        raise ValueError(
            f"Program '{program_slug}' must have a website_url to sync projects automatically."
        )
    return GenericWebsiteConnector(program_slug=slug, source_url=website_url)
