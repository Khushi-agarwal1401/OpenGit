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
  const { data: points } = useQuery({
    queryKey: ["my-points"],
    queryFn: () => api.contributions.getPoints().then((r) => r.data),
  });

  const { data: assignments } = useQuery({
    queryKey: ["my-assignments"],
    queryFn: () => api.contributions.getAssignments().then((r) => r.data),
  });

  const { data: prs } = useQuery({
    queryKey: ["my-prs"],
    queryFn: () => api.contributions.getPullRequests().then((r) => r.data),
  });

  const { data: awards } = useQuery({
    queryKey: ["my-awards"],
    queryFn: () => api.contributions.getAwards().then((r) => r.data),
  });

  const nsocPoints = points?.filter((p) => p.program_slug === "nsoc") ?? [];
  const nsocTotal = nsocPoints.reduce((sum, p) => sum + p.total_points, 0);
  const nsocMerged = prs?.filter((pr) => pr.is_merged).length ?? 0;
  const nsocAwards = awards?.filter((a) => {
    // We don't have program slug directly on award in this response — show all for now
    return true;
  }) ?? [];

  return (
    <DashboardLayout>
      <div className="max-w-5xl mx-auto space-y-6">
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
            icon={GitMerge}
            iconColor="text-indigo-500"
          />
          <MetricCard
            title="Contributions"
            value={nsocPoints.reduce((s, p) => s + p.contributions, 0)}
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
      </div>
    </DashboardLayout>
  );
}
