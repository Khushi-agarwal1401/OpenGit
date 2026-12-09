"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Search, Filter, ExternalLink, MessageSquare, Brain } from "lucide-react";
import { api, type Issue } from "@/lib/api";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { DifficultyBadge } from "@/components/issues/DifficultyBadge";
import { AIAnalysisPanel } from "@/components/issues/AIAnalysisPanel";
import { AssignmentRequestModal } from "@/components/issues/AssignmentRequestModal";
import { formatRelativeDate, normalizeDifficultyLabel } from "@/lib/utils";

const DIFFICULTY_LEVELS = ["level 1", "level 2", "level 3"];

export default function IssuesPage() {
  const [search, setSearch] = useState("");
  const [difficulty, setDifficulty] = useState("");
  const [showAssigned, setShowAssigned] = useState<boolean | undefined>(false);
  const [expandedIssue, setExpandedIssue] = useState<string | null>(null);
  const [assignIssue, setAssignIssue] = useState<Issue | null>(null);

  const { data: issues, isLoading } = useQuery({
    queryKey: ["issues", search, difficulty, showAssigned],
    queryFn: () =>
      api.issues
        .list({
          search: search || undefined,
          difficulty: difficulty || undefined,
          is_assigned: showAssigned,
          state: "open",
          per_page: 50,
        })
        .then((r) => r.data),
  });

  return (
    <DashboardLayout>
      <div className="max-w-5xl mx-auto space-y-5">
        <div>
          <h1 className="text-xl font-bold">Issue Explorer</h1>
          <p className="text-sm text-muted-foreground">
            Browse open issues from NSOC and WOCS repositories
          </p>
        </div>

        {/* Filters */}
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
          <div className="text-center py-12 text-muted-foreground">
            <Search className="w-8 h-8 mx-auto mb-3 opacity-30" />
            <p>No issues found</p>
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
              >
                <MessageSquare className="w-3.5 h-3.5" />
                Request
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
