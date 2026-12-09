"use client";

import { useQuery } from "@tanstack/react-query";
import {
  GitPullRequest,
  GitMerge,
  BookOpen,
  CheckCircle2,
  Trophy,
  Zap,
  Star,
  Inbox,
} from "lucide-react";
import { api } from "@/lib/api";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { MetricCard } from "@/components/dashboard/MetricCard";
import { ProgramPointsChart } from "@/components/dashboard/ProgramPointsChart";

export default function DashboardPage() {
  const { data: overview, isLoading } = useQuery({
    queryKey: ["overview"],
    queryFn: () => api.contributions.getOverview().then((r) => r.data),
  });

  const { data: programs } = useQuery({
    queryKey: ["programs"],
    queryFn: () => api.programs.list().then((r) => r.data),
  });

  const { data: setup } = useQuery({
    queryKey: ["setup-status"],
    queryFn: () => api.setup.getStatus().then((r) => r.data),
  });

  const nsocTotal =
    overview?.points_by_program
      .filter((p) => p.program_slug === "nsoc")
      .reduce((sum, p) => sum + p.total_points, 0) ?? 0;

  const wocsTotal =
    overview?.points_by_program
      .filter((p) => p.program_slug === "wocs")
      .reduce((sum, p) => sum + p.total_points, 0) ?? 0;

  return (
    <DashboardLayout>
      <div className="max-w-6xl mx-auto space-y-6">
        <div>
          <h1 className="text-xl font-bold">Overview</h1>
          <p className="text-sm text-muted-foreground">
            Your contribution summary across NSOC and WOCS
          </p>
        </div>

        {/* Metrics grid */}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
          <MetricCard
            title="Assigned Issues"
            value={isLoading ? "—" : overview?.assigned_issues ?? 0}
            icon={BookOpen}
            iconColor="text-blue-500"
          />
          <MetricCard
            title="PRs Opened"
            value={isLoading ? "—" : overview?.pull_requests_opened ?? 0}
            icon={GitPullRequest}
            iconColor="text-green-500"
          />
          <MetricCard
            title="PRs Merged"
            value={isLoading ? "—" : overview?.pull_requests_merged ?? 0}
            subtitle={
              overview
                ? `${overview.projects_worked_on ?? 0} project${(overview.projects_worked_on ?? 0) === 1 ? "" : "s"} worked on`
                : undefined
            }
            icon={GitMerge}
            iconColor="text-purple-500"
          />
          <MetricCard
            title="Total Points"
            value={isLoading ? "—" : overview?.total_points ?? 0}
            subtitle="Across all programs"
            icon={Trophy}
            iconColor="text-yellow-500"
          />
        </div>

        {/* Repository coverage and discovery */}
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <MetricCard
            title="NSOC Repositories"
            value={overview?.monitored_nsoc_repositories ?? 0}
            subtitle="Monitored"
            icon={Zap}
            iconColor="text-blue-500"
          />
          <MetricCard
            title="WOCS Repositories"
            value={overview?.monitored_wocs_repositories ?? 0}
            subtitle="Monitored"
            icon={Star}
            iconColor="text-purple-500"
          />
          <MetricCard
            title="Open Unassigned"
            value={overview?.open_unassigned_issues ?? 0}
            subtitle="Available issues"
            icon={Inbox}
            iconColor="text-emerald-500"
          />
        </div>

        {/* Program sections */}
        <div className="grid md:grid-cols-2 gap-4">
          {/* NSOC */}
          <div className="bg-card border border-border rounded-lg p-5">
            <div className="flex items-center gap-2 mb-4">
              <div className="p-1.5 bg-blue-500/10 rounded-md">
                <Zap className="w-4 h-4 text-blue-500" />
              </div>
              <h2 className="font-semibold">NSOC</h2>
              <span className="ml-auto text-2xl font-bold text-blue-500">{nsocTotal}</span>
              <span className="text-sm text-muted-foreground">pts</span>
            </div>
            <ProgramPointsChart
              data={overview?.points_by_program ?? []}
              programSlug="nsoc"
            />
          </div>

          {/* WOCS */}
          <div className="bg-card border border-border rounded-lg p-5">
            <div className="flex items-center gap-2 mb-4">
              <div className="p-1.5 bg-purple-500/10 rounded-md">
                <Star className="w-4 h-4 text-purple-500" />
              </div>
              <h2 className="font-semibold">WOCS</h2>
              <span className="ml-auto text-2xl font-bold text-purple-500">{wocsTotal}</span>
              <span className="text-sm text-muted-foreground">pts</span>
            </div>
            <ProgramPointsChart
              data={overview?.points_by_program ?? []}
              programSlug="wocs"
            />
          </div>
        </div>

        {/* Setup required notice */}
        {setup && !setup.ready_to_track && (
          <div className="border border-amber-500/30 bg-amber-500/5 rounded-lg p-4 text-sm">
            <p className="font-medium text-amber-600 dark:text-amber-400 mb-2">
              Setup required
            </p>
            <p className="text-muted-foreground mb-3">
              Contribution tracking is not fully configured yet. An administrator
              needs to complete the following:
            </p>
            <ul className="list-disc list-inside space-y-1 text-muted-foreground">
              {setup.missing_steps.map((step) => (
                <li key={step}>{step}</li>
              ))}
            </ul>
          </div>
        )}
        {!setup && programs && programs.length === 0 && (
          <div className="border border-amber-500/30 bg-amber-500/5 rounded-lg p-4 text-sm">
            <p className="font-medium text-amber-600 dark:text-amber-400 mb-1">Setup required</p>
            <p className="text-muted-foreground">
              No programs are configured yet. An administrator needs to set up program years, 
              repositories, and scoring rules before contributions can be tracked.
            </p>
          </div>
        )}
      </div>
    </DashboardLayout>
  );
}
