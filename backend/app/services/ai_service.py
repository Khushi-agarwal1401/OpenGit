"""AI service facade backed exclusively by Google Gemini (`gemini_service`)."""
from app.services.gemini_service import (
    AIConfigurationError,
    GeminiConfigurationError,
    GeminiQuotaExceededError,
    GeminiResponseError,
    analyze_issue,
    analyze_pull_request,
    estimate_difficulty,
    generate_assignment_comment,
    generate_assignment_draft,
    is_gemini_configured,
    suggest_implementation,
    validate_generated_comment,
)

is_ai_configured = is_gemini_configured

__all__ = [
    "AIConfigurationError",
    "GeminiConfigurationError",
    "GeminiQuotaExceededError",
    "GeminiResponseError",
    "analyze_issue",
    "analyze_pull_request",
    "estimate_difficulty",
    "generate_assignment_comment",
    "generate_assignment_draft",
    "is_ai_configured",
    "is_gemini_configured",
    "suggest_implementation",
    "validate_generated_comment",
]
