"""Pydantic schemas for validating structured Google Gemini responses."""
import re
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator


def _clean_str_list(value: object, *, limit: int = 20) -> list[str]:
    if not isinstance(value, list):
        return []
    cleaned: list[str] = []
    for item in value:
        text = str(item).strip()
        if text:
            cleaned.append(text)
        if len(cleaned) >= limit:
            break
    return cleaned


def _normalize_difficulty_value(value: object) -> Literal["Level 1", "Level 2", "Level 3"]:
    raw = str(value or "").strip()
    match = re.match(r"^level[\s:_-]*([123])$", raw, re.IGNORECASE)
    if match:
        level = f"Level {match.group(1)}"
        return level  # type: ignore[return-value]
    raise ValueError(f"Invalid difficulty estimate: {value!r}; expected Level 1, Level 2, or Level 3")


class GeminiIssueAnalysisResponse(BaseModel):
    """Strict structured response expected from Gemini issue analysis."""

    issue_summary: str = Field(min_length=1, max_length=4000)
    problem: str = Field(min_length=1, max_length=4000)
    expected_outcome: str = Field(min_length=1, max_length=4000)
    difficulty: Literal["Level 1", "Level 2", "Level 3"]
    difficulty_reason: str = Field(min_length=1, max_length=2000)
    confidence: float = Field(ge=0.0, le=1.0)
    required_skills: list[str] = Field(default_factory=list)
    implementation_plan: list[str] = Field(default_factory=list)
    relevant_files: list[str] = Field(default_factory=list)
    possible_blockers: list[str] = Field(default_factory=list)
    test_suggestions: list[str] = Field(default_factory=list)
    assignment_comment: str = Field(min_length=10, max_length=4000)

    @field_validator("difficulty", mode="before")
    @classmethod
    def validate_difficulty(cls, v: object) -> Literal["Level 1", "Level 2", "Level 3"]:
        return _normalize_difficulty_value(v)

    @field_validator(
        "required_skills",
        "implementation_plan",
        "relevant_files",
        "possible_blockers",
        "test_suggestions",
        mode="before",
    )
    @classmethod
    def validate_lists(cls, v: object) -> list[str]:
        return _clean_str_list(v)


class GeminiDifficultyEstimateResponse(BaseModel):
    """Advisory difficulty assessment schema."""

    difficulty: Literal["Level 1", "Level 2", "Level 3"]
    difficulty_reason: str = Field(min_length=1, max_length=2000)
    confidence: float = Field(ge=0.0, le=1.0)
    required_skills: list[str] = Field(default_factory=list)

    @field_validator("difficulty", mode="before")
    @classmethod
    def validate_difficulty(cls, v: object) -> Literal["Level 1", "Level 2", "Level 3"]:
        return _normalize_difficulty_value(v)

    @field_validator("required_skills", mode="before")
    @classmethod
    def validate_skills(cls, v: object) -> list[str]:
        return _clean_str_list(v)


class GeminiImplementationSuggestionResponse(BaseModel):
    """Technical implementation guidance schema."""

    implementation_plan: list[str] = Field(default_factory=list)
    relevant_files: list[str] = Field(default_factory=list)
    possible_blockers: list[str] = Field(default_factory=list)
    test_suggestions: list[str] = Field(default_factory=list)

    @field_validator(
        "implementation_plan",
        "relevant_files",
        "possible_blockers",
        "test_suggestions",
        mode="before",
    )
    @classmethod
    def validate_lists(cls, v: object) -> list[str]:
        return _clean_str_list(v)


class GeminiCommentGenerationResponse(BaseModel):
    """Structured output schema for personalized GitHub comment drafts."""

    comment_type: Literal["assignment_request", "clarification_request"] = "assignment_request"
    comment: str = Field(min_length=10, max_length=4000)
    problem_understood: str = Field(default="", max_length=2000)
    acceptance_criteria_summary: str = Field(default="", max_length=2000)
    proposed_approach_summary: str = Field(default="", max_length=2000)
    referenced_files: list[str] = Field(default_factory=list)
    referenced_technologies: list[str] = Field(default_factory=list)
    maintainer_instructions_detected: list[str] = Field(default_factory=list)
    existing_proposals_summary: str = Field(default="", max_length=2000)
    insufficient_info_reason: Optional[str] = Field(default=None, max_length=1000)

    @field_validator("comment_type", mode="before")
    @classmethod
    def normalize_comment_type(
        cls, v: object
    ) -> Literal["assignment_request", "clarification_request"]:
        cleaned = str(v or "assignment_request").strip().lower()
        if cleaned in ("assignment_request", "clarification_request"):
            return cleaned  # type: ignore[return-value]
        return "assignment_request"

    @field_validator(
        "referenced_files",
        "referenced_technologies",
        "maintainer_instructions_detected",
        mode="before",
    )
    @classmethod
    def validate_lists(cls, v: object) -> list[str]:
        return _clean_str_list(v)


class GeminiPRAssistanceResponse(BaseModel):
    """Structured output schema for optional pull request review assistance."""

    pr_summary: str = Field(min_length=1, max_length=4000)
    issue_alignment: str = Field(min_length=1, max_length=4000)
    missing_acceptance_criteria: list[str] = Field(default_factory=list)
    suggested_tests: list[str] = Field(default_factory=list)
    potential_improvements: list[str] = Field(default_factory=list)

    @field_validator(
        "missing_acceptance_criteria",
        "suggested_tests",
        "potential_improvements",
        mode="before",
    )
    @classmethod
    def validate_lists(cls, v: object) -> list[str]:
        return _clean_str_list(v)
