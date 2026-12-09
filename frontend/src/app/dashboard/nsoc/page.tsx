"use client";

import { useQuery } from "@tanstack/react-query";
import { Zap, GitMerge, BookOpen, Award } from "lucide-react";
import { api } from "@/lib/api";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { MetricCard } from "@/components/dashboard/MetricCard";
import { ProgramPointsChart } from "@/components/dashboard/ProgramPointsChart";
import { DifficultyBadge } from "@/components/issues/DifficultyBadge";
import { formatDate } from "@/lib/utils";

export default function NSOCDashboard() {
  const { data: overview } = useQuery({
    queryKey: ["overview", "nsoc"],
    queryFn: () => api.contributions.getOverview("nsoc").then((r) => r.data),
  });

  const { data: points } = useQuery({
    queryKey: ["my-points", "nsoc"],
    queryFn: () => api.contributions.getPoints("nsoc").then((r) => r.data),
  });

  const { data: assignments } = useQuery({
    queryKey: ["my-assignments", "nsoc"],
    queryFn: () => api.contributions.getAssignments("nsoc").then((r) => r.data),
  });

  const { data: prs } = useQuery({
    queryKey: ["my-prs", "nsoc"],
    queryFn: () => api.contributions.getPullRequests(undefined, "nsoc").then((r) => r.data),
  });

  const { data: awards } = useQuery({
    queryKey: ["my-awards", "nsoc"],
    queryFn: () => api.contributions.getAwards("nsoc").then((r) => r.data),
  });

  const nsocPoints = points?.filter((p) => p.program_slug === "nsoc") ?? [];
  const nsocTotal = nsocPoints.reduce((sum, p) => sum + p.total_points, 0);
  const nsocMerged =
    overview?.pull_requests_merged ?? prs?.filter((pr) => pr.is_merged).length ?? 0;
  const nsocProjectsWorkedOn = overview?.projects_worked_on ?? 0;
  const nsocAwards = awards ?? [];

  return (
    <DashboardLayout>
      <div className="max-w-5xl mx-auto space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="p-2 bg-blue-500/10 rounded-lg">
              <Zap className="w-5 h-5 text-blue-500" />
            </div>
            <div>
              <h1 className="text-xl font-bold">NSOC Dashboard</h1>
              <p className="text-sm text-muted-foreground">
                Null Setters Open Source contributions
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2 text-xs">
            <span className="px-2 py-1 rounded-md bg-green-500/10 text-green-600 dark:text-green-400 font-medium">
              Level 1: 3 pts
            </span>
            <span className="px-2 py-1 rounded-md bg-yellow-500/10 text-yellow-600 dark:text-yellow-400 font-medium">
              Level 2: 5 pts
            </span>
            <span className="px-2 py-1 rounded-md bg-red-500/10 text-red-600 dark:text-red-400 font-medium">
              Level 3: 10 pts
            </span>
          </div>
        </div>

        {/* Metrics */}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
          <MetricCard
            title="NSOC Points"
            value={nsocTotal}
            subtitle="All years combined"
            icon={Award}
            iconColor="text-blue-500"
          />
          <MetricCard
            title="Assigned"
            value={assignments?.length ?? "—"}
            icon={BookOpen}
            iconColor="text-sky-500"
          />
          <MetricCard
            title="PRs Merged"
            value={nsocMerged}
            subtitle={`${prs?.length ?? 0} total PRs`}
            icon={GitMerge}
            iconColor="text-indigo-500"
          />
          <MetricCard
            title="Projects Worked On"
            value={nsocProjectsWorkedOn}
            subtitle="NSOC repositories"
            icon={Zap}
            iconColor="text-blue-400"
          />
        </div>

        {/* Points by year */}
        <div className="bg-card border border-border rounded-lg p-5">
          <h2 className="text-sm font-semibold mb-4">Points by Year</h2>
          <ProgramPointsChart data={points ?? []} programSlug="nsoc" />
        </div>

        {/* Year breakdown */}
        {nsocPoints.length > 0 && (
          <div className="bg-card border border-border rounded-lg divide-y divide-border">
            {nsocPoints.map((summary) => (
              <div key={summary.program_year} className="flex items-center justify-between p-4">
                <div>
                  <p className="text-sm font-medium">
                    {summary.year_label ?? summary.program_year}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {summary.contributions} contribution{summary.contributions !== 1 ? "s" : ""}
                  </p>
                </div>
                <span className="text-lg font-bold text-blue-500">{summary.total_points} pts</span>
              </div>
            ))}
          </div>
        )}

        {/* Recent awards */}
        {nsocAwards.length > 0 && (
          <div className="bg-card border border-border rounded-lg divide-y divide-border">
            <div className="px-4 py-3">
              <h2 className="text-sm font-semibold">Recent NSOC Point Awards</h2>
            </div>
            {nsocAwards.slice(0, 15).map((award) => (
              <div key={award.id} className="flex items-center justify-between p-4 gap-3">
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <DifficultyBadge level={award.difficulty_label} />
                    <span className="text-xs text-muted-foreground">
                      {formatDate(award.awarded_at)}
                    </span>
                  </div>
                  <p className="text-sm font-medium truncate mt-1">
                    {award.issue_title ?? `Issue #${award.issue_number ?? "—"}`}
                  </p>
                </div>
                <span className="text-sm font-bold text-blue-500 shrink-0">
                  +{award.points_awarded} pts
                </span>
              </div>
            ))}
          </div>
        )}
      </div>
    </DashboardLayout>
  );
}
