"use client";

import { useQuery } from "@tanstack/react-query";
import { History, ExternalLink, Award, AlertCircle } from "lucide-react";
import { api } from "@/lib/api";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { DifficultyBadge } from "@/components/issues/DifficultyBadge";
import { formatDate, getPRStatusColor, cn } from "@/lib/utils";

export default function HistoryPage() {
  const { data: awards } = useQuery({
    queryKey: ["my-awards"],
    queryFn: () => api.contributions.getAwards().then((r) => r.data),
  });

  const { data: prs } = useQuery({
    queryKey: ["my-prs"],
    queryFn: () => api.contributions.getPullRequests("all").then((r) => r.data),
  });

  return (
    <DashboardLayout>
      <div className="max-w-4xl mx-auto space-y-6">
        <div className="flex items-center gap-2">
          <History className="w-5 h-5 text-muted-foreground" />
          <div>
            <h1 className="text-xl font-bold">Contribution History</h1>
            <p className="text-sm text-muted-foreground">
              Every tracked PR and point award
            </p>
          </div>
        </div>

        {/* Point awards */}
        <section>
          <h2 className="text-sm font-semibold text-muted-foreground uppercase tracking-wide mb-3">
            Point Awards
          </h2>
          {!awards?.length ? (
            <div className="text-center py-8 text-muted-foreground text-sm bg-muted/30 rounded-lg">
              No points awarded yet. Merge a linked PR to earn points.
            </div>
          ) : (
            <div className="space-y-2">
              {awards.map((award) => (
                <div
                  key={award.id}
                  className="bg-card border border-border rounded-lg p-4 flex items-center justify-between gap-3"
                >
                  <div className="flex items-center gap-3">
                    <div className="p-2 bg-yellow-500/10 rounded-md shrink-0">
                      <Award className="w-4 h-4 text-yellow-500" />
                    </div>
                    <div>
                      <div className="flex items-center gap-2">
                        <DifficultyBadge level={award.difficulty_label} />
                        <span className="text-xs text-muted-foreground">
                          Awarded {formatDate(award.awarded_at)}
                        </span>
                      </div>
                      <p className="text-xs text-muted-foreground mt-0.5">
                        Issue ID: {award.issue_id.slice(0, 8)}…
                      </p>
                    </div>
                  </div>
                  <span className="text-lg font-bold shrink-0">
                    +{award.points_awarded} pts
                  </span>
                </div>
              ))}
            </div>
          )}
        </section>

        {/* Pull requests */}
        <section>
          <h2 className="text-sm font-semibold text-muted-foreground uppercase tracking-wide mb-3">
            Pull Requests
          </h2>
          {!prs?.length ? (
            <div className="text-center py-8 text-muted-foreground text-sm bg-muted/30 rounded-lg">
              No pull requests tracked yet.
            </div>
          ) : (
            <div className="space-y-2">
              {prs.map((pr) => (
                <div
                  key={pr.id}
                  className="bg-card border border-border rounded-lg p-4 flex items-start justify-between gap-3"
                >
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2 mb-1 flex-wrap">
                      <span
                        className={cn(
                          "px-2 py-0.5 text-xs rounded-full font-medium",
                          getPRStatusColor(pr.state, pr.is_merged)
                        )}
                      >
                        {pr.is_merged ? "Merged" : pr.state}
                      </span>
                      <span className="text-xs text-muted-foreground">#{pr.github_pr_number}</span>
                      {awards?.some((a) => a.pull_request_id === pr.id) && (
                        <span className="flex items-center gap-1 text-xs text-yellow-600 dark:text-yellow-400">
                          <Award className="w-3 h-3" />
                          Points awarded
                        </span>
                      )}
                    </div>
                    <p className="text-sm font-medium truncate">{pr.title}</p>
                    <p className="text-xs text-muted-foreground mt-0.5">
                      {pr.is_merged
                        ? `Merged ${formatDate(pr.merged_at)}`
                        : `Opened ${formatDate(pr.created_at)}`}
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
              ))}
            </div>
          )}
        </section>
      </div>
    </DashboardLayout>
  );
}
