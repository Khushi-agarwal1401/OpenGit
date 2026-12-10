/**
 * Typed API client using axios.
 * Tokens are stored in memory (and optionally localStorage for persistence).
 * Never sent to any domain other than the configured BACKEND_URL.
 */
import axios, { AxiosInstance, AxiosResponse } from "axios";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000/api/v1";

let _token: string | null = null;

export function setToken(token: string | null) {
  _token = token;
  if (typeof window !== "undefined") {
    if (token) {
      localStorage.setItem("tracker_token", token);
    } else {
      localStorage.removeItem("tracker_token");
    }
  }
}

export function getToken(): string | null {
  if (_token) return _token;
  if (typeof window !== "undefined") {
    return localStorage.getItem("tracker_token");
  }
  return null;
}

const client: AxiosInstance = axios.create({
  baseURL: API_BASE,
  headers: { "Content-Type": "application/json" },
  // The browser authenticates with an HttpOnly session cookie set by the
  // backend OAuth callback. Tokens never reach JavaScript. `withCredentials`
  // is required for the cookie to be sent on cross-origin (localhost:3000 ->
  // localhost:8000) requests.
  withCredentials: true,
});

client.interceptors.request.use((config) => {
  const token = getToken();
  if (token) {
    config.headers["Authorization"] = `Bearer ${token}`;
  }
  return config;
});

client.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      setToken(null);
      if (
        typeof window !== "undefined" &&
        !window.location.pathname.startsWith("/auth/")
      ) {
        window.location.href = "/auth/login";
      }
    }
    return Promise.reject(error);
  }
);

// ----- Types -----

export interface Program {
  id: string;
  slug: string;
  name: string;
  description: string | null;
  website_url: string | null;
  rules_url?: string | null;
  official_leaderboard_url?: string | null;
  rules_metadata?: {
    dates_or_phases?: string[];
    limits?: string[];
    rules_hash?: string | null;
  } | null;
  verification_status?: "verified" | "unverified" | "rejected" | string;
  created_by_id?: string | null;
  verified_at?: string | null;
  confirmations_count?: number;
  is_enrolled?: boolean;
  is_active: boolean;
}

export interface ProgramRuleInput {
  difficulty_level: string;
  points: number;
}

export interface ProgramPreviewProject {
  name: string;
  description: string | null;
  technologies: string[];
  admin_name: string | null;
  admin_github: string | null;
  project_page_url: string | null;
  github_url: string | null;
  verified: boolean;
  verification_status: string;
  verification_error: string | null;
  has_level_labels: boolean;
  matched_level_labels: string[];
  verification?: Record<string, unknown>;
}

export interface ProgramPreviewResponse {
  already_exists: boolean;
  existing_program: Program | null;
  suggested_slug: string;
  normalized_website_url: string | null;
  discovered_rules_url: string | null;
  official_leaderboard_url: string | null;
  found_projects_count: number;
  verified_repos_count: number;
  level_labels_found_count: number;
  extracted_rules: ProgramRuleInput[];
  dates_or_phases?: string[];
  limits?: string[];
  rules_hash?: string | null;
  discovered_projects: ProgramPreviewProject[];
  warnings: string[];
  needs_manual_fallback: boolean;
  summary_message: string;
}

export interface ProgramYear {
  id: string;
  program_id: string;
  year: number;
  label: string | null;
  is_active: boolean;
}

export interface ScoringRule {
  id: string;
  program_year_id: string;
  difficulty_level: string;
  points: number;
}

export interface Repository {
  id: string;
  program_year_id: string;
  owner: string;
  name: string;
  full_name: string;
  github_url: string;
  description: string | null;
  is_monitored: boolean;
}

export interface IssueLabel {
  name: string;
  color: string | null;
}

export interface Issue {
  id: string;
  repository_id: string;
  repository_full_name?: string | null;
  program_slug?: string | null;
  program_year?: number | null;
  github_issue_number: number;
  title: string;
  body: string | null;
  state: string;
  github_url: string;
  author_github_username: string | null;
  is_assigned: boolean;
  assignee_github_username: string | null;
  labels: IssueLabel[];
  created_at: string | null;
  updated_at: string | null;
}

export interface AIAnalysis {
  id: string;
  issue_id: string;
  plain_explanation: string | null;
  expected_outcome: string | null;
  skills_required: string[] | null;
  difficulty_estimate: string | null;
  implementation_approach: string | null;
  files_to_investigate: string[] | null;
  complexity_assessment: string | null;
  confidence_score: number | null;
  analyzed_at: string;
}

export interface PullRequest {
  id: string;
  repository_id?: string;
  repository_full_name?: string | null;
  program_slug?: string | null;
  program_year?: number | null;
  github_pr_number: number;
  title: string;
  state: string;
  github_url: string;
  author_github_username?: string | null;
  is_merged: boolean;
  merged_at: string | null;
  created_at: string | null;
  points_status?: string;
  points_explanation?: string;
}

export interface PointAward {
  id: string;
  issue_id: string;
  pull_request_id: string;
  program_id: string;
  program_year_id: string;
  difficulty_label: string;
  points_awarded: number;
  awarded_at: string;
  award_note?: string | null;
  program_slug?: string | null;
  program_name?: string | null;
  program_year?: number | null;
  issue_number?: number | null;
  issue_title?: string | null;
  pull_request_number?: number | null;
  github_url?: string | null;
}

export interface PointsSummary {
  program_slug: string;
  program_name: string;
  program_year: number;
  year_label: string | null;
  total_points: number;
  contributions: number;
}

export interface DraftQualityChecks {
  passed: boolean;
  hard_failures: string[];
  warnings: string[];
  checks: Record<string, boolean>;
  context_sources_used?: string[];
  problem_understood?: string;
  acceptance_criteria_summary?: string;
  proposed_approach_summary?: string;
  referenced_files?: string[];
  referenced_technologies?: string[];
  maintainer_instructions_detected?: string[];
  existing_proposals_summary?: string;
  insufficient_info_reason?: string | null;
  existing_comments_reviewed?: number;
  other_assignment_requests_count?: number;
}

export interface AssignmentDraft {
  id: string;
  issue_id: string;
  draft_text: string;
  generated_comment: string | null;
  final_comment: string | null;
  issue_url: string | null;
  issue_updated_at: string | null;
  issue_content_hash: string | null;
  model_used: string | null;
  generated_at: string | null;
  status: string;
  approval_status: string;
  approved_at: string | null;
  posting_status: string;
  posting_error: string | null;
  posted_comment_id: number | null;
  posted_comment_url: string | null;
  posted_at: string | null;
  comment_type: "assignment_request" | "clarification_request" | string;
  quality_checks: DraftQualityChecks | null;
  created_at: string;
}

export interface LeaderboardEntry {
  rank: number;
  github_username: string;
  avatar_url: string | null;
  total_points: number;
  contributions: number;
}

export interface ProgramBreakdown {
  id: string;
  slug: string;
  name: string;
  verification_status: string;
  official_leaderboard_url: string | null;
  monitored_repositories: number;
  projects_worked_on: number;
  pull_requests_opened: number;
  pull_requests_merged: number;
  total_points: number;
}

export interface ContributionOverview {
  assigned_issues: number;
  pull_requests_opened: number;
  pull_requests_merged: number;
  nsoc_pull_requests_merged?: number;
  wocs_pull_requests_merged?: number;
  projects_worked_on?: number;
  nsoc_projects_worked_on?: number;
  wocs_projects_worked_on?: number;
  total_points: number;
  points_by_program: PointsSummary[];
  programs_breakdown?: ProgramBreakdown[];
  monitored_repositories?: Record<string, number>;
  monitored_nsoc_repositories?: number;
  monitored_wocs_repositories?: number;
  open_unassigned_issues?: number;
  last_contributions_synced_at?: string | null;
}

export interface ProjectMentor {
  name: string;
  github: string | null;
  role: string | null;
}

export interface ProjectVerifiedRepository {
  id: string;
  full_name: string;
  github_url: string;
  default_branch: string | null;
  language: string | null;
  visibility: string | null;
  is_private: boolean;
  has_issues: boolean;
  verification_status: string;
  is_monitored: boolean;
  verified_at: string | null;
  mapping_status: string;
}

export interface Project {
  id: string;
  program_id: string;
  program_year_id: string;
  program_slug: string | null;
  program_year: number | null;
  external_id: string | null;
  normalized_project_url: string | null;
  name: string;
  description: string | null;
  technologies: string[];
  admin_name: string | null;
  admin_github: string | null;
  mentors: ProjectMentor[];
  difficulty: string | null;
  project_page_url: string | null;
  source_url: string;
  discovered_github_url: string | null;
  verification_status: string;
  verification_error: string | null;
  is_active: boolean;
  first_seen_at: string;
  last_seen_at: string | null;
  last_synced_at: string | null;
  collected_at: string | null;
  inactive_at: string | null;
  verified_repository: ProjectVerifiedRepository | null;
}

export interface ProjectDirectoryResponse {
  items: Project[];
  total: number;
  page: number;
  per_page: number;
  available_technologies: string[];
  last_synced_at: string | null;
}

export interface SyncRun {
  id: string;
  program_id: string | null;
  program_year_id: string | null;
  program_slug: string;
  trigger_type: string;
  status: string;
  source_url: string | null;
  projects_discovered: number;
  projects_added: number;
  projects_updated: number;
  projects_deactivated: number;
  repos_verified: number;
  repos_failed_verification: number;
  repos_flagged_change: number;
  error_message: string | null;
  details: Record<string, unknown> | null;
  started_at: string;
  completed_at: string | null;
}

export interface SetupProgram {
  id: string;
  slug: string;
  name: string;
  website_url: string | null;
  verification_status?: string;
  is_active: boolean;
}

export interface SetupStatus {
  github_oauth_configured: boolean;
  github_webhook_configured: boolean;
  ai_configured: boolean;
  token_storage_configured: boolean;
  database_configured: boolean;
  programs: SetupProgram[];
  program_years: number;
  scoring_rules: number;
  monitored_repositories: number;
  monitored_by_program?: Record<string, number>;
  monitored_nsoc_repositories: number;
  monitored_wocs_repositories: number;
  issues_tracked: number;
  ready_to_track: boolean;
  missing_steps: string[];
}

export interface UserCapabilities {
  github_oauth: boolean;
  webhooks: boolean;
  ai_analysis: boolean;
  token_storage: boolean;
}

export interface UserProfile {
  id: string;
  username: string;
  email: string;
  is_admin: boolean;
  github: {
    connected: boolean;
    username: string | null;
    avatar_url: string | null;
    profile_url: string | null;
  };
  capabilities: UserCapabilities;
}

// ----- API calls -----

export const api = {
  auth: {
    getLoginUrl: (): Promise<AxiosResponse<{ authorization_url: string; state: string }>> =>
      client.get("/auth/github/login"),
    getMe: (): Promise<AxiosResponse<UserProfile>> => client.get("/auth/me"),
    logout: (): Promise<AxiosResponse> => client.post("/auth/logout"),
  },

  programs: {
    list: (include_inactive?: boolean): Promise<AxiosResponse<Program[]>> =>
      client.get("/programs", { params: include_inactive ? { include_inactive: true } : {} }),
    listEnrollments: (): Promise<AxiosResponse<Program[]>> =>
      client.get("/programs/enrollments"),
    preview: (data: {
      name: string;
      website_url?: string;
      rules_url?: string;
      official_leaderboard_url?: string;
      manual_repo_urls?: string[];
      manual_rules_text?: string;
    }): Promise<AxiosResponse<ProgramPreviewResponse>> =>
      client.post("/programs/preview", data),
    create: (data: {
      name: string;
      slug?: string;
      description?: string;
      website_url?: string;
      rules_url?: string;
      official_leaderboard_url?: string;
      year?: number;
      rules?: ProgramRuleInput[];
      dates_or_phases?: string[];
      limits?: string[];
      rules_hash?: string | null;
      discovered_projects?: ProgramPreviewProject[];
      manual_repo_urls?: string[];
    }): Promise<AxiosResponse<Program>> => client.post("/programs", data),
    enroll: (programId: string, confirm = false): Promise<AxiosResponse<Program>> =>
      client.post(`/programs/${programId}/enroll`, null, { params: confirm ? { confirm: true } : {} }),
    unenroll: (programId: string): Promise<AxiosResponse> =>
      client.delete(`/programs/${programId}/enroll`),
    confirm: (programId: string): Promise<AxiosResponse<Program>> =>
      client.post(`/programs/${programId}/confirm`),
    approve: (programId: string, approve = true): Promise<AxiosResponse<Program>> =>
      client.post(`/programs/${programId}/approve`, { approve }),
    get: (id: string): Promise<AxiosResponse<Program>> => client.get(`/programs/${id}`),
    getYears: (programId: string): Promise<AxiosResponse<ProgramYear[]>> =>
      client.get(`/programs/${programId}/years`),
    getRules: (programId: string, yearId: string): Promise<AxiosResponse<ScoringRule[]>> =>
      client.get(`/programs/${programId}/years/${yearId}/rules`),
  },

  repositories: {
    list: (programYearId?: string): Promise<AxiosResponse<Repository[]>> =>
      client.get("/repositories", { params: programYearId ? { program_year_id: programYearId } : {} }),
    add: (data: { program_year_id: string; owner: string; name: string }): Promise<AxiosResponse<Repository>> =>
      client.post("/repositories", data),
  },

  issues: {
    list: (params?: {
      program_slug?: string;
      program_year?: number;
      repository_id?: string;
      my_projects?: boolean;
      state?: string;
      is_assigned?: boolean;
      difficulty?: string;
      search?: string;
      page?: number;
      per_page?: number;
    }): Promise<AxiosResponse<Issue[]>> => client.get("/issues", { params }),
    syncOpen: (params?: {
      my_projects?: boolean;
      repository_id?: string;
    }): Promise<AxiosResponse<{ repositories_synced: number; open_issues_synced: number }>> =>
      client.post("/issues/sync-open", null, { params }),
    get: (id: string): Promise<AxiosResponse<Issue>> => client.get(`/issues/${id}`),
    analyze: (id: string): Promise<AxiosResponse<{ message: string }>> =>
      client.post(`/issues/${id}/analyze`),
    getAnalysis: (id: string): Promise<AxiosResponse<AIAnalysis | null>> =>
      client.get(`/issues/${id}/analysis`),
    createDraft: (
      id: string,
      options?: { regenerate?: boolean; feedback?: string }
    ): Promise<AxiosResponse<AssignmentDraft>> =>
      client.post(`/issues/${id}/assignment-draft`, options ?? {}),
    listDrafts: (id: string): Promise<AxiosResponse<AssignmentDraft[]>> =>
      client.get(`/issues/${id}/assignment-drafts`),
    rejectDraft: (issueId: string, draftId: string): Promise<AxiosResponse<AssignmentDraft>> =>
      client.post(`/issues/${issueId}/assignment-drafts/${draftId}/reject`),
    postAssignmentRequest: (
      issueId: string,
      draftId: string,
      draft_text: string
    ): Promise<AxiosResponse<AssignmentDraft>> =>
      client.post(`/issues/${issueId}/post-assignment-request/${draftId}`, {
        draft_text,
        approved: true,
      }),
  },

  contributions: {
    getOverview: (program_slug?: string): Promise<AxiosResponse<ContributionOverview>> =>
      client.get("/contributions/me", { params: program_slug ? { program_slug } : {} }),
    getAssignments: (program_slug?: string): Promise<AxiosResponse<Issue[]>> =>
      client.get("/contributions/me/assignments", {
        params: program_slug ? { program_slug } : {},
      }),
    getPullRequests: (state?: string, program_slug?: string): Promise<AxiosResponse<PullRequest[]>> =>
      client.get("/contributions/me/pull-requests", {
        params: {
          ...(state ? { state } : {}),
          ...(program_slug ? { program_slug } : {}),
        },
      }),
    getPoints: (program_slug?: string): Promise<AxiosResponse<PointsSummary[]>> =>
      client.get("/contributions/me/points", {
        params: program_slug ? { program_slug } : {},
      }),
    getAwards: (program_slug?: string): Promise<AxiosResponse<PointAward[]>> =>
      client.get("/contributions/me/awards", {
        params: program_slug ? { program_slug } : {},
      }),
    sync: (): Promise<
      AxiosResponse<{
        prs_synced: number;
        prs_merged: number;
        projects_matched: number;
        issues_assigned: number;
      }>
    > => client.post("/contributions/me/sync"),
  },

  leaderboard: {
    get: (
      programSlug: string,
      year: number,
      limit?: number
    ): Promise<AxiosResponse<LeaderboardEntry[]>> =>
      client.get(`/leaderboard/${programSlug}/${year}`, { params: limit ? { limit } : {} }),
  },

  setup: {
    getStatus: (): Promise<AxiosResponse<SetupStatus>> => client.get("/setup/status"),
  },

  projects: {
    list: (params?: {
      program_slug?: string;
      program_year?: number;
      technology?: string;
      verification_status?: string;
      include_inactive?: boolean;
      search?: string;
      page?: number;
      per_page?: number;
    }): Promise<AxiosResponse<ProjectDirectoryResponse>> =>
      client.get("/projects", { params }),
    listSyncRuns: (program_slug?: string): Promise<AxiosResponse<SyncRun[]>> =>
      client.get("/projects/sync-runs", { params: program_slug ? { program_slug } : {} }),
    syncNow: (data?: {
      program_slug?: string;
      enqueue_issue_sync?: boolean;
    }): Promise<AxiosResponse<SyncRun[]>> => client.post("/projects/sync", data ?? {}),
    resolveRepoChange: (
      projectId: string,
      action: "keep_existing" | "accept_new"
    ): Promise<AxiosResponse<Project>> =>
      client.post(`/projects/${projectId}/resolve-repo-change`, { action }),
  },
};
