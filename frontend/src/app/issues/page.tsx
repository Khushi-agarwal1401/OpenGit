"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Search, ExternalLink, MessageSquare, Brain, RefreshCw } from "lucide-react";
import { api, type Issue } from "@/lib/api";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { DifficultyBadge } from "@/components/issues/DifficultyBadge";
import { AIAnalysisPanel } from "@/components/issues/AIAnalysisPanel";
import { AssignmentRequestModal } from "@/components/issues/AssignmentRequestModal";
import { formatRelativeDate, normalizeDifficultyLabel } from "@/lib/utils";

const DIFFICULTY_LEVELS = ["level 1", "level 2", "level 3"];

export default function IssuesPage() {
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [difficulty, setDifficulty] = useState("");
  const [programSlug, setProgramSlug] = useState("");
  const [myProjects, setMyProjects] = useState(true);
  const [showAssigned, setShowAssigned] = useState<boolean | undefined>(false);
  const [expandedIssue, setExpandedIssue] = useState<string | null>(null);
  const [assignIssue, setAssignIssue] = useState<Issue | null>(null);

  const { data: issues, isLoading } = useQuery({
    queryKey: ["issues", search, difficulty, programSlug, myProjects, showAssigned],
    queryFn: () =>
      api.issues
        .list({
          search: search || undefined,
          difficulty: difficulty || undefined,
          program_slug: programSlug || undefined,
          my_projects: myProjects,
          is_assigned: showAssigned,
          state: "open",
          per_page: 50,
        })
        .then((r) => r.data),
  });

  const syncMutation = useMutation({
    mutationFn: () => api.issues.syncOpen({ my_projects: myProjects }).then((r) => r.data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["issues"] });
    },
  });

  return (
    <DashboardLayout>
      <div className="max-w-5xl mx-auto space-y-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-xl font-bold">Issue Explorer &amp; AI Commentor</h1>
            <p className="text-sm text-muted-foreground">
              Browse unassigned issues and generate personalized AI comments to request assignment on GitHub
            </p>
          </div>
          <button
            onClick={() => syncMutation.mutate()}
            disabled={syncMutation.isPending}
            className="inline-flex items-center gap-2 px-3 py-2 text-sm border border-border rounded-md hover:bg-muted transition-colors disabled:opacity-50"
          >
            <RefreshCw className={`w-4 h-4 ${syncMutation.isPending ? "animate-spin" : ""}`} />
            {syncMutation.isPending ? "Syncing..." : "Sync Open Issues"}
          </button>
        </div>

        {/* Scope & Filters */}
        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={() => setMyProjects(true)}
            className={`px-3 py-1.5 rounded-md text-xs font-medium transition-colors ${
              myProjects
                ? "bg-primary text-primary-foreground"
                : "bg-card border border-border text-muted-foreground hover:text-foreground"
            }`}
          >
            Projects I&apos;m Working On
          </button>
          <button
            onClick={() => setMyProjects(false)}
            className={`px-3 py-1.5 rounded-md text-xs font-medium transition-colors ${
              !myProjects
                ? "bg-primary text-primary-foreground"
                : "bg-card border border-border text-muted-foreground hover:text-foreground"
            }`}
          >
            All Monitored Projects
          </button>
        </div>

        <div className="flex flex-col sm:flex-row gap-3">
          <div className="relative flex-1">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
            <input
              type="text"
              placeholder="Search issues..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="w-full pl-9 pr-4 py-2 bg-card border border-border rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-ring"
            />
          </div>

          <select
            value={programSlug}
            onChange={(e) => setProgramSlug(e.target.value)}
            className="bg-card border border-border rounded-md px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
          >
            <option value="">All programs</option>
            <option value="nsoc">NSOC</option>
            <option value="wocs">WOCS</option>
          </select>

          <select
            value={difficulty}
            onChange={(e) => setDifficulty(e.target.value)}
            className="bg-card border border-border rounded-md px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
          >
            <option value="">All difficulties</option>
            {DIFFICULTY_LEVELS.map((l) => (
              <option key={l} value={l}>
                {l.charAt(0).toUpperCase() + l.slice(1)}
              </option>
            ))}
          </select>

          <label className="flex items-center gap-2 text-sm cursor-pointer">
            <input
              type="checkbox"
              checked={showAssigned === undefined}
              onChange={(e) => setShowAssigned(e.target.checked ? undefined : false)}
              className="rounded"
            />
            Show assigned
          </label>
        </div>

        {/* Issue list */}
        {isLoading ? (
          <div className="space-y-3">
            {[...Array(5)].map((_, i) => (
              <div key={i} className="h-24 bg-muted animate-pulse rounded-lg" />
            ))}
          </div>
        ) : !issues?.length ? (
          <div className="text-center py-12 text-muted-foreground space-y-3">
            <Search className="w-8 h-8 mx-auto opacity-30" />
            <p>
              {myProjects
                ? "No open unassigned issues found in the projects you've contributed to yet."
                : "No issues found"}
            </p>
            {myProjects && (
              <button
                onClick={() => setMyProjects(false)}
                className="px-3 py-1.5 text-xs border border-border rounded-md hover:bg-muted text-foreground"
              >
                Browse All Monitored NSOC &amp; WOCS Projects
              </button>
            )}
          </div>
        ) : (
          <div className="space-y-2">
            {issues.map((issue) => (
              <IssueCard
                key={issue.id}
                issue={issue}
                isExpanded={expandedIssue === issue.id}
                onToggleExpand={() =>
                  setExpandedIssue(expandedIssue === issue.id ? null : issue.id)
                }
                onRequestAssignment={() => setAssignIssue(issue)}
              />
            ))}
          </div>
        )}
      </div>

      {/* Assignment modal */}
      {assignIssue && (
        <AssignmentRequestModal
          issue={assignIssue}
          onClose={() => setAssignIssue(null)}
        />
      )}
    </DashboardLayout>
  );
}

function IssueCard({
  issue,
  isExpanded,
  onToggleExpand,
  onRequestAssignment,
}: {
  issue: Issue;
  isExpanded: boolean;
  onToggleExpand: () => void;
  onRequestAssignment: () => void;
}) {
  const difficultyLabels = issue.labels.filter((l) =>
    ["level 1", "level 2", "level 3"].includes(normalizeDifficultyLabel(l.name))
  );

  return (
    <div className="bg-card border border-border rounded-lg overflow-hidden">
      <div className="p-4">
        <div className="flex items-start gap-3">
          <div className="flex-1 min-w-0">
            <div className="flex items-center gap-2 flex-wrap mb-1">
              {issue.program_slug && (
                <span className="px-1.5 py-0.5 text-[11px] font-medium uppercase rounded bg-muted text-muted-foreground">
                  {issue.program_slug}
                </span>
              )}
              {issue.repository_full_name && (
                <span className="text-xs font-mono text-muted-foreground">
                  {issue.repository_full_name}
                </span>
              )}
              <span className="text-xs text-muted-foreground">#{issue.github_issue_number}</span>
              {difficultyLabels.map((l) => (
                <DifficultyBadge key={l.name} level={l.name} />
              ))}
              {issue.is_assigned && (
                <span className="px-1.5 py-0.5 text-xs rounded bg-blue-100 text-blue-700 dark:bg-blue-900 dark:text-blue-300">
                  Assigned
                </span>
              )}
            </div>
            <h3 className="font-medium text-sm leading-snug">{issue.title}</h3>
            <p className="text-xs text-muted-foreground mt-1">
              {formatRelativeDate(issue.created_at)}
            </p>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <a
              href={issue.github_url}
              target="_blank"
              rel="noopener noreferrer"
              className="p-1.5 hover:bg-muted rounded-md transition-colors"
              title="Open on GitHub"
            >
              <ExternalLink className="w-3.5 h-3.5 text-muted-foreground" />
            </a>
            <button
              onClick={onToggleExpand}
              className="p-1.5 hover:bg-muted rounded-md transition-colors"
              title="View AI analysis"
            >
              <Brain className="w-3.5 h-3.5 text-muted-foreground" />
            </button>
            {!issue.is_assigned && (
              <button
                onClick={onRequestAssignment}
                className="flex items-center gap-1 px-2.5 py-1 bg-primary/10 text-primary hover:bg-primary/20 rounded-md text-xs font-medium transition-colors"
                title="Generate AI assignment request comment for GitHub"
              >
                <MessageSquare className="w-3.5 h-3.5" />
                AI Comment
              </button>
            )}
          </div>
        </div>
      </div>

      {/* AI Analysis */}
      {isExpanded && (
        <div className="border-t border-border p-4">
          <AIAnalysisPanel issueId={issue.id} />
        </div>
      )}
    </div>
  );
}
