"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  ExternalLink,
  Globe,
  Loader2,
  Plus,
  ShieldCheck,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import {
  api,
  type Program,
  type ProgramPreviewResponse,
  type ProgramRuleInput,
} from "@/lib/api";
import { cn } from "@/lib/utils";

interface AddProgramModalProps {
  open: boolean;
  onClose: () => void;
  initialTab?: "pick" | "add";
}

export function AddProgramModal({
  open,
  onClose,
  initialTab = "pick",
}: AddProgramModalProps) {
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<"pick" | "add">(initialTab);
  const [name, setName] = useState("");
  const [websiteUrl, setWebsiteUrl] = useState("");
  const [rulesUrl, setRulesUrl] = useState("");
  const [leaderboardUrl, setLeaderboardUrl] = useState("");
  const [programYear, setProgramYear] = useState(new Date().getFullYear());
  const [manualReposText, setManualReposText] = useState("");
  const [manualRulesText, setManualRulesText] = useState("");
  const [showManualFallback, setShowManualFallback] = useState(false);

  const [preview, setPreview] = useState<ProgramPreviewResponse | null>(null);
  const [editableRules, setEditableRules] = useState<ProgramRuleInput[]>([]);
  const [error, setError] = useState<string | null>(null);

  const { data: profile } = useQuery({
    queryKey: ["me"],
    queryFn: () => api.auth.getMe().then((r) => r.data),
    enabled: open,
  });

  const { data: programs, isLoading: loadingPrograms } = useQuery({
    queryKey: ["programs"],
    queryFn: () => api.programs.list().then((r) => r.data),
    enabled: open,
  });

  const invalidateAll = () => {
    queryClient.invalidateQueries({ queryKey: ["programs"] });
    queryClient.invalidateQueries({ queryKey: ["overview"] });
    queryClient.invalidateQueries({ queryKey: ["projects"] });
    queryClient.invalidateQueries({ queryKey: ["issues"] });
    queryClient.invalidateQueries({ queryKey: ["setup-status"] });
    queryClient.invalidateQueries({ queryKey: ["leaderboard-years"] });
  };

  const enrollMutation = useMutation({
    mutationFn: ({
      programId,
      enrolled,
      confirm,
    }: {
      programId: string;
      enrolled: boolean;
      confirm?: boolean;
    }) =>
      enrolled && !confirm
        ? api.programs.unenroll(programId)
        : api.programs.enroll(programId, Boolean(confirm)),
    onSuccess: () => invalidateAll(),
    onError: (err: any) => {
      setError(err?.response?.data?.detail ?? "Could not update program membership.");
    },
  });

  const approveMutation = useMutation({
    mutationFn: (programId: string) => api.programs.approve(programId, true),
    onSuccess: () => invalidateAll(),
    onError: (err: any) => {
      setError(err?.response?.data?.detail ?? "Could not approve program.");
    },
  });

  const previewMutation = useMutation({
    mutationFn: () => {
      const manualList = manualReposText
        .split(/[\s,]+/)
        .map((s) => s.trim())
        .filter(Boolean);
      return api.programs
        .preview({
          name: name.trim(),
          website_url: websiteUrl.trim() || undefined,
          rules_url: rulesUrl.trim() || undefined,
          official_leaderboard_url: leaderboardUrl.trim() || undefined,
          manual_repo_urls: manualList,
          manual_rules_text: manualRulesText.trim() || undefined,
        })
        .then((r) => r.data);
    },
    onSuccess: (data) => {
      setError(null);
      setPreview(data);
      setEditableRules(
        data.extracted_rules.length > 0
          ? data.extracted_rules
          : [
              { difficulty_level: "level 1", points: 3 },
              { difficulty_level: "level 2", points: 5 },
              { difficulty_level: "level 3", points: 10 },
            ]
      );
      if (data.needs_manual_fallback) {
        setShowManualFallback(true);
      }
    },
    onError: (err: any) => {
      setError(
        err?.response?.data?.detail ??
          "Could not scan that website. Check the URL or paste GitHub repository links manually."
      );
    },
  });

  const createMutation = useMutation({
    mutationFn: () => {
      const manualList = manualReposText
        .split(/[\s,]+/)
        .map((s) => s.trim())
        .filter(Boolean);
      return api.programs
        .create({
          name: name.trim(),
          slug: preview?.suggested_slug,
          website_url: websiteUrl.trim() || undefined,
          rules_url: (rulesUrl.trim() || preview?.discovered_rules_url) ?? undefined,
          official_leaderboard_url:
            (leaderboardUrl.trim() || preview?.official_leaderboard_url) ?? undefined,
          year: programYear,
          rules: editableRules.filter((r) => r.difficulty_level.trim().length > 0),
          dates_or_phases: preview?.dates_or_phases ?? [],
          limits: preview?.limits ?? [],
          rules_hash: preview?.rules_hash ?? undefined,
          discovered_projects: preview?.discovered_projects ?? [],
          manual_repo_urls: manualList,
        })
        .then((r) => r.data);
    },
    onSuccess: () => {
      invalidateAll();
      setPreview(null);
      setName("");
      setWebsiteUrl("");
      setRulesUrl("");
      setLeaderboardUrl("");
      setManualReposText("");
      setManualRulesText("");
      setError(null);
      setTab("pick");
    },
    onError: (err: any) => {
      setError(err?.response?.data?.detail ?? "Could not save program.");
    },
  });

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 bg-black/60 flex items-center justify-center p-4">
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Manage your open-source programs"
        className="bg-card border border-border rounded-xl shadow-xl w-full max-w-2xl max-h-[90vh] flex flex-col overflow-hidden"
      >
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-border">
          <div>
            <h2 className="font-semibold text-base">Your Open-Source Programs</h2>
            <p className="text-xs text-muted-foreground">
              Pick programs you are joining, or add a missing one in under a minute
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-md hover:bg-muted text-muted-foreground"
            aria-label="Close modal"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Tabs */}
        <div className="flex border-b border-border px-5 gap-4 bg-muted/20">
          <button
            type="button"
            onClick={() => {
              setTab("pick");
              setError(null);
            }}
            className={cn(
              "py-2.5 text-sm font-medium border-b-2 transition-colors",
              tab === "pick"
                ? "border-primary text-foreground"
                : "border-transparent text-muted-foreground hover:text-foreground"
            )}
          >
            Pick Existing Programs
          </button>
          <button
            type="button"
            onClick={() => {
              setTab("add");
              setError(null);
            }}
            className={cn(
              "py-2.5 text-sm font-medium border-b-2 transition-colors inline-flex items-center gap-1.5",
              tab === "add"
                ? "border-primary text-foreground"
                : "border-transparent text-muted-foreground hover:text-foreground"
            )}
          >
            <Plus className="w-3.5 h-3.5" />
            Add My Program
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-5 space-y-4">
          {error && (
            <div className="rounded-md bg-destructive/10 border border-destructive/20 px-3 py-2 text-xs text-destructive flex items-start gap-2">
              <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
              <span>{error}</span>
            </div>
          )}

          {tab === "pick" && (
            <div className="space-y-3">
              {loadingPrograms ? (
                <p className="text-sm text-muted-foreground">Loading programs...</p>
              ) : !programs?.length ? (
                <div className="text-center py-8 text-sm text-muted-foreground">
                  No programs found yet. Click <strong>Add My Program</strong> above to add one!
                </div>
              ) : (
                programs.map((prog: Program) => {
                  const isUnverified = prog.verification_status === "unverified";
                  const canConfirm =
                    isUnverified &&
                    profile?.id &&
                    prog.created_by_id !== profile.id;
                  return (
                    <div
                      key={prog.id}
                      className="border border-border rounded-lg p-3.5 flex items-center justify-between gap-3 flex-wrap"
                    >
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="font-semibold text-sm">{prog.name}</span>
                          <span className="text-xs font-mono text-muted-foreground">
                            /{prog.slug}
                          </span>
                          {isUnverified ? (
                            <span className="px-2 py-0.5 text-[11px] rounded-full bg-amber-500/15 text-amber-700 dark:text-amber-300">
                              Unverified (hidden from public leaderboard)
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1 px-2 py-0.5 text-[11px] rounded-full bg-green-500/10 text-green-700 dark:text-green-400">
                              <ShieldCheck className="w-3 h-3" />
                              Verified
                            </span>
                          )}
                        </div>
                        {prog.website_url && (
                          <a
                            href={prog.website_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="text-xs text-muted-foreground hover:underline inline-flex items-center gap-1 mt-1"
                          >
                            <Globe className="w-3 h-3" />
                            {prog.website_url}
                            <ExternalLink className="w-3 h-3" />
                          </a>
                        )}
                      </div>

                      <div className="flex items-center gap-2">
                        {isUnverified && profile?.is_admin && (
                          <button
                            type="button"
                            onClick={() => approveMutation.mutate(prog.id)}
                            disabled={approveMutation.isPending}
                            className="px-2.5 py-1.5 text-xs bg-emerald-600 text-white rounded-md hover:bg-emerald-700"
                          >
                            Approve (Admin)
                          </button>
                        )}
                        {canConfirm && !profile?.is_admin && (
                          <button
                            type="button"
                            onClick={() =>
                              enrollMutation.mutate({
                                programId: prog.id,
                                enrolled: Boolean(prog.is_enrolled),
                                confirm: true,
                              })
                            }
                            disabled={enrollMutation.isPending}
                            className="px-2.5 py-1.5 text-xs bg-amber-600 text-white rounded-md hover:bg-amber-700"
                          >
                            Confirm &amp; Join
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() =>
                            enrollMutation.mutate({
                              programId: prog.id,
                              enrolled: Boolean(prog.is_enrolled),
                            })
                          }
                          disabled={enrollMutation.isPending}
                          className={cn(
                            "px-3 py-1.5 text-xs font-medium rounded-md border transition-colors",
                            prog.is_enrolled
                              ? "bg-primary text-primary-foreground border-primary"
                              : "border-border hover:bg-muted"
                          )}
                        >
                          {prog.is_enrolled ? "Joined ✓" : "Join"}
                        </button>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          )}

          {tab === "add" && (
            <div className="space-y-4">
              <div className="grid sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium mb-1">
                    Program Name *
                  </label>
                  <input
                    type="text"
                    placeholder="e.g. SWOC 2026"
                    value={name}
                    onChange={(e) => {
                      setName(e.target.value);
                      setPreview(null);
                    }}
                    className="w-full bg-background border border-border rounded-md px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium mb-1">
                    Official Website Link *
                  </label>
                  <input
                    type="url"
                    placeholder="https://example.org/projects"
                    value={websiteUrl}
                    onChange={(e) => {
                      setWebsiteUrl(e.target.value);
                      setPreview(null);
                    }}
                    className="w-full bg-background border border-border rounded-md px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium mb-1">
                    Rules Page Link (optional if separate)
                  </label>
                  <input
                    type="url"
                    placeholder="https://example.org/rules"
                    value={rulesUrl}
                    onChange={(e) => {
                      setRulesUrl(e.target.value);
                      setPreview(null);
                    }}
                    className="w-full bg-background border border-border rounded-md px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium mb-1">
                    Official Leaderboard Link (optional)
                  </label>
                  <input
                    type="url"
                    placeholder="https://example.org/leaderboard"
                    value={leaderboardUrl}
                    onChange={(e) => setLeaderboardUrl(e.target.value)}
                    className="w-full bg-background border border-border rounded-md px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium mb-1">
                    Program Year
                  </label>
                  <input
                    type="number"
                    min={2000}
                    max={2100}
                    value={programYear}
                    onChange={(e) => setProgramYear(Number(e.target.value || new Date().getFullYear()))}
                    className="w-full bg-background border border-border rounded-md px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
                  />
                </div>
              </div>

              <div>
                <button
                  type="button"
                  onClick={() => setShowManualFallback((v) => !v)}
                  className="text-xs text-primary hover:underline"
                >
                  {showManualFallback
                    ? "Hide manual paste options"
                    : "Website requires login, uses PDF rules, or blocked scanning? Paste links/rules manually"}
                </button>
              </div>

              {showManualFallback && (
                <div className="space-y-3 bg-muted/30 border border-border rounded-lg p-3.5">
                  <div>
                    <label className="block text-xs font-medium mb-1">
                      Paste GitHub Repository Links (one per line or comma-separated)
                    </label>
                    <textarea
                      rows={3}
                      placeholder={"https://github.com/org/project-one\nhttps://github.com/org/project-two"}
                      value={manualReposText}
                      onChange={(e) => {
                        setManualReposText(e.target.value);
                        setPreview(null);
                      }}
                      className="w-full bg-background border border-border rounded-md px-3 py-2 text-xs font-mono focus:outline-none focus:ring-2 focus:ring-ring"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium mb-1">
                      Paste Scoring Rules Text (optional)
                    </label>
                    <textarea
                      rows={2}
                      placeholder="Level 1 = 3 points, Level 2 = 5 points, Level 3 = 10 points"
                      value={manualRulesText}
                      onChange={(e) => {
                        setManualRulesText(e.target.value);
                        setPreview(null);
                      }}
                      className="w-full bg-background border border-border rounded-md px-3 py-2 text-xs focus:outline-none focus:ring-2 focus:ring-ring"
                    />
                  </div>
                </div>
              )}

              <div className="flex justify-end">
                <button
                  type="button"
                  disabled={!name.trim() || previewMutation.isPending}
                  onClick={() => previewMutation.mutate()}
                  className="inline-flex items-center gap-2 px-4 py-2 text-sm font-medium bg-primary text-primary-foreground rounded-md hover:bg-primary/90 disabled:opacity-50"
                >
                  {previewMutation.isPending ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : (
                    <Sparkles className="w-4 h-4" />
                  )}
                  {previewMutation.isPending ? "Checking Website..." : "Check Program"}
                </button>
              </div>

              {/* Preview Summary */}
              {preview && (
                <div className="border border-border rounded-lg p-4 space-y-4 bg-muted/15">
                  {preview.already_exists && preview.existing_program ? (
                    <div className="space-y-3">
                      <div className="flex items-start gap-2 text-sm">
                        <CheckCircle2 className="w-4 h-4 text-green-500 shrink-0 mt-0.5" />
                        <div>
                          <p className="font-medium">{preview.summary_message}</p>
                          <p className="text-xs text-muted-foreground mt-0.5">
                            No duplicate will be created.
                          </p>
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => {
                          enrollMutation.mutate(
                            {
                              programId: preview.existing_program!.id,
                              enrolled: false,
                              confirm: true,
                            },
                            {
                              onSuccess: () => {
                                setPreview(null);
                                setTab("pick");
                              },
                            }
                          );
                        }}
                        className="px-3.5 py-2 text-xs font-medium bg-primary text-primary-foreground rounded-md hover:bg-primary/90"
                      >
                        Join {preview.existing_program.name}
                      </button>
                    </div>
                  ) : (
                    <>
                      <div className="space-y-2">
                        <p className="text-sm font-semibold">Summary Check</p>
                        <p className="text-sm text-foreground bg-card border border-border rounded-md px-3 py-2">
                          {preview.summary_message}
                        </p>
                      </div>

                      {preview.warnings.length > 0 && (
                        <ul className="space-y-1 text-xs text-amber-700 dark:text-amber-300 bg-amber-500/10 border border-amber-500/20 rounded-md p-3">
                          {preview.warnings.map((w, i) => (
                            <li key={i}>• {w}</li>
                          ))}
                        </ul>
                      )}

                      {((preview.dates_or_phases?.length ?? 0) > 0 ||
                        (preview.limits?.length ?? 0) > 0) && (
                        <div className="grid sm:grid-cols-2 gap-3 text-xs">
                          {(preview.dates_or_phases?.length ?? 0) > 0 && (
                            <div className="bg-background border border-border rounded-md p-2.5 space-y-1">
                              <p className="font-semibold text-muted-foreground">
                                Dates &amp; Phases Found
                              </p>
                              <ul className="space-y-0.5 text-foreground">
                                {preview.dates_or_phases!.map((d, i) => (
                                  <li key={i}>• {d}</li>
                                ))}
                              </ul>
                            </div>
                          )}
                          {(preview.limits?.length ?? 0) > 0 && (
                            <div className="bg-background border border-border rounded-md p-2.5 space-y-1">
                              <p className="font-semibold text-muted-foreground">
                                Limits Found
                              </p>
                              <ul className="space-y-0.5 text-foreground">
                                {preview.limits!.map((l, i) => (
                                  <li key={i}>• {l}</li>
                                ))}
                              </ul>
                            </div>
                          )}
                        </div>
                      )}

                      {/* Editable Rules */}
                      <div className="space-y-2">
                        <div className="flex items-center justify-between">
                          <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                            Points Table (Edit or clear for ungraded programs)
                          </p>
                          <button
                            type="button"
                            onClick={() =>
                              setEditableRules((prev) => [
                                ...prev,
                                { difficulty_level: `level ${prev.length + 1}`, points: 5 },
                              ])
                            }
                            className="text-xs text-primary hover:underline inline-flex items-center gap-1"
                          >
                            <Plus className="w-3 h-3" /> Add level
                          </button>
                        </div>
                        <div className="space-y-2">
                          {editableRules.map((rule, idx) => (
                            <div key={idx} className="flex items-center gap-2">
                              <input
                                type="text"
                                value={rule.difficulty_level}
                                onChange={(e) =>
                                  setEditableRules((prev) =>
                                    prev.map((r, i) =>
                                      i === idx ? { ...r, difficulty_level: e.target.value } : r
                                    )
                                  )
                                }
                                placeholder="level 1"
                                className="flex-1 bg-background border border-border rounded-md px-2.5 py-1.5 text-xs"
                              />
                              <input
                                type="number"
                                min={0}
                                max={1000}
                                value={rule.points}
                                onChange={(e) =>
                                  setEditableRules((prev) =>
                                    prev.map((r, i) =>
                                      i === idx
                                        ? { ...r, points: Number(e.target.value || 0) }
                                        : r
                                    )
                                  )
                                }
                                className="w-24 bg-background border border-border rounded-md px-2.5 py-1.5 text-xs"
                              />
                              <span className="text-xs text-muted-foreground">pts</span>
                              <button
                                type="button"
                                onClick={() =>
                                  setEditableRules((prev) => prev.filter((_, i) => i !== idx))
                                }
                                className="p-1 text-muted-foreground hover:text-destructive"
                                aria-label="Remove level"
                              >
                                <Trash2 className="w-3.5 h-3.5" />
                              </button>
                            </div>
                          ))}
                        </div>
                      </div>

                      {/* Discovered repos preview list */}
                      {preview.discovered_projects.length > 0 && (
                        <div className="space-y-1.5">
                          <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                            Discovered Projects ({preview.discovered_projects.length})
                          </p>
                          <div className="max-h-40 overflow-y-auto divide-y divide-border border border-border rounded-md bg-background">
                            {preview.discovered_projects.map((proj, idx) => (
                              <div
                                key={`${proj.github_url}-${idx}`}
                                className="px-3 py-2 flex items-center justify-between gap-2 text-xs"
                              >
                                <span className="truncate font-medium">
                                  {proj.name}{" "}
                                  {proj.github_url && (
                                    <span className="text-muted-foreground font-mono">
                                      ({proj.github_url.replace("https://github.com/", "")})
                                    </span>
                                  )}
                                </span>
                                <span
                                  className={cn(
                                    "shrink-0 px-1.5 py-0.5 rounded text-[11px]",
                                    proj.verified
                                      ? "bg-green-500/10 text-green-700 dark:text-green-400"
                                      : "bg-muted text-muted-foreground"
                                  )}
                                >
                                  {proj.verified
                                    ? proj.has_level_labels
                                      ? "Verified + Labels"
                                      : "Verified"
                                    : proj.verification_status}
                                </span>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}

                      <div className="flex items-center justify-between gap-3 pt-2">
                        <p className="text-[11px] text-muted-foreground">
                          {profile?.is_admin
                            ? "Will be marked Verified immediately."
                            : "Starts as Unverified until another student confirms it or an admin approves it."}
                        </p>
                        <button
                          type="button"
                          disabled={createMutation.isPending}
                          onClick={() => createMutation.mutate()}
                          className="inline-flex items-center gap-2 px-4 py-2 text-sm font-medium bg-emerald-600 text-white rounded-md hover:bg-emerald-700 disabled:opacity-50 shrink-0"
                        >
                          {createMutation.isPending && (
                            <Loader2 className="w-4 h-4 animate-spin" />
                          )}
                          Confirm &amp; Join Program
                        </button>
                      </div>
                    </>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
