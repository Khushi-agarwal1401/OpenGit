"""Common Pydantic schemas."""
import uuid
from datetime import datetime
from typing import Any, Generic, List, Optional, TypeVar

from pydantic import BaseModel, Field, field_validator

T = TypeVar("T")


class PaginatedResponse(BaseModel, Generic[T]):
    items: List[T]
    total: int
    page: int
    per_page: int
    has_next: bool


class MessageResponse(BaseModel):
    message: str


class ProgramSchema(BaseModel):
    id: uuid.UUID
    slug: str
    name: str
    description: Optional[str]
    website_url: Optional[str]
    rules_url: Optional[str] = None
    official_leaderboard_url: Optional[str] = None
    rules_metadata: Optional[dict[str, Any]] = None
    verification_status: str = "verified"
    created_by_id: Optional[uuid.UUID] = None
    verified_at: Optional[datetime] = None
    confirmations_count: int = 0
    is_enrolled: bool = False
    is_active: bool

    model_config = {"from_attributes": True}


class ProgramYearSchema(BaseModel):
    id: uuid.UUID
    program_id: uuid.UUID
    year: int
    label: Optional[str]
    is_active: bool

    model_config = {"from_attributes": True}


class ScoringRuleSchema(BaseModel):
    id: uuid.UUID
    program_year_id: uuid.UUID
    difficulty_level: str
    points: int

    model_config = {"from_attributes": True}


class RepositorySchema(BaseModel):
    id: uuid.UUID
    program_year_id: uuid.UUID
    owner: str
    name: str
    full_name: str
    github_url: str
    description: Optional[str]
    default_branch: Optional[str] = None
    language: Optional[str] = None
    visibility: Optional[str] = None
    is_private: bool = False
    has_issues: bool = True
    verification_status: str = "verified"
    verification_error: Optional[str] = None
    verified_at: Optional[datetime] = None
    last_synced_at: Optional[datetime] = None
    is_monitored: bool
    webhook_configured: bool = False
    program_slug: Optional[str] = None
    program_year: Optional[int] = None

    model_config = {"from_attributes": True}

    @field_validator("program_year", mode="before")
    @classmethod
    def _coerce_program_year(cls, value: Any) -> Any:
        if hasattr(value, "year"):
            return value.year
        return value


class ProjectMentorSchema(BaseModel):
    name: str
    github: Optional[str] = None
    role: Optional[str] = None


class ProjectVerifiedRepositorySchema(BaseModel):
    id: uuid.UUID
    full_name: str
    github_url: str
    default_branch: Optional[str] = None
    language: Optional[str] = None
    visibility: Optional[str] = None
    is_private: bool = False
    has_issues: bool = True
    verification_status: str
    is_monitored: bool
    verified_at: Optional[datetime] = None
    mapping_status: str = "active"


class ProjectSchema(BaseModel):
    id: uuid.UUID
    program_id: uuid.UUID
    program_year_id: uuid.UUID
    program_slug: Optional[str] = None
    program_year: Optional[int] = None
    external_id: Optional[str] = None
    normalized_project_url: Optional[str] = None
    name: str
    description: Optional[str] = None
    technologies: List[str] = []
    admin_name: Optional[str] = None
    admin_github: Optional[str] = None
    mentors: List[ProjectMentorSchema] = []
    difficulty: Optional[str] = None
    project_page_url: Optional[str] = None
    source_url: str
    discovered_github_url: Optional[str] = None
    verification_status: str
    verification_error: Optional[str] = None
    is_active: bool
    first_seen_at: datetime
    last_seen_at: Optional[datetime] = None
    last_synced_at: Optional[datetime] = None
    collected_at: Optional[datetime] = None
    inactive_at: Optional[datetime] = None
    verified_repository: Optional[ProjectVerifiedRepositorySchema] = None


class ProjectSourceRecordSchema(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    sync_run_id: Optional[uuid.UUID] = None
    source_url: str
    project_page_url: Optional[str] = None
    external_id: Optional[str] = None
    collected_at: datetime
    content_hash: str
    change_type: str

    model_config = {"from_attributes": True}


class SyncRunSchema(BaseModel):
    id: uuid.UUID
    program_id: Optional[uuid.UUID] = None
    program_year_id: Optional[uuid.UUID] = None
    program_slug: str
    trigger_type: str
    status: str
    source_url: Optional[str] = None
    projects_discovered: int
    projects_added: int
    projects_updated: int
    projects_deactivated: int
    repos_verified: int
    repos_failed_verification: int
    repos_flagged_change: int
    error_message: Optional[str] = None
    details: Optional[dict[str, Any]] = None
    started_at: datetime
    completed_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class IssueLabelSchema(BaseModel):
    name: str
    color: Optional[str]

    model_config = {"from_attributes": True}


class IssueSchema(BaseModel):
    id: uuid.UUID
    repository_id: uuid.UUID
    repository_full_name: Optional[str] = None
    program_slug: Optional[str] = None
    program_year: Optional[int] = None
    github_issue_number: int
    title: str
    body: Optional[str]
    state: str
    github_url: str
    author_github_username: Optional[str]
    is_assigned: bool
    assignee_github_username: Optional[str]
    labels: List[IssueLabelSchema] = []
    created_at: Optional[datetime]
    updated_at: Optional[datetime]

    model_config = {"from_attributes": True}


class AIAnalysisSchema(BaseModel):
    id: uuid.UUID
    issue_id: uuid.UUID
    plain_explanation: Optional[str]
    expected_outcome: Optional[str]
    skills_required: Optional[List[str]]
    difficulty_estimate: Optional[str]
    implementation_approach: Optional[str]
    files_to_investigate: Optional[List[str]]
    complexity_assessment: Optional[str]
    confidence_score: Optional[float]
    analyzed_at: datetime

    model_config = {"from_attributes": True}


class PullRequestSchema(BaseModel):
    id: uuid.UUID
    repository_id: uuid.UUID
    repository_full_name: Optional[str] = None
    program_slug: Optional[str] = None
    program_year: Optional[int] = None
    github_pr_number: int
    title: str
    body: Optional[str] = None
    state: str
    github_url: str
    author_github_username: Optional[str]
    is_merged: bool
    merged_at: Optional[datetime]
    created_at: Optional[datetime]

    model_config = {"from_attributes": True}


class PointAwardSchema(BaseModel):
    id: uuid.UUID
    issue_id: uuid.UUID
    pull_request_id: uuid.UUID
    user_id: Optional[uuid.UUID] = None
    program_id: uuid.UUID
    program_year_id: uuid.UUID
    difficulty_label: str
    points_awarded: int
    awarded_at: datetime
    award_note: Optional[str] = None
    program_slug: Optional[str] = None
    program_name: Optional[str] = None
    program_year: Optional[int] = None
    issue_number: Optional[int] = None
    issue_title: Optional[str] = None
    pull_request_number: Optional[int] = None
    github_url: Optional[str] = None

    model_config = {"from_attributes": True}


class AssignmentDraftSchema(BaseModel):
    id: uuid.UUID
    issue_id: uuid.UUID
    draft_text: str
    generated_comment: Optional[str] = None
    final_comment: Optional[str] = None
    issue_url: Optional[str] = None
    issue_updated_at: Optional[datetime] = None
    issue_content_hash: Optional[str] = None
    model_used: Optional[str] = None
    generated_at: Optional[datetime] = None
    status: str
    approval_status: str = "pending"
    approved_at: Optional[datetime] = None
    posting_status: str = "not_posted"
    posting_error: Optional[str] = None
    posted_comment_id: Optional[int] = None
    posted_comment_url: Optional[str] = None
    posted_at: Optional[datetime] = None
    comment_type: str = "assignment_request"
    quality_checks: Optional[dict[str, Any]] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class LeaderboardEntrySchema(BaseModel):
    rank: int
    github_username: str
    avatar_url: Optional[str]
    total_points: int
    contributions: int


class PointsSummarySchema(BaseModel):
    program_slug: str
    program_name: str
    program_year: int
    year_label: Optional[str]
    total_points: int
    contributions: int


class LinkedIssueHistorySchema(BaseModel):
    issue_id: uuid.UUID
    github_issue_number: int
    title: str
    state: str
    difficulty_labels: List[str]
    award: Optional[PointAwardSchema] = None


class PullRequestHistorySchema(BaseModel):
    id: uuid.UUID
    github_pr_number: int
    title: str
    state: str
    is_merged: bool
    merged_at: Optional[datetime]
    created_at: Optional[datetime]
    github_url: str
    repository_full_name: Optional[str] = None
    program_slug: Optional[str] = None
    program_year: Optional[int] = None
    linked_issues: List[LinkedIssueHistorySchema] = []
    award: Optional[PointAwardSchema] = None
    points_status: str
    points_explanation: str


class ContributionHistorySchema(BaseModel):
    pull_requests: List[PullRequestHistorySchema]
    awards: List[PointAwardSchema]


class ManualReviewFlagSchema(BaseModel):
    id: uuid.UUID
    issue_id: Optional[uuid.UUID] = None
    pull_request_id: Optional[uuid.UUID] = None
    reason: str
    details: Optional[str] = None
    status: str
    created_at: Optional[datetime] = None
    resolved_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class IssueDetailSchema(IssueSchema):
    closed_at: Optional[datetime] = None
    fetched_at: Optional[datetime] = None
    label_history_synced_at: Optional[datetime] = None
    ai_analysis: Optional[AIAnalysisSchema] = None
    point_award: Optional[PointAwardSchema] = None
    manual_review_flags: List[ManualReviewFlagSchema] = []


class SetupProgramSchema(BaseModel):
    id: str
    slug: str
    name: str
    website_url: Optional[str] = None
    verification_status: str = "verified"
    is_active: bool


class SetupStatusSchema(BaseModel):
    github_oauth_configured: bool
    github_webhook_configured: bool
    ai_configured: bool
    token_storage_configured: bool
    database_configured: bool
    programs: List[SetupProgramSchema]
    program_years: int
    scoring_rules: int
    monitored_repositories: int
    monitored_by_program: dict[str, int] = {}
    monitored_nsoc_repositories: int
    monitored_wocs_repositories: int
    issues_tracked: int
    ready_to_track: bool
    missing_steps: List[str]


class ManualReviewListItemSchema(BaseModel):
    id: uuid.UUID
    reason: str
    details: Optional[str] = None
    status: str
    created_at: Optional[datetime] = None
    resolved_at: Optional[datetime] = None
    issue_id: Optional[uuid.UUID] = None
    issue_number: Optional[int] = None
    issue_title: Optional[str] = None
    repository_full_name: Optional[str] = None
    program_slug: Optional[str] = None
    program_year: Optional[int] = None
    pull_request_id: Optional[uuid.UUID] = None
    pull_request_number: Optional[int] = None
    pull_request_title: Optional[str] = None


class ManualReviewResolveRequest(BaseModel):
    status: str = Field(..., pattern="^(resolved|dismissed)$")
    note: Optional[str] = Field(None, max_length=2000)


class ManualAwardRequest(BaseModel):
    pull_request_id: uuid.UUID
    difficulty_label: str = Field(..., min_length=1, max_length=50)
    note: Optional[str] = Field(None, max_length=2000)


class AuditLogSchema(BaseModel):
    id: uuid.UUID
    actor_id: Optional[uuid.UUID] = None
    action: str
    entity_type: Optional[str] = None
    entity_id: Optional[uuid.UUID] = None
    before_state: Optional[dict] = None
    after_state: Optional[dict] = None
    ip_address: Optional[str] = None
    created_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class AssignmentRequestApproval(BaseModel):
    draft_text: str = Field(..., min_length=1, max_length=1500)
    approved: bool = Field(
        ...,
        description="Must be true. Confirms the human reviewed the final comment text.",
    )
