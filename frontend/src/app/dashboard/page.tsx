"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  GitPullRequest,
  GitMerge,
  BookOpen,
  Trophy,
  Zap,
  Star,
  Inbox,
  Layers,
  Plus,
  ExternalLink,
} from "lucide-react";
import { api } from "@/lib/api";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { MetricCard } from "@/components/dashboard/MetricCard";
import { ProgramPointsChart } from "@/components/dashboard/ProgramPointsChart";
import { AddProgramModal } from "@/components/programs/AddProgramModal";

export default function DashboardPage() {
  const [modalOpen, setModalOpen] = useState(false);
  const [modalTab, setModalTab] = useState<"pick" | "add">("pick");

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

  const enrolledPrograms = programs?.filter((p) => p.is_enrolled) ?? [];
  const visiblePrograms =
    enrolledPrograms.length > 0 ? enrolledPrograms : programs ?? [];

  useEffect(() => {
    if (
      typeof window !== "undefined" &&
      programs &&
      programs.length > 0 &&
      enrolledPrograms.length === 0 &&
      !sessionStorage.getItem("opengit_program_picker_seen")
    ) {
      sessionStorage.setItem("opengit_program_picker_seen", "1");
      setModalTab("pick");
      setModalOpen(true);
    }
  }, [programs, enrolledPrograms.length]);

  const totalMonitoredRepos = Object.values(
    overview?.monitored_repositories ?? {}
  ).reduce((sum, count) => sum + count, 0);

  return (
    <DashboardLayout>
      <div className="max-w-6xl mx-auto space-y-6">
        <div className="flex items-start justify-between gap-4 flex-wrap">
          <div>
            <h1 className="text-xl font-bold">Overview</h1>
            <p className="text-sm text-muted-foreground">
              Your contribution summary across all joined open-source programs
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => {
                setModalTab("pick");
                setModalOpen(true);
              }}
              className="px-3 py-1.5 text-xs font-medium border border-border rounded-md hover:bg-muted"
            >
              Pick Programs
            </button>
            <button
              type="button"
              onClick={() => {
                setModalTab("add");
                setModalOpen(true);
              }}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium bg-primary text-primary-foreground rounded-md hover:bg-primary/90"
            >
              <Plus className="w-3.5 h-3.5" />
              Add My Program
            </button>
          </div>
        </div>

        {/* First-time program selection prompt */}
        {programs && programs.length > 0 && enrolledPrograms.length === 0 && (
          <div className="border border-primary/25 bg-primary/5 rounded-lg p-4 flex items-center justify-between gap-4 flex-wrap text-sm">
            <div>
              <p className="font-medium text-foreground">
                Pick the programs you are joining
              </p>
              <p className="text-xs text-muted-foreground mt-0.5">
                Choose your programs now so your dashboard shows them right away—even before your first pull request.
              </p>
            </div>
            <button
              type="button"
              onClick={() => {
                setModalTab("pick");
                setModalOpen(true);
              }}
              className="px-3 py-1.5 text-xs font-medium bg-primary text-primary-foreground rounded-md hover:bg-primary/90"
            >
              Choose Programs
            </button>
          </div>
        )}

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
                ? `${overview.projects_worked_on ?? 0} project${
                    (overview.projects_worked_on ?? 0) === 1 ? "" : "s"
                  } worked on`
                : undefined
            }
            icon={GitMerge}
            iconColor="text-purple-500"
          />
          <MetricCard
            title="Total Points"
            value={isLoading ? "—" : overview?.total_points ?? 0}
            subtitle="Across tracked programs"
            icon={Trophy}
            iconColor="text-yellow-500"
          />
        </div>

        {/* Dynamic Repository Coverage */}
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <MetricCard
            title="Active Programs"
            value={visiblePrograms.length}
            subtitle={
              enrolledPrograms.length > 0 ? "Joined by you" : "Available programs"
            }
            icon={Layers}
            iconColor="text-indigo-500"
          />
          <MetricCard
            title="Monitored Repositories"
            value={totalMonitoredRepos}
            subtitle="Verified across programs"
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

        {/* Dynamic Program Cards */}
        <div className="grid md:grid-cols-2 gap-4">
          {visiblePrograms.map((prog) => {
            const breakdown = overview?.programs_breakdown?.find(
              (b) => b.slug === prog.slug
            );
            const progTotal =
              breakdown?.total_points ??
              overview?.points_by_program
                .filter((p) => p.program_slug === prog.slug)
                .reduce((sum, p) => sum + p.total_points, 0) ??
              0;
            const Icon =
              prog.slug === "nsoc" ? Zap : prog.slug === "wocs" ? Star : Layers;

            return (
              <div
                key={prog.id}
                className="bg-card border border-border rounded-lg p-5 space-y-3"
              >
                <div className="flex items-center gap-2">
                  <div className="p-1.5 bg-primary/10 rounded-md">
                    <Icon className="w-4 h-4 text-primary" />
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <Link
                        href={`/dashboard/${prog.slug}`}
                        className="font-semibold hover:underline truncate"
                      >
                        {prog.name}
                      </Link>
                      {prog.verification_status === "unverified" && (
                        <span className="px-1.5 py-0.5 text-[10px] rounded bg-amber-500/15 text-amber-700 dark:text-amber-300">
                          Unverified
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-muted-foreground">
                      {breakdown?.monitored_repositories ?? 0} repos ·{" "}
                      {breakdown?.pull_requests_merged ?? 0} PRs merged
                    </p>
                  </div>
                  <span className="ml-auto text-2xl font-bold text-primary">
                    {progTotal}
                  </span>
                  <span className="text-sm text-muted-foreground">pts</span>
                </div>

                <ProgramPointsChart
                  data={overview?.points_by_program ?? []}
                  programSlug={prog.slug}
                />

                {prog.official_leaderboard_url && (
                  <div className="pt-1 text-right">
                    <a
                      href={prog.official_leaderboard_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
                    >
                      Official Leaderboard
                      <ExternalLink className="w-3 h-3" />
                    </a>
                  </div>
                )}
              </div>
            );
          })}
        </div>

        {/* Setup required notice */}
        {setup && !setup.ready_to_track && (
          <div className="border border-amber-500/30 bg-amber-500/5 rounded-lg p-4 text-sm">
            <p className="font-medium text-amber-600 dark:text-amber-400 mb-2">
              Setup required
            </p>
            <p className="text-muted-foreground mb-3">
              Contribution tracking is not fully configured yet. Complete the following:
            </p>
            <ul className="list-disc list-inside space-y-1 text-muted-foreground">
              {setup.missing_steps.map((step) => (
                <li key={step}>{step}</li>
              ))}
            </ul>
          </div>
        )}
      </div>

      <AddProgramModal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        initialTab={modalTab}
      />
    </DashboardLayout>
  );
}
