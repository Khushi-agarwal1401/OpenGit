"use client";

import { useQuery } from "@tanstack/react-query";
import { Star, GitMerge, BookOpen, Award } from "lucide-react";
import { api } from "@/lib/api";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { MetricCard } from "@/components/dashboard/MetricCard";
import { ProgramPointsChart } from "@/components/dashboard/ProgramPointsChart";

export default function WOCSDashboard() {
  const { data: overview } = useQuery({
    queryKey: ["overview", "wocs"],
    queryFn: () => api.contributions.getOverview("wocs").then((r) => r.data),
  });

  const { data: points } = useQuery({
    queryKey: ["my-points", "wocs"],
    queryFn: () => api.contributions.getPoints("wocs").then((r) => r.data),
  });

  const { data: assignments } = useQuery({
    queryKey: ["my-assignments", "wocs"],
    queryFn: () => api.contributions.getAssignments("wocs").then((r) => r.data),
  });

  const { data: prs } = useQuery({
    queryKey: ["my-prs", "wocs"],
    queryFn: () => api.contributions.getPullRequests(undefined, "wocs").then((r) => r.data),
  });

  const wocsPoints = points?.filter((p) => p.program_slug === "wocs") ?? [];
  const wocsTotal = wocsPoints.reduce((sum, p) => sum + p.total_points, 0);
  const wocsMerged =
    overview?.pull_requests_merged ?? prs?.filter((pr) => pr.is_merged).length ?? 0;
  const wocsProjectsWorkedOn = overview?.projects_worked_on ?? 0;

  return (
    <DashboardLayout>
      <div className="max-w-5xl mx-auto space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="p-2 bg-purple-500/10 rounded-lg">
              <Star className="w-5 h-5 text-purple-500" />
            </div>
            <div>
              <h1 className="text-xl font-bold">WOCS Dashboard</h1>
              <p className="text-sm text-muted-foreground">
                Winter of Code for Students contributions
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2 text-xs">
            <span className="px-2 py-1 rounded-md bg-green-500/10 text-green-600 dark:text-green-400 font-medium">
              Level 1: 2 pts
            </span>
            <span className="px-2 py-1 rounded-md bg-yellow-500/10 text-yellow-600 dark:text-yellow-400 font-medium">
              Level 2: 5 pts
            </span>
            <span className="px-2 py-1 rounded-md bg-red-500/10 text-red-600 dark:text-red-400 font-medium">
              Level 3: 11 pts
            </span>
          </div>
        </div>

        {/* Metrics */}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
          <MetricCard
            title="WOCS Points"
            value={wocsTotal}
            subtitle="All years combined"
            icon={Award}
            iconColor="text-purple-500"
          />
          <MetricCard
            title="Assigned"
            value={assignments?.length ?? "—"}
            icon={BookOpen}
            iconColor="text-violet-500"
          />
          <MetricCard
            title="PRs Merged"
            value={wocsMerged}
            subtitle={`${prs?.length ?? 0} total PRs`}
            icon={GitMerge}
            iconColor="text-purple-400"
          />
          <MetricCard
            title="Projects Worked On"
            value={wocsProjectsWorkedOn}
            subtitle="WOCS repositories"
            icon={Star}
            iconColor="text-purple-500"
          />
        </div>

        {/* Points chart */}
        <div className="bg-card border border-border rounded-lg p-5">
          <h2 className="text-sm font-semibold mb-4">Points by Year</h2>
          <ProgramPointsChart data={points ?? []} programSlug="wocs" />
        </div>

        {/* Year breakdown */}
        {wocsPoints.length > 0 && (
          <div className="bg-card border border-border rounded-lg divide-y divide-border">
            {wocsPoints.map((summary) => (
              <div key={summary.program_year} className="flex items-center justify-between p-4">
                <div>
                  <p className="text-sm font-medium">
                    {summary.year_label ?? summary.program_year}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {summary.contributions} contribution{summary.contributions !== 1 ? "s" : ""}
                  </p>
                </div>
                <span className="text-lg font-bold text-purple-500">{summary.total_points} pts</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </DashboardLayout>
  );
}
