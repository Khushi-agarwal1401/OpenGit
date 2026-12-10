"""SQLAlchemy ORM models — imported here so Alembic can discover them."""
from app.models.user import User, GithubAccount
from app.models.program import Program, ProgramYear, ScoringRule, UserProgramEnrollment
from app.models.repository import Repository
from app.models.issue import Issue, IssueLabel, IssueLabelEvent, IssueAssignment
from app.models.pull_request import PullRequest, IssuePullRequest
from app.models.award import PointAward, ManualReviewFlag
from app.models.webhook import GithubWebhookDelivery
from app.models.ai import AIIssueAnalysis, AssignmentCommentDraft
from app.models.audit import AuditLog
from app.models.project import (
    Project,
    ProjectRepositoryMapping,
    ProjectSourceRecord,
    SyncRun,
)

__all__ = [
    "User",
    "GithubAccount",
    "Program",
    "ProgramYear",
    "ScoringRule",
    "UserProgramEnrollment",
    "Repository",
    "Project",
    "ProjectSourceRecord",
    "ProjectRepositoryMapping",
    "SyncRun",
    "Issue",
    "IssueLabel",
    "IssueLabelEvent",
    "IssueAssignment",
    "PullRequest",
    "IssuePullRequest",
    "PointAward",
    "ManualReviewFlag",
    "GithubWebhookDelivery",
    "AIIssueAnalysis",
    "AssignmentCommentDraft",
    "AuditLog",
]
