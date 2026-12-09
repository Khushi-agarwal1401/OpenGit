"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { GitPullRequest, BookOpen, Award, ExternalLink } from "lucide-react";
import { api } from "@/lib/api";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { DifficultyBadge } from "@/components/issues/DifficultyBadge";
import { formatDate, formatRelativeDate, getPRStatusColor, cn } from "@/lib/utils";

type Tab = "assignments" | "prs" | "points";

export default function ContributionsPage() {
  const [tab, setTab] = useState<Tab>("assignments");

  const { data: assignments } = useQuery({
    queryKey: ["my-assignments"],
    queryFn: () => api.contributions.getAssignments().then((r) => r.data),
  });

  const { data: prs } = useQuery({
    queryKey: ["my-prs"],
    queryFn: () => api.contributions.getPullRequests().then((r) => r.data),
  });

  const { data: points } = useQuery({
    queryKey: ["my-points"],
    queryFn: () => api.contributions.getPoints().then((r) => r.data),
  });

  return (
    <DashboardLayout>
      <div className="max-w-4xl mx-auto space-y-5">
        <div>
          <h1 className="text-xl font-bold">My Contributions</h1>
          <p className="text-sm text-muted-foreground">
            Your assignments, pull requests, and points
          </p>
        </div>

        {/* Tabs */}
        <div className="flex border-b border-border gap-4">
          {[
            { id: "assignments", label: "Assigned Issues", icon: BookOpen, count: assignments?.length },
            { id: "prs", label: "Pull Requests", icon: GitPullRequest, count: prs?.length },
            { id: "points", label: "Points", icon: Award, count: undefined },
          ].map(({ id, label, icon: Icon, count }) => (
            <button
              key={id}
              onClick={() => setTab(id as Tab)}
              className={cn(
                "flex items-center gap-2 pb-2 text-sm font-medium border-b-2 transition-colors",
                tab === id
                  ? "border-primary text-foreground"
                  : "border-transparent text-muted-foreground hover:text-foreground"
              )}
            >
              <Icon className="w-4 h-4" />
              {label}
              {count !== undefined && (
                <span className="px-1.5 py-0.5 bg-muted text-xs rounded-full">{count}</span>
              )}
            </button>
          ))}
        </div>

        {/* Assignments tab */}
        {tab === "assignments" && (
          <div className="space-y-2">
            {!assignments?.length ? (
              <EmptyState icon={BookOpen} message="No assigned issues yet" />
            ) : (
              assignments.map((issue) => {
                const diffLabels = issue.labels.filter((l) =>
                  ["level 1", "level 2", "level 3"].includes(l.name.toLowerCase())
                );
                return (
                  <div
                    key={issue.id}
                    className="bg-card border border-border rounded-lg p-4 flex items-start justify-between gap-3"
                  >
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-2 flex-wrap mb-1">
                        <span className="text-xs text-muted-foreground">
                          #{issue.github_issue_number}
                        </span>
                        {diffLabels.map((l) => (
                          <DifficultyBadge key={l.name} level={l.name} />
                        ))}
                      </div>
                      <p className="text-sm font-medium">{issue.title}</p>
                      <p className="text-xs text-muted-foreground mt-0.5">
                        {formatRelativeDate(issue.created_at)}
                      </p>
                    </div>
                    <a
                      href={issue.github_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="shrink-0 p-1.5 hover:bg-muted rounded-md"
                    >
                      <ExternalLink className="w-4 h-4 text-muted-foreground" />
                    </a>
                  </div>
                );
              })
            )}
          </div>
        )}

        {/* PRs tab */}
        {tab === "prs" && (
          <div className="space-y-2">
            {!prs?.length ? (
              <EmptyState icon={GitPullRequest} message="No pull requests found" />
            ) : (
              prs.map((pr) => (
                <div
                  key={pr.id}
                  className="bg-card border border-border rounded-lg p-4 flex items-start justify-between gap-3"
                >
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2 mb-1">
                      <span
                        className={cn(
                          "px-2 py-0.5 text-xs rounded-full font-medium",
                          getPRStatusColor(pr.state, pr.is_merged)
                        )}
                      >
                        {pr.is_merged ? "Merged" : pr.state}
                      </span>
                      <span className="text-xs text-muted-foreground">#{pr.github_pr_number}</span>
                    </div>
                    <p className="text-sm font-medium">{pr.title}</p>
                    <p className="text-xs text-muted-foreground mt-0.5">
                      {pr.is_merged
                        ? `Merged ${formatDate(pr.merged_at)}`
                        : `Opened ${formatRelativeDate(pr.created_at)}`}
                    </p>
                  </div>
                  <a
                    href={pr.github_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="shrink-0 p-1.5 hover:bg-muted rounded-md"
                  >
                    <ExternalLink className="w-4 h-4 text-muted-foreground" />
                  </a>
                </div>
              ))
            )}
          </div>
        )}

        {/* Points tab */}
        {tab === "points" && (
          <div className="space-y-3">
            {!points?.length ? (
              <EmptyState icon={Award} message="No points earned yet" />
            ) : (
              points.map((summary) => (
                <div
                  key={`${summary.program_slug}-${summary.program_year}`}
                  className="bg-card border border-border rounded-lg p-4"
                >
                  <div className="flex items-center justify-between mb-1">
                    <div className="flex items-center gap-2">
                      <span
                        className={cn(
                          "text-xs font-semibold px-2 py-0.5 rounded-full",
                          summary.program_slug === "nsoc"
                            ? "bg-blue-100 text-blue-700 dark:bg-blue-900 dark:text-blue-300"
                            : "bg-purple-100 text-purple-700 dark:bg-purple-900 dark:text-purple-300"
                        )}
                      >
                        {summary.program_slug.toUpperCase()}
                      </span>
                      <span className="text-sm font-medium">
                        {summary.year_label ?? summary.program_year}
                      </span>
                    </div>
                    <span className="text-xl font-bold">{summary.total_points} pts</span>
                  </div>
                  <p className="text-xs text-muted-foreground">
                    {summary.contributions} merged contribution{summary.contributions !== 1 ? "s" : ""}
                  </p>
                </div>
              ))
            )}
          </div>
        )}
      </div>
    </DashboardLayout>
  );
}

function EmptyState({ icon: Icon, message }: { icon: any; message: string }) {
  return (
    <div className="text-center py-12 text-muted-foreground">
      <Icon className="w-8 h-8 mx-auto mb-3 opacity-30" />
      <p className="text-sm">{message}</p>
    </div>
  );
}
