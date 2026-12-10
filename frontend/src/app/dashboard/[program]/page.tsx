"use client";

import { useParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import {
  Zap,
  Star,
  Layers,
  Trophy,
  GitPullRequest,
  BookOpen,
  GitMerge,
  ExternalLink,
} from "lucide-react";
import { api } from "@/lib/api";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { MetricCard } from "@/components/dashboard/MetricCard";
import { ProgramPointsChart } from "@/components/dashboard/ProgramPointsChart";
import { formatDate } from "@/lib/utils";

export default function DynamicProgramDashboardPage() {
  const params = useParams<{ program: string }>();
  const programSlug = String(params?.program ?? "").toLowerCase();

  const { data: programs } = useQuery({
    queryKey: ["programs"],
    queryFn: () => api.programs.list().then((r) => r.data),
  });

  const programInfo = programs?.find(
    (p) => p.slug.toLowerCase() === programSlug
  );

  const { data: overview } = useQuery({
    queryKey: ["overview", programSlug],
    queryFn: () => api.contributions.getOverview(programSlug).then((r) => r.data),
    enabled: Boolean(programSlug),
  });

  const { data: points } = useQuery({
    queryKey: ["my-points", programSlug],
    queryFn: () => api.contributions.getPoints(programSlug).then((r) => r.data),
    enabled: Boolean(programSlug),
  });

  const { data: assignments } = useQuery({
    queryKey: ["my-assignments", programSlug],
    queryFn: () => api.contributions.getAssignments(programSlug).then((r) => r.data),
    enabled: Boolean(programSlug),
  });

  const { data: prs } = useQuery({
    queryKey: ["my-prs", programSlug],
    queryFn: () =>
      api.contributions.getPullRequests(undefined, programSlug).then((r) => r.data),
    enabled: Boolean(programSlug),
  });

  const { data: awards } = useQuery({
    queryKey: ["my-awards", programSlug],
    queryFn: () => api.contributions.getAwards(programSlug).then((r) => r.data),
    enabled: Boolean(programSlug),
  });

  const progPoints =
    points?.filter((p) => p.program_slug.toLowerCase() === programSlug) ?? [];
  const totalPoints = progPoints.reduce((sum, p) => sum + p.total_points, 0);
  const mergedCount =
    overview?.pull_requests_merged ??
    (prs?.filter((pr) => pr.is_merged).length ?? 0);
  const projectsWorkedOn = overview?.projects_worked_on ?? 0;
  const awardList = awards ?? [];

  const Icon =
    programSlug === "nsoc" ? Zap : programSlug === "wocs" ? Star : Layers;
  const displayName = programInfo?.name ?? programSlug.toUpperCase();

  return (
    <DashboardLayout>
      <div className="max-w-5xl mx-auto space-y-6">
        <div className="flex items-start justify-between gap-4 flex-wrap">
          <div className="flex items-center gap-3">
            <div className="p-2 bg-primary/10 rounded-lg">
              <Icon className="w-5 h-5 text-primary" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="text-xl font-bold">{displayName} Dashboard</h1>
                {programInfo?.verification_status === "unverified" && (
                  <span className="px-2 py-0.5 text-xs rounded-full bg-amber-500/15 text-amber-700 dark:text-amber-300">
                    Unverified
                  </span>
                )}
              </div>
              <p className="text-sm text-muted-foreground">
                {programInfo?.description ??
                  `Your ${displayName} contributions and points (tracked from GitHub)`}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-3 text-xs">
            {programInfo?.website_url && (
              <a
                href={programInfo.website_url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 text-muted-foreground hover:text-foreground"
              >
                Official Site <ExternalLink className="w-3 h-3" />
              </a>
            )}
            {programInfo?.rules_url && (
              <a
                href={programInfo.rules_url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 text-muted-foreground hover:text-foreground"
              >
                Official Rules <ExternalLink className="w-3 h-3" />
              </a>
            )}
            {programInfo?.official_leaderboard_url && (
              <a
                href={programInfo.official_leaderboard_url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 text-primary hover:underline"
              >
                Official Leaderboard <ExternalLink className="w-3 h-3" />
              </a>
            )}
          </div>
        </div>

        {/* Summary cards */}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
          <MetricCard
            title={`${displayName} Points`}
            value={totalPoints}
            icon={Trophy}
            iconColor="text-yellow-500"
          />
          <MetricCard
            title="Assigned Issues"
            value={assignments?.length ?? 0}
            icon={BookOpen}
            iconColor="text-blue-500"
          />
          <MetricCard
            title="PRs Merged"
            value={mergedCount}
            subtitle={`${prs?.length ?? 0} total PRs`}
            icon={GitPullRequest}
            iconColor="text-green-500"
          />
          <MetricCard
            title="Projects Worked On"
            value={projectsWorkedOn}
            subtitle={`${displayName} repositories`}
            icon={GitMerge}
            iconColor="text-purple-500"
          />
        </div>

        {/* Dates, Phases & Limits extracted from rules */}
        {((programInfo?.rules_metadata?.dates_or_phases?.length ?? 0) > 0 ||
          (programInfo?.rules_metadata?.limits?.length ?? 0) > 0) && (
          <div className="grid sm:grid-cols-2 gap-4 text-xs">
            {(programInfo?.rules_metadata?.dates_or_phases?.length ?? 0) > 0 && (
              <div className="bg-card border border-border rounded-lg p-4 space-y-1.5">
                <h2 className="font-semibold text-sm">Dates &amp; Phases</h2>
                <ul className="space-y-1 text-muted-foreground">
                  {programInfo!.rules_metadata!.dates_or_phases!.map((d, i) => (
                    <li key={i}>• {d}</li>
                  ))}
                </ul>
              </div>
            )}
            {(programInfo?.rules_metadata?.limits?.length ?? 0) > 0 && (
              <div className="bg-card border border-border rounded-lg p-4 space-y-1.5">
                <h2 className="font-semibold text-sm">Program Limits</h2>
                <ul className="space-y-1 text-muted-foreground">
                  {programInfo!.rules_metadata!.limits!.map((l, i) => (
                    <li key={i}>• {l}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        {/* Points chart */}
        <div className="bg-card border border-border rounded-lg p-5">
          <h2 className="text-sm font-semibold mb-4">Points by Program Year</h2>
          <ProgramPointsChart data={points ?? []} programSlug={programSlug} />
        </div>

        {/* Year breakdown */}
        {progPoints.length > 0 && (
          <div className="grid sm:grid-cols-2 gap-4">
            {progPoints.map((summary) => (
              <div
                key={summary.program_year}
                className="bg-card border border-border rounded-lg p-4 flex items-center justify-between"
              >
                <div>
                  <p className="font-semibold">
                    {summary.year_label ?? summary.program_year}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {summary.contributions} merged contributions
                  </p>
                </div>
                <span className="text-2xl font-bold text-primary">
                  {summary.total_points} pts
                </span>
              </div>
            ))}
          </div>
        )}

        {/* Recent Point Awards */}
        {awardList.length > 0 && (
          <div className="bg-card border border-border rounded-lg overflow-hidden">
            <div className="px-5 py-3 border-b border-border">
              <h2 className="text-sm font-semibold">
                Recent {displayName} Point Awards
              </h2>
            </div>
            <div className="divide-y divide-border">
              {awardList.slice(0, 15).map((award) => (
                <div
                  key={award.id}
                  className="px-5 py-3 flex items-center justify-between gap-4 text-sm"
                >
                  <div className="min-w-0">
                    <p className="font-medium truncate">
                      {award.issue_title ?? `Issue #${award.issue_number}`}
                    </p>
                    <p className="text-xs text-muted-foreground">
                      {award.difficulty_label} · PR #{award.pull_request_number ?? "—"} ·{" "}
                      {formatDate(award.awarded_at)}
                    </p>
                  </div>
                  <div className="flex items-center gap-3 shrink-0">
                    <span className="font-bold text-primary">
                      +{award.points_awarded} pts
                    </span>
                    {award.github_url && (
                      <a
                        href={award.github_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="text-muted-foreground hover:text-foreground"
                      >
                        <ExternalLink className="w-3.5 h-3.5" />
                      </a>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </DashboardLayout>
  );
}
