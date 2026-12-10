"use client";

import { useId, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  ExternalLink,
  FolderGit2,
  GitBranch,
  Loader2,
  Plus,
  RefreshCw,
  Search,
  ShieldAlert,
  UserCheck,
  XCircle,
} from "lucide-react";
import { api, type Project, type SyncRun } from "@/lib/api";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { AddProgramModal } from "@/components/programs/AddProgramModal";
import { formatDate, formatRelativeDate, cn } from "@/lib/utils";

const VERIFICATION_LABELS: Record<
  string,
  { label: string; className: string; icon: "ok" | "warn" | "err" }
> = {
  verified: {
    label: "Verified GitHub Repo",
    className: "bg-green-500/10 text-green-700 dark:text-green-400 border-green-500/20",
    icon: "ok",
  },
  flagged_change: {
    label: "Flagged Repo Change",
    className: "bg-amber-500/15 text-amber-700 dark:text-amber-300 border-amber-500/30",
    icon: "warn",
  },
  issues_disabled: {
    label: "Issues Disabled",
    className: "bg-amber-500/10 text-amber-700 dark:text-amber-400 border-amber-500/20",
    icon: "warn",
  },
  inaccessible: {
    label: "Repo Inaccessible",
    className: "bg-destructive/10 text-destructive border-destructive/20",
    icon: "err",
  },
  archived: {
    label: "Archived Repo",
    className: "bg-muted text-muted-foreground border-border",
    icon: "warn",
  },
  missing_repo: {
    label: "No GitHub URL",
    className: "bg-muted text-muted-foreground border-border",
    icon: "warn",
  },
  pending: {
    label: "Pending Verification",
    className: "bg-muted text-muted-foreground border-border",
    icon: "warn",
  },
};

export default function ProjectsPage() {
  const [programSlug, setProgramSlug] = useState<string>("");
  const [search, setSearch] = useState("");
  const [technology, setTechnology] = useState("");
  const [verificationStatus, setVerificationStatus] = useState("");
  const [includeInactive, setIncludeInactive] = useState(false);
  const [page, setPage] = useState(1);
  const [syncError, setSyncError] = useState<string | null>(null);
  const [addModalOpen, setAddModalOpen] = useState(false);

  const searchId = useId();
  const techId = useId();
  const statusId = useId();
  const inactiveId = useId();
  const queryClient = useQueryClient();

  const { data: profile } = useQuery({
    queryKey: ["me"],
    queryFn: () => api.auth.getMe().then((r) => r.data),
  });

  const { data: programs } = useQuery({
    queryKey: ["programs"],
    queryFn: () => api.programs.list().then((r) => r.data),
  });

  const { data: directory, isLoading } = useQuery({
    queryKey: [
      "projects",
      programSlug,
      search,
      technology,
      verificationStatus,
      includeInactive,
      page,
    ],
    queryFn: () =>
      api.projects
        .list({
          program_slug: programSlug || undefined,
          search: search || undefined,
          technology: technology || undefined,
          verification_status: verificationStatus || undefined,
          include_inactive: includeInactive,
          page,
          per_page: 24,
        })
        .then((r) => r.data),
  });

  const { data: syncRuns } = useQuery({
    queryKey: ["sync-runs", programSlug],
    queryFn: () =>
      api.projects.listSyncRuns(programSlug || undefined).then((r) => r.data),
  });

  const { mutate: triggerSync, isPending: isSyncing } = useMutation({
    mutationFn: () =>
      api.projects.syncNow({
        program_slug: programSlug || undefined,
        enqueue_issue_sync: true,
      }),
    onSuccess: (response) => {
      const failed = response.data.filter((r) => r.status === "failed");
      if (failed.length > 0) {
        setSyncError(
          failed.map((r) => `${r.program_slug.toUpperCase()}: ${r.error_message}`).join(" | ")
        );
      } else {
        setSyncError(null);
      }
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      queryClient.invalidateQueries({ queryKey: ["sync-runs"] });
      queryClient.invalidateQueries({ queryKey: ["issues"] });
      queryClient.invalidateQueries({ queryKey: ["overview"] });
      queryClient.invalidateQueries({ queryKey: ["setup-status"] });
    },
    onError: (err: any) => {
      setSyncError(err.response?.data?.detail ?? "Synchronization failed");
    },
  });

  const { mutate: resolveChange } = useMutation({
    mutationFn: ({
      projectId,
      action,
    }: {
      projectId: string;
      action: "keep_existing" | "accept_new";
    }) => api.projects.resolveRepoChange(projectId, action),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      queryClient.invalidateQueries({ queryKey: ["issues"] });
    },
  });

  const totalPages = directory ? Math.max(1, Math.ceil(directory.total / directory.per_page)) : 1;
  const recentErrors = (syncRuns ?? []).filter(
    (run) => run.status === "failed" || Boolean(run.error_message)
  );

  return (
    <DashboardLayout>
      <div className="max-w-6xl mx-auto space-y-6">
        {/* Header + Sync Now */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="flex items-start gap-3">
            <div className="p-2 bg-primary/10 rounded-lg shrink-0">
              <FolderGit2 className="w-5 h-5 text-primary" aria-hidden="true" />
            </div>
            <div>
              <h1 className="text-xl font-bold">Official Projects Directory</h1>
              <p className="text-sm text-muted-foreground">
                Automatically discovered from program websites and verified via GitHub
              </p>
              <p className="text-xs text-muted-foreground mt-1 flex items-center gap-1.5">
                <Clock className="w-3.5 h-3.5" aria-hidden="true" />
                Last synchronized:{" "}
                {directory?.last_synced_at
                  ? `${formatDate(directory.last_synced_at)} (${formatRelativeDate(directory.last_synced_at)})`
                  : "Not synchronized yet"}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={() => setAddModalOpen(true)}
              className="inline-flex items-center gap-1.5 px-3 py-2 border border-border rounded-md text-sm font-medium hover:bg-muted transition-colors"
            >
              <Plus className="w-4 h-4" aria-hidden="true" />
              Add My Program
            </button>

            {profile?.is_admin && (
              <button
                type="button"
                onClick={() => triggerSync()}
                disabled={isSyncing}
                className="inline-flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-md text-sm font-medium hover:bg-primary/90 disabled:opacity-50 transition-colors shrink-0"
              >
                {isSyncing ? (
                  <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />
                ) : (
                  <RefreshCw className="w-4 h-4" aria-hidden="true" />
                )}
                {isSyncing
                  ? "Synchronizing…"
                  : programSlug
                  ? `Sync ${programSlug.toUpperCase()} Now`
                  : "Sync Now"}
              </button>
            )}
          </div>
        </div>

        {/* Sync Errors */}
        {(syncError || recentErrors.length > 0) && (
          <div
            role="alert"
            className="border border-destructive/30 bg-destructive/10 rounded-lg p-4 text-sm space-y-1.5"
          >
            <div className="flex items-center gap-2 font-medium text-destructive">
              <AlertTriangle className="w-4 h-4 shrink-0" aria-hidden="true" />
              Synchronization errors detected
            </div>
            {syncError && <p className="text-xs text-foreground">{syncError}</p>}
            {recentErrors.slice(0, 3).map((run) => (
              <p key={run.id} className="text-xs text-muted-foreground">
                [{run.program_slug.toUpperCase()} · {formatRelativeDate(run.started_at)}]{" "}
                {run.error_message}
              </p>
            ))}
          </div>
        )}

        {/* Recent Sync Run Summary */}
        {syncRuns && syncRuns.length > 0 && (
          <section className="bg-card border border-border rounded-lg p-4">
            <h2 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground mb-3">
              Recent Synchronization Runs
            </h2>
            <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-3">
              {syncRuns.slice(0, 3).map((run: SyncRun) => (
                <div
                  key={run.id}
                  className="border border-border rounded-md p-3 text-xs space-y-1 bg-muted/20"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold uppercase">
                      {run.program_slug} ({run.trigger_type.replace("_", " ")})
                    </span>
                    <span
                      className={cn(
                        "px-1.5 py-0.5 rounded font-medium",
                        run.status === "completed"
                          ? "bg-green-500/10 text-green-700 dark:text-green-400"
                          : run.status === "failed"
                          ? "bg-destructive/10 text-destructive"
                          : "bg-amber-500/10 text-amber-600"
                      )}
                    >
                      {run.status}
                    </span>
                  </div>
                  <p className="text-muted-foreground">
                    Discovered {run.projects_discovered} · Verified {run.repos_verified} · Added{" "}
                    {run.projects_added} · Updated {run.projects_updated}
                    {run.projects_deactivated > 0
                      ? ` · Inactive ${run.projects_deactivated}`
                      : ""}
                    {run.repos_flagged_change > 0
                      ? ` · Flagged ${run.repos_flagged_change}`
                      : ""}
                  </p>
                  <p className="text-[11px] text-muted-foreground">
                    {formatDate(run.completed_at ?? run.started_at)}
                  </p>
                </div>
              ))}
            </div>
          </section>
        )}

        {/* Filters */}
        <search className="bg-card border border-border rounded-lg p-4 space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            {[
              { value: "", label: "All Programs" },
              ...(programs ?? []).map((p) => ({
                value: p.slug,
                label:
                  p.verification_status === "unverified"
                    ? `${p.name} (Unverified)`
                    : p.name,
              })),
            ].map((opt) => (
              <button
                key={opt.value || "all"}
                type="button"
                aria-pressed={programSlug === opt.value}
                onClick={() => {
                  setProgramSlug(opt.value);
                  setPage(1);
                }}
                className={cn(
                  "px-3 py-1.5 rounded-md text-xs font-medium border transition-colors",
                  programSlug === opt.value
                    ? "bg-primary text-primary-foreground border-primary"
                    : "bg-background border-border text-muted-foreground hover:text-foreground"
                )}
              >
                {opt.label}
              </button>
            ))}

            <span className="ml-auto text-xs text-muted-foreground" aria-live="polite">
              {directory ? `${directory.total} project${directory.total === 1 ? "" : "s"}` : ""}
            </span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
            <div className="relative">
              <label htmlFor={searchId} className="sr-only">
                Search projects
              </label>
              <Search
                className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground"
                aria-hidden="true"
              />
              <input
                id={searchId}
                type="search"
                placeholder="Search name, description, admin…"
                value={search}
                onChange={(e) => {
                  setSearch(e.target.value);
                  setPage(1);
                }}
                className="w-full pl-9 pr-3 py-2 bg-background border border-border rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-ring"
              />
            </div>

            <div>
              <label htmlFor={techId} className="sr-only">
                Filter by technology
              </label>
              <select
                id={techId}
                value={technology}
                onChange={(e) => {
                  setTechnology(e.target.value);
                  setPage(1);
                }}
                className="w-full bg-background border border-border rounded-md px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
              >
                <option value="">All technologies</option>
                {(directory?.available_technologies ?? []).map((tech) => (
                  <option key={tech} value={tech}>
                    {tech}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor={statusId} className="sr-only">
                Filter by verification status
              </label>
              <select
                id={statusId}
                value={verificationStatus}
                onChange={(e) => {
                  setVerificationStatus(e.target.value);
                  setPage(1);
                }}
                className="w-full bg-background border border-border rounded-md px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
              >
                <option value="">All verification statuses</option>
                <option value="verified">Verified</option>
                <option value="flagged_change">Flagged repo change</option>
                <option value="issues_disabled">Issues disabled</option>
                <option value="inaccessible">Inaccessible</option>
                <option value="missing_repo">No GitHub URL</option>
              </select>
            </div>

            <div className="flex items-center gap-2 px-1">
              <input
                id={inactiveId}
                type="checkbox"
                checked={includeInactive}
                onChange={(e) => {
                  setIncludeInactive(e.target.checked);
                  setPage(1);
                }}
                className="rounded border-border"
              />
              <label htmlFor={inactiveId} className="text-sm cursor-pointer">
                Show inactive projects
              </label>
            </div>
          </div>
        </search>

        {/* Project Cards */}
        {isLoading ? (
          <div className="grid md:grid-cols-2 gap-4">
            {[...Array(6)].map((_, i) => (
              <div key={i} className="h-48 bg-muted animate-pulse rounded-lg" />
            ))}
          </div>
        ) : !directory?.items.length ? (
          <div className="text-center py-12 text-muted-foreground bg-card border border-border rounded-lg">
            <FolderGit2 className="w-8 h-8 mx-auto mb-3 opacity-30" aria-hidden="true" />
            <p className="font-medium">No discovered projects match these filters</p>
            <p className="text-xs mt-1">
              {profile?.is_admin
                ? "Click Sync Now to discover projects from the official NSOC and WOCS directories."
                : "Ask an administrator to run an official website sync or broaden your filters."}
            </p>
          </div>
        ) : (
          <div className="grid md:grid-cols-2 gap-4">
            {directory.items.map((project) => (
              <ProjectCard
                key={project.id}
                project={project}
                isAdmin={Boolean(profile?.is_admin)}
                onResolveChange={(action) =>
                  resolveChange({ projectId: project.id, action })
                }
              />
            ))}
          </div>
        )}

        {/* Pagination */}
        {totalPages > 1 && (
          <nav
            aria-label="Projects pagination"
            className="flex items-center justify-between pt-2"
          >
            <p className="text-xs text-muted-foreground">
              Page {page} of {totalPages}
            </p>
            <div className="flex gap-2">
              <button
                type="button"
                disabled={page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="px-3 py-1.5 text-xs border border-border rounded-md hover:bg-muted disabled:opacity-50"
              >
                Previous
              </button>
              <button
                type="button"
                disabled={page >= totalPages}
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                className="px-3 py-1.5 text-xs border border-border rounded-md hover:bg-muted disabled:opacity-50"
              >
                Next
              </button>
            </div>
          </nav>
        )}
      </div>

      <AddProgramModal
        open={addModalOpen}
        onClose={() => setAddModalOpen(false)}
        initialTab="add"
      />
    </DashboardLayout>
  );
}

function ProjectCard({
  project,
  isAdmin,
  onResolveChange,
}: {
  project: Project;
  isAdmin: boolean;
  onResolveChange: (action: "keep_existing" | "accept_new") => void;
}) {
  const statusInfo =
    VERIFICATION_LABELS[project.verification_status] ?? VERIFICATION_LABELS.pending;
  const repoHref =
    project.verified_repository?.github_url ?? project.discovered_github_url;

  return (
    <article className="bg-card border border-border rounded-lg p-5 flex flex-col gap-3">
      {/* Top badges */}
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <div className="flex items-center gap-2 flex-wrap">
          <span
            className={cn(
              "px-2 py-0.5 text-xs font-semibold uppercase rounded-full",
              project.program_slug === "nsoc"
                ? "bg-blue-500/10 text-blue-600 dark:text-blue-400"
                : "bg-purple-500/10 text-purple-600 dark:text-purple-400"
            )}
          >
            {project.program_slug ?? "Program"}
            {project.program_year ? ` ${project.program_year}` : ""}
          </span>
          {!project.is_active && (
            <span className="px-2 py-0.5 text-xs rounded-full bg-muted text-muted-foreground">
              Inactive
            </span>
          )}
          {project.difficulty && (
            <span className="px-2 py-0.5 text-xs rounded-full bg-secondary text-secondary-foreground">
              {project.difficulty}
            </span>
          )}
        </div>

        <span
          className={cn(
            "inline-flex items-center gap-1 px-2 py-0.5 text-xs font-medium rounded-full border",
            statusInfo.className
          )}
        >
          {statusInfo.icon === "ok" && (
            <CheckCircle2 className="w-3 h-3" aria-hidden="true" />
          )}
          {statusInfo.icon === "warn" && (
            <ShieldAlert className="w-3 h-3" aria-hidden="true" />
          )}
          {statusInfo.icon === "err" && (
            <XCircle className="w-3 h-3" aria-hidden="true" />
          )}
          {statusInfo.label}
        </span>
      </div>

      {/* Title & Description */}
      <div>
        <h2 className="font-semibold text-base leading-snug">{project.name}</h2>
        {project.description && (
          <p className="text-sm text-muted-foreground mt-1 line-clamp-3">
            {project.description}
          </p>
        )}
      </div>

      {/* Technologies */}
      {project.technologies.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {project.technologies.map((tech) => (
            <span
              key={tech}
              className="px-2 py-0.5 text-xs bg-secondary text-secondary-foreground rounded-md"
            >
              {tech}
            </span>
          ))}
        </div>
      )}

      {/* Administrator / Mentors */}
      {(project.admin_name || project.admin_github || project.mentors.length > 0) && (
        <div className="text-xs text-muted-foreground flex items-center gap-1.5 flex-wrap">
          <UserCheck className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
          <span className="font-medium text-foreground">Project Admin / Mentors:</span>
          {project.mentors.length > 0 ? (
            project.mentors.map((m, idx) => (
              <span key={`${m.name}-${idx}`}>
                {idx > 0 ? ", " : ""}
                {m.name}
                {m.github ? ` (@${m.github})` : ""}
              </span>
            ))
          ) : (
            <span>
              {project.admin_name ?? ""}
              {project.admin_github ? ` (@${project.admin_github})` : ""}
            </span>
          )}
        </div>
      )}

      {/* Verified Repository vs Website-Discovered distinction */}
      {project.verified_repository ? (
        <div className="rounded-md bg-muted/40 border border-border px-3 py-2 text-xs space-y-1">
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <span className="font-mono font-medium text-foreground flex items-center gap-1.5">
              <GitBranch className="w-3.5 h-3.5 text-primary" aria-hidden="true" />
              {project.verified_repository.full_name}
            </span>
            <span className="text-muted-foreground">
              {[
                project.verified_repository.language,
                project.verified_repository.default_branch
                  ? `branch: ${project.verified_repository.default_branch}`
                  : null,
                project.verified_repository.visibility,
              ]
                .filter(Boolean)
                .join(" · ")}
            </span>
          </div>
        </div>
      ) : project.verification_error ? (
        <p className="text-xs text-amber-700 dark:text-amber-300 bg-amber-500/10 border border-amber-500/20 rounded-md px-3 py-2">
          {project.verification_error}
        </p>
      ) : null}

      {/* Admin review controls for flagged repo URL changes */}
      {project.verification_status === "flagged_change" && isAdmin && (
        <div className="flex flex-wrap gap-2 pt-1">
          <button
            type="button"
            onClick={() => onResolveChange("keep_existing")}
            className="px-2.5 py-1 text-xs border border-border rounded-md hover:bg-muted"
          >
            Keep Existing Repo
          </button>
          <button
            type="button"
            onClick={() => onResolveChange("accept_new")}
            className="px-2.5 py-1 text-xs bg-amber-600 text-white rounded-md hover:bg-amber-700"
          >
            Accept &amp; Verify New Repo
          </button>
        </div>
      )}

      {/* Footer links & timestamp */}
      <div className="mt-auto pt-3 border-t border-border flex items-center justify-between gap-2 flex-wrap text-xs">
        <span className="text-muted-foreground">
          Synced {project.last_synced_at ? formatRelativeDate(project.last_synced_at) : "—"}
        </span>
        <div className="flex items-center gap-3">
          <a
            href={project.project_page_url ?? project.source_url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 text-muted-foreground hover:text-foreground"
          >
            Official source
            <ExternalLink className="w-3 h-3" aria-hidden="true" />
          </a>
          {repoHref && (
            <a
              href={repoHref}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 text-primary font-medium hover:underline"
            >
              GitHub Repo
              <ExternalLink className="w-3 h-3" aria-hidden="true" />
            </a>
          )}
        </div>
      </div>
    </article>
  );
}
