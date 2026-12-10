"""Google Gemini AI service for issue analysis, difficulty estimation, implementation help, and comments.

Uses the official Google Gen AI Python SDK (`google-genai`) exclusively.
All analysis and difficulty estimates are ADVISORY ONLY and never affect point scoring.
Generated GitHub comments require explicit user approval before posting.
"""
import json
import re
from datetime import datetime, timezone
from difflib import SequenceMatcher
from typing import Any, Optional, Type, TypeVar

import httpx
from google import genai
from google.genai import types
from pydantic import BaseModel, ValidationError
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.core.config import settings
from app.core.logging import get_logger
from app.prompts.comment_generation import (
    COMMENT_GENERATION_SYSTEM_INSTRUCTION,
    build_comment_generation_prompt,
)
from app.prompts.issue_analysis import (
    DIFFICULTY_ESTIMATION_SYSTEM_INSTRUCTION,
    IMPLEMENTATION_SUGGESTION_SYSTEM_INSTRUCTION,
    ISSUE_ANALYSIS_SYSTEM_INSTRUCTION,
    PR_ASSISTANCE_SYSTEM_INSTRUCTION,
    _format_comments,
    build_issue_analysis_prompt,
    build_pr_assistance_prompt,
)
from app.schemas.gemini_response import (
    GeminiCommentGenerationResponse,
    GeminiDifficultyEstimateResponse,
    GeminiImplementationSuggestionResponse,
    GeminiIssueAnalysisResponse,
    GeminiPRAssistanceResponse,
)

logger = get_logger(__name__)

T = TypeVar("T", bound=BaseModel)

_client: Optional[genai.Client] = None
_client_api_key: str = ""


class GeminiConfigurationError(RuntimeError):
    """Raised when Gemini features are requested without a valid GEMINI_API_KEY."""


class GeminiResponseError(RuntimeError):
    """Raised when Gemini returns malformed or unvalidatable output."""


class GeminiQuotaExceededError(RuntimeError):
    """Raised when all configured Gemini models hit API quota limits."""


AIConfigurationError = GeminiConfigurationError


def _is_quota_error(exc: Exception) -> bool:
    code = getattr(exc, "code", None)
    if code == 429:
        return True
    msg = str(exc)
    return "429" in msg or "RESOURCE_EXHAUSTED" in msg


def is_gemini_configured() -> bool:
    return settings.ai_configured


def get_gemini_client() -> genai.Client:
    """Return a configured official Google Gen AI SDK client (backend-only)."""
    global _client, _client_api_key
    key = (settings.GEMINI_API_KEY or "").strip()
    if not key or key == "your_gemini_api_key":
        raise GeminiConfigurationError(
            "GEMINI_API_KEY is not configured. Add a valid key to backend .env."
        )
    if _client is None or _client_api_key != key:
        _client = genai.Client(api_key=key)
        _client_api_key = key
    return _client


def _strip_json_fences(raw_text: str) -> str:
    cleaned = (raw_text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        return cleaned[start : end + 1].strip()
    return cleaned.strip()


def _extract_token_usage(response: Any) -> dict[str, int]:
    usage = getattr(response, "usage_metadata", None)
    if usage is None:
        return {}
    out: dict[str, int] = {}
    for src_attr, dest_key in (
        ("prompt_token_count", "prompt_tokens"),
        ("candidates_token_count", "output_tokens"),
        ("total_token_count", "total_tokens"),
    ):
        val = getattr(usage, src_attr, None)
        if isinstance(val, int):
            out[dest_key] = val
    return out


def _validate_sdk_response(response: Any, schema_cls: Type[T]) -> T:
    parsed = getattr(response, "parsed", None)
    if parsed is not None:
        try:
            if isinstance(parsed, schema_cls):
                return parsed
            return schema_cls.model_validate(parsed)
        except ValidationError as exc:
            raise GeminiResponseError(f"Gemini structured response failed validation: {exc}") from exc

    raw_text = _strip_json_fences(getattr(response, "text", None) or "")
    if not raw_text:
        raise GeminiResponseError("Gemini returned an empty response")
    try:
        return schema_cls.model_validate_json(raw_text)
    except ValidationError as exc:
        raise GeminiResponseError(f"Gemini JSON failed Pydantic validation: {exc}") from exc


async def _call_nvidia_fallback_structured(
    schema_cls: Type[T],
    *,
    operation: str,
    system_instruction: str,
    user_prompt: str,
    temperature: float,
    max_output_tokens: int,
) -> tuple[T, str, dict[str, int]]:
    """Fallback structured generation using the configured NVIDIA NIM API key."""
    api_key = (settings.NVIDIA_API_KEY or "").strip()
    if not api_key:
        raise GeminiQuotaExceededError("NVIDIA fallback API key is not configured.")

    model_name = settings.NVIDIA_MODEL
    url = f"{settings.NVIDIA_BASE_URL.rstrip('/')}/chat/completions"

    @retry(
        stop=stop_after_attempt(2),
        wait=wait_exponential(multiplier=1, min=1, max=4),
        retry=retry_if_exception_type((GeminiResponseError, httpx.HTTPError)),
        reraise=True,
    )
    async def _invoke_nvidia() -> tuple[T, str, dict[str, int]]:
        logger.info("nvidia_fallback_request_start", operation=operation, model=model_name)
        async with httpx.AsyncClient(timeout=settings.GEMINI_TIMEOUT_SECONDS) as http:
            resp = await http.post(
                url,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model_name,
                    "messages": [
                        {"role": "system", "content": system_instruction},
                        {"role": "user", "content": user_prompt},
                    ],
                    "temperature": temperature,
                    "max_tokens": max(max_output_tokens, 2048),
                },
            )
            resp.raise_for_status()
            payload = resp.json()

        choices = payload.get("choices") or []
        msg = (choices[0].get("message") or {}) if choices else {}
        raw_content = msg.get("content") or msg.get("reasoning_content") or ""
        raw_json = _strip_json_fences(raw_content)
        if not raw_json:
            raise GeminiResponseError("NVIDIA fallback returned empty content")
        try:
            validated = schema_cls.model_validate_json(raw_json)
        except ValidationError as exc:
            raise GeminiResponseError(f"NVIDIA JSON failed Pydantic validation: {exc}") from exc

        usage_raw = payload.get("usage") or {}
        usage: dict[str, int] = {}
        for src_key, dest_key in (
            ("prompt_tokens", "prompt_tokens"),
            ("completion_tokens", "output_tokens"),
            ("total_tokens", "total_tokens"),
        ):
            val = usage_raw.get(src_key)
            if isinstance(val, int):
                usage[dest_key] = val

        used_model = payload.get("model") or model_name
        logger.info(
            "nvidia_fallback_request_complete",
            operation=operation,
            model=used_model,
            token_usage=usage,
        )
        return validated, used_model, usage

    return await _invoke_nvidia()


async def _call_gemini_structured(
    schema_cls: Type[T],
    *,
    operation: str,
    system_instruction: str,
    user_prompt: str,
    temperature: float,
    max_output_tokens: int,
) -> tuple[T, str, dict[str, int]]:
    last_error: Exception | None = None
    has_nvidia = bool((settings.NVIDIA_API_KEY or "").strip())

    try:
        client = get_gemini_client()
    except GeminiConfigurationError:
        if has_nvidia:
            return await _call_nvidia_fallback_structured(
                schema_cls,
                operation=operation,
                system_instruction=system_instruction,
                user_prompt=user_prompt,
                temperature=temperature,
                max_output_tokens=max_output_tokens,
            )
        raise

    candidates: list[str] = []
    for candidate in [settings.GEMINI_MODEL, *settings.gemini_fallback_models]:
        if candidate and candidate not in candidates:
            candidates.append(candidate)

    for model_name in candidates:
        @retry(
            stop=stop_after_attempt(2),
            wait=wait_exponential(multiplier=1, min=1, max=4),
            retry=retry_if_exception_type((GeminiResponseError, ConnectionError, TimeoutError, OSError)),
            reraise=True,
        )
        async def _invoke(target_model: str = model_name) -> tuple[T, str, dict[str, int]]:
            logger.info("gemini_request_start", operation=operation, model=target_model)
            response = await client.aio.models.generate_content(
                model=target_model,
                contents=user_prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    temperature=temperature,
                    max_output_tokens=max_output_tokens,
                    response_mime_type="application/json",
                    response_schema=schema_cls,
                ),
            )
            validated = _validate_sdk_response(response, schema_cls)
            usage = _extract_token_usage(response)
            used_model = getattr(response, "model_version", None) or target_model
            logger.info(
                "gemini_request_complete",
                operation=operation,
                model=used_model,
                token_usage=usage,
            )
            return validated, used_model, usage

        try:
            return await _invoke()
        except Exception as exc:
            last_error = exc
            if _is_quota_error(exc):
                logger.warning(
                    "gemini_model_quota_exhausted",
                    operation=operation,
                    model=model_name,
                )
                continue
            if isinstance(exc, GeminiResponseError):
                logger.warning(
                    "gemini_model_invalid_response_fallback",
                    operation=operation,
                    model=model_name,
                    error=str(exc),
                )
                continue
            raise

    if has_nvidia:
        logger.warning("gemini_exhausted_switching_to_nvidia", operation=operation)
        return await _call_nvidia_fallback_structured(
            schema_cls,
            operation=operation,
            system_instruction=system_instruction,
            user_prompt=user_prompt,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
        )

    if last_error is not None and _is_quota_error(last_error):
        raise GeminiQuotaExceededError(
            "Gemini API free-tier daily quota was exceeded across all configured Gemini models. "
            "Please wait for the quota reset or update GEMINI_API_KEY / billing in Google AI Studio."
        ) from last_error
    if last_error is not None:
        raise last_error
    raise GeminiQuotaExceededError("No Gemini models configured.")


def _safe_string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()][:20]


async def analyze_issue(
    title: str,
    body: str,
    labels: list[str],
    comments: list[Any],
    readme_excerpt: str = "",
    contributing_excerpt: str = "",
    code_context: str = "",
    program_name: str = "",
    project_name: str = "",
    repository_full_name: str = "",
    repository_description: str = "",
    previous_attempts: list[str] | None = None,
) -> dict[str, Any]:
    """Analyze a GitHub issue with Gemini and return validated analysis + advisory fields."""
    prompt = build_issue_analysis_prompt(
        title=title,
        body=body,
        labels=labels,
        comments=comments,
        readme_excerpt=readme_excerpt,
        contributing_excerpt=contributing_excerpt,
        code_context=code_context,
        program_name=program_name,
        project_name=project_name,
        repository_full_name=repository_full_name,
        repository_description=repository_description,
        previous_attempts=previous_attempts,
    )

    validated, model_used, token_usage = await _call_gemini_structured(
        GeminiIssueAnalysisResponse,
        operation="issue_analysis",
        system_instruction=ISSUE_ANALYSIS_SYSTEM_INSTRUCTION,
        user_prompt=prompt,
        temperature=0.3,
        max_output_tokens=8192,
    )

    approach_parts = [f"{i + 1}. {step}" for i, step in enumerate(validated.implementation_plan)]
    if validated.test_suggestions:
        approach_parts.append(
            "Suggested tests: " + "; ".join(validated.test_suggestions)
        )
    implementation_approach = "\n".join(approach_parts) if approach_parts else validated.problem

    complexity_parts = [validated.difficulty_reason]
    if validated.possible_blockers:
        complexity_parts.append("Possible blockers: " + "; ".join(validated.possible_blockers))
    complexity_assessment = " | ".join(part for part in complexity_parts if part)

    raw_payload = validated.model_dump(mode="json")

    return {
        "plain_explanation": validated.issue_summary,
        "expected_outcome": validated.expected_outcome,
        "skills_required": validated.required_skills,
        "difficulty_estimate": validated.difficulty,
        "implementation_approach": implementation_approach,
        "files_to_investigate": validated.relevant_files,
        "complexity_assessment": complexity_assessment,
        "confidence_score": validated.confidence,
        "model_used": model_used,
        "token_usage": token_usage,
        "raw_response": raw_payload,
    }


async def estimate_difficulty(
    *,
    title: str,
    body: str,
    labels: list[str],
    comments: list[Any] | None = None,
    program_name: str = "",
    repository_full_name: str = "",
) -> dict[str, Any]:
    """Advisory difficulty estimation service using Gemini."""
    prompt = build_issue_analysis_prompt(
        title=title,
        body=body,
        labels=labels,
        comments=comments or [],
        program_name=program_name,
        repository_full_name=repository_full_name,
    )
    validated, model_used, token_usage = await _call_gemini_structured(
        GeminiDifficultyEstimateResponse,
        operation="difficulty_estimation",
        system_instruction=DIFFICULTY_ESTIMATION_SYSTEM_INSTRUCTION,
        user_prompt=prompt,
        temperature=0.2,
        max_output_tokens=2048,
    )
    return {
        **validated.model_dump(mode="json"),
        "model_used": model_used,
        "token_usage": token_usage,
    }


async def suggest_implementation(
    *,
    title: str,
    body: str,
    labels: list[str],
    comments: list[Any] | None = None,
    readme_excerpt: str = "",
    contributing_excerpt: str = "",
    code_context: str = "",
    program_name: str = "",
    repository_full_name: str = "",
) -> dict[str, Any]:
    """Technical implementation suggestion service using Gemini."""
    prompt = build_issue_analysis_prompt(
        title=title,
        body=body,
        labels=labels,
        comments=comments or [],
        readme_excerpt=readme_excerpt,
        contributing_excerpt=contributing_excerpt,
        code_context=code_context,
        program_name=program_name,
        repository_full_name=repository_full_name,
    )
    validated, model_used, token_usage = await _call_gemini_structured(
        GeminiImplementationSuggestionResponse,
        operation="implementation_suggestion",
        system_instruction=IMPLEMENTATION_SUGGESTION_SYSTEM_INSTRUCTION,
        user_prompt=prompt,
        temperature=0.3,
        max_output_tokens=4096,
    )
    return {
        **validated.model_dump(mode="json"),
        "model_used": model_used,
        "token_usage": token_usage,
    }


async def analyze_pull_request(
    *,
    pr_number: int,
    pr_title: str,
    pr_body: str,
    issue_number: int | None = None,
    issue_title: str = "",
    issue_body: str = "",
    code_context: str = "",
    program_name: str = "",
    repository_full_name: str = "",
) -> dict[str, Any]:
    """Optional PR assistance: summarize PR changes and compare against linked issue."""
    prompt = build_pr_assistance_prompt(
        program_name=program_name,
        repository_full_name=repository_full_name,
        pr_number=pr_number,
        pr_title=pr_title,
        pr_body=pr_body,
        issue_number=issue_number,
        issue_title=issue_title,
        issue_body=issue_body,
        code_context=code_context,
    )
    validated, model_used, token_usage = await _call_gemini_structured(
        GeminiPRAssistanceResponse,
        operation="pr_assistance",
        system_instruction=PR_ASSISTANCE_SYSTEM_INSTRUCTION,
        user_prompt=prompt,
        temperature=0.3,
        max_output_tokens=4096,
    )
    return {
        **validated.model_dump(mode="json"),
        "model_used": model_used,
        "token_usage": token_usage,
    }


# ------ Deterministic comment quality verification ------

_UNREALISTIC_TIMELINE_PATTERNS = (
    r"\bwithin\s+(?:an?|the|\d+)\s+(?:minute|min|hour|hr)s?\b",
    r"\bin\s+(?:an?|a\s+few|a\s+couple(?:\s+of)?|\d+)\s+(?:minute|min|hour|hr)s?\b",
    r"\bby\s+(?:tonight|tomorrow|this\s+evening|end\s+of\s+day|eod)\b",
    r"\b(?:tonight|asap|immediately|right\s+away)\b",
    r"\bguarantee\s+(?:completion|delivery|to\s+finish)\b",
)

_UNVERIFIED_CLAIM_PATTERNS = (
    r"\bi\s+(?:already|have\s+already)\s+(?:fixed|implemented|solved|completed|finished|built)\b",
    r"\bi\s+have\s+\d+\+?\s+years?\s+(?:of\s+)?experience\b",
    r"\bi\s+am\s+an?\s+expert\s+in\b",
    r"\bi\s+have\s+extensive\s+experience\b",
)

_GENERIC_BOILERPLATE_PHRASES = {
    "hi, please assign this issue to me.",
    "please assign this issue to me.",
    "i want to work on this issue.",
    "can i work on this?",
    "assign me",
    "assign this to me",
}

_STOPWORDS = {
    "about", "after", "again", "already", "also", "another", "approach", "assign",
    "assigned", "assignment", "based", "because", "before", "being", "below",
    "between", "could", "current", "currently", "description", "details", "ensure",
    "existing", "expected", "first", "following", "hello", "interested", "investigate",
    "issue", "issues", "like", "looking", "maintainer", "maintainers", "make",
    "maybe", "need", "needs", "please", "polite", "prevent", "problem", "project",
    "proposed", "related", "relevant", "repository", "request", "review", "should",
    "since", "some", "something", "specific", "support", "thanks", "thank", "their",
    "there", "these", "thing", "think", "this", "those", "through", "today", "understand",
    "update", "using", "where", "which", "while", "with", "work", "working", "would",
}


def _extract_keywords(text: str) -> set[str]:
    tokens = re.findall(r"[A-Za-z][A-Za-z0-9_\-]{2,}", (text or "").lower())
    return {t for t in tokens if len(t) >= 4 and t not in _STOPWORDS}


def _extract_backticked_paths(text: str) -> list[str]:
    candidates = re.findall(r"`([^`\n]{2,120})`", text or "")
    paths: list[str] = []
    for item in candidates:
        cleaned = item.strip()
        if "/" in cleaned or re.search(r"\.[A-Za-z0-9]{1,6}$", cleaned):
            if " " not in cleaned and not cleaned.startswith(("http://", "https://")):
                paths.append(cleaned)
    return paths


def validate_generated_comment(
    *,
    comment_text: str,
    comment_type: str,
    issue_title: str,
    issue_body: str,
    existing_comments: list[Any] | None = None,
    readme_excerpt: str = "",
    contributing_excerpt: str = "",
    code_context: str = "",
    analysis_summary: dict[str, Any] | None = None,
    referenced_files: list[str] | None = None,
) -> dict[str, Any]:
    """Run deterministic quality checks before showing a Gemini draft to the user."""
    normalized = re.sub(r"\s+", " ", (comment_text or "").strip())
    lowered = normalized.lower()
    warnings: list[str] = []
    hard_failures: list[str] = []

    is_non_generic = (
        len(normalized) >= 35
        and lowered not in _GENERIC_BOILERPLATE_PHRASES
    )
    if not is_non_generic:
        hard_failures.append("Comment is too short or generic.")

    issue_context_text = " ".join(
        filter(
            None,
            [
                issue_title,
                issue_body,
                (analysis_summary or {}).get("plain_explanation") or "",
                (analysis_summary or {}).get("expected_outcome") or "",
            ],
        )
    )
    issue_keywords = _extract_keywords(issue_context_text)
    comment_keywords = _extract_keywords(normalized)
    overlap = issue_keywords.intersection(comment_keywords)
    if comment_type == "clarification_request":
        is_relevant = "?" in normalized or any(
            word in lowered for word in ("clarify", "clarification", "details", "reproduce", "expected")
        )
    else:
        is_relevant = len(overlap) >= 1 or not issue_keywords
    if not is_relevant:
        hard_failures.append("Comment does not clearly reference the specific issue.")

    timeline_hits = [
        pattern
        for pattern in _UNREALISTIC_TIMELINE_PATTERNS
        if re.search(pattern, lowered)
    ]
    no_unrealistic_timeline = len(timeline_hits) == 0
    if not no_unrealistic_timeline:
        hard_failures.append("Comment promises an unrealistic completion timeline.")

    claim_hits = [
        pattern
        for pattern in _UNVERIFIED_CLAIM_PATTERNS
        if re.search(pattern, lowered)
    ]
    no_unverified_claims = len(claim_hits) == 0
    if not no_unverified_claims:
        hard_failures.append("Comment claims unverified experience or already-completed work.")

    known_corpus = "\n".join(
        [
            issue_title or "",
            issue_body or "",
            readme_excerpt or "",
            contributing_excerpt or "",
            code_context or "",
            json.dumps(analysis_summary or {}),
            "\n".join(_format_comments(existing_comments)),
        ]
    ).lower()
    mentioned_paths = set(_extract_backticked_paths(comment_text))
    for item in referenced_files or []:
        if item and ("/" in item or "." in item):
            mentioned_paths.add(item.strip())
    ungrounded_files = [
        path
        for path in sorted(mentioned_paths)
        if path.lower().lstrip("./") not in known_corpus
        and path.rsplit("/", 1)[-1].lower() not in known_corpus
    ]
    no_invented_files = len(ungrounded_files) == 0
    if not no_invented_files:
        hard_failures.append(
            f"Comment references unverified file paths: {', '.join(ungrounded_files)}"
        )

    raw_existing_bodies = _format_comments(existing_comments)
    max_similarity = 0.0
    for existing in raw_existing_bodies:
        body_part = existing.split(": ", 1)[-1]
        ratio = SequenceMatcher(None, lowered, body_part.lower()).ratio()
        if ratio > max_similarity:
            max_similarity = ratio
    avoids_duplicate_proposal = max_similarity < 0.78
    if not avoids_duplicate_proposal:
        warnings.append("Comment closely resembles an existing comment on the issue.")

    other_assignment_requests = sum(
        1
        for text in raw_existing_bodies
        if any(kw in text.lower() for kw in ("assign", "work on this", "take this", "can i take"))
    )
    if other_assignment_requests > 0:
        warnings.append(
            f"{other_assignment_requests} existing comment(s) already mention working on or requesting this issue."
        )

    return {
        "passed": len(hard_failures) == 0,
        "hard_failures": hard_failures,
        "warnings": warnings,
        "checks": {
            "relevant_to_issue": is_relevant,
            "non_generic": is_non_generic,
            "no_unrealistic_timeline": no_unrealistic_timeline,
            "no_unverified_claims": no_unverified_claims,
            "no_invented_files": no_invented_files,
            "avoids_duplicate_proposal": avoids_duplicate_proposal,
            "open_and_unassigned_verified": True,
        },
        "matched_issue_keywords": sorted(overlap)[:10],
        "ungrounded_files": ungrounded_files,
        "existing_comments_reviewed": len(raw_existing_bodies),
        "other_assignment_requests_count": other_assignment_requests,
    }


def _has_insufficient_issue_context(
    issue_title: str,
    issue_body: str,
    existing_comments: list[Any] | None,
    code_context: str,
) -> bool:
    clean_body = (issue_body or "").strip()
    clean_title = (issue_title or "").strip()
    has_comments = bool(_format_comments(existing_comments))
    if not clean_body and len(clean_title.split()) < 6 and not has_comments and not code_context:
        return True
    if len(clean_body) < 15 and len(clean_title.split()) < 5 and not has_comments and not code_context:
        return True
    return False


async def generate_assignment_comment(
    issue_title: str,
    issue_body: str,
    skills_required: list[str] | None = None,
    contributing_excerpt: str = "",
    readme_excerpt: str = "",
    existing_comments: list[Any] | None = None,
    labels: list[str] | None = None,
    analysis_summary: dict[str, Any] | None = None,
    previous_attempts: list[str] | None = None,
    code_context: str = "",
    regenerate_feedback: str | None = None,
    program_name: str = "",
    project_name: str = "",
    repository_full_name: str = "",
    repository_description: str = "",
) -> dict[str, Any]:
    """Generate a personalized, quality-checked assignment or clarification comment with Gemini."""
    insufficient_hint = _has_insufficient_issue_context(
        issue_title, issue_body, existing_comments, code_context
    )

    feedback_note = regenerate_feedback or ""
    if insufficient_hint:
        extra = (
            "Note: The issue description appears very sparse. If there is not enough "
            "information to propose a concrete approach without guessing, return "
            "comment_type='clarification_request' with a short clarification request."
        )
        feedback_note = f"{feedback_note}\n{extra}".strip()

    async def _call_gemini(revision_note: str | None) -> tuple[GeminiCommentGenerationResponse, str, dict[str, int]]:
        prompt = build_comment_generation_prompt(
            issue_title=issue_title,
            issue_body=issue_body,
            program_name=program_name,
            project_name=project_name,
            repository_full_name=repository_full_name,
            repository_description=repository_description,
            labels=labels,
            skills_required=skills_required,
            analysis_summary=analysis_summary,
            contributing_excerpt=contributing_excerpt,
            readme_excerpt=readme_excerpt,
            existing_comments=existing_comments,
            previous_attempts=previous_attempts,
            code_context=code_context,
            regenerate_feedback=revision_note,
        )
        return await _call_gemini_structured(
            GeminiCommentGenerationResponse,
            operation="comment_generation",
            system_instruction=COMMENT_GENERATION_SYSTEM_INSTRUCTION,
            user_prompt=prompt,
            temperature=0.4,
            max_output_tokens=4096,
        )

    parsed, model_used, token_usage = await _call_gemini(feedback_note or None)

    checks = validate_generated_comment(
        comment_text=parsed.comment,
        comment_type=parsed.comment_type,
        issue_title=issue_title,
        issue_body=issue_body,
        existing_comments=existing_comments,
        readme_excerpt=readme_excerpt,
        contributing_excerpt=contributing_excerpt,
        code_context=code_context,
        analysis_summary=analysis_summary,
        referenced_files=parsed.referenced_files,
    )

    if not checks["passed"]:
        correction_instruction = (
            "Your previous draft failed quality checks: "
            + "; ".join(checks["hard_failures"])
            + ". Rewrite the comment fixing all issues strictly using only facts from the provided context."
        )
        if feedback_note:
            correction_instruction = f"{feedback_note}\n{correction_instruction}"
        parsed_retry, model_used_retry, retry_usage = await _call_gemini(correction_instruction)
        retry_checks = validate_generated_comment(
            comment_text=parsed_retry.comment,
            comment_type=parsed_retry.comment_type,
            issue_title=issue_title,
            issue_body=issue_body,
            existing_comments=existing_comments,
            readme_excerpt=readme_excerpt,
            contributing_excerpt=contributing_excerpt,
            code_context=code_context,
            analysis_summary=analysis_summary,
            referenced_files=parsed_retry.referenced_files,
        )
        if retry_checks["passed"] or len(retry_checks["hard_failures"]) < len(checks["hard_failures"]):
            parsed = parsed_retry
            model_used = model_used_retry
            checks = retry_checks
            token_usage = retry_usage

    context_sources_used = ["issue_title", "issue_description"]
    if program_name:
        context_sources_used.append("program")
    if repository_full_name:
        context_sources_used.append("repository")
    if labels:
        context_sources_used.append("labels")
    if existing_comments:
        context_sources_used.append("issue_comments")
    if previous_attempts:
        context_sources_used.append("linked_pull_requests")
    if readme_excerpt:
        context_sources_used.append("readme")
    if contributing_excerpt:
        context_sources_used.append("contributing")
    if code_context:
        context_sources_used.append("source_code")
    if analysis_summary:
        context_sources_used.append("ai_issue_analysis")

    checks["context_sources_used"] = context_sources_used
    checks["problem_understood"] = parsed.problem_understood
    checks["acceptance_criteria_summary"] = parsed.acceptance_criteria_summary
    checks["proposed_approach_summary"] = parsed.proposed_approach_summary
    checks["referenced_files"] = parsed.referenced_files
    checks["referenced_technologies"] = parsed.referenced_technologies
    checks["maintainer_instructions_detected"] = parsed.maintainer_instructions_detected
    checks["existing_proposals_summary"] = parsed.existing_proposals_summary
    checks["insufficient_info_reason"] = parsed.insufficient_info_reason
    if token_usage:
        checks["token_usage"] = token_usage

    return {
        "comment": parsed.comment.strip(),
        "comment_type": parsed.comment_type,
        "model_used": model_used,
        "generated_at": datetime.now(timezone.utc),
        "quality_checks": checks,
        "token_usage": token_usage,
    }


generate_assignment_draft = generate_assignment_comment
