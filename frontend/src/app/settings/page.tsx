"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Settings,
  Github,
  AlertCircle,
  CheckCircle2,
  Plus,
  Server,
  ShieldCheck,
} from "lucide-react";
import { api } from "@/lib/api";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { AddProgramModal } from "@/components/programs/AddProgramModal";

function StatusRow({
  label,
  ok,
  detail,
}: {
  label: string;
  ok: boolean;
  detail?: string;
}) {
  return (
    <div className="flex items-start justify-between gap-4 text-sm py-1.5">
      <span className="text-muted-foreground">{label}</span>
      <span
        className={`flex items-center gap-1.5 shrink-0 ${
          ok ? "text-green-500" : "text-amber-600 dark:text-amber-400"
        }`}
      >
        {ok ? (
          <CheckCircle2 className="w-4 h-4" />
        ) : (
          <AlertCircle className="w-4 h-4" />
        )}
        {detail ?? (ok ? "Configured" : "Not configured")}
      </span>
    </div>
  );
}

export default function SettingsPage() {
  const [modalOpen, setModalOpen] = useState(false);
  const queryClient = useQueryClient();

  const { data: profile } = useQuery({
    queryKey: ["me"],
    queryFn: () => api.auth.getMe().then((r) => r.data),
  });

  const { data: programs } = useQuery({
    queryKey: ["programs"],
    queryFn: () => api.programs.list().then((r) => r.data),
  });

  const { data: setup } = useQuery({
    queryKey: ["setup-status"],
    queryFn: () => api.setup.getStatus().then((r) => r.data),
  });

  const approveMutation = useMutation({
    mutationFn: ({ id, approve }: { id: string; approve: boolean }) =>
      api.programs.approve(id, approve),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["programs"] });
      queryClient.invalidateQueries({ queryKey: ["setup-status"] });
      queryClient.invalidateQueries({ queryKey: ["leaderboard-years"] });
    },
  });

  return (
    <DashboardLayout>
      <div className="max-w-2xl mx-auto space-y-6">
        <div className="flex items-center gap-2">
          <Settings className="w-5 h-5" />
          <h1 className="text-xl font-bold">Settings</h1>
        </div>

        {/* GitHub Connection */}
        <section className="bg-card border border-border rounded-lg p-5">
          <h2 className="font-semibold mb-3 flex items-center gap-2">
            <Github className="w-4 h-4" />
            GitHub Connection
          </h2>
          {profile?.github.connected ? (
            <div className="flex items-center gap-2 text-sm">
              <CheckCircle2 className="w-4 h-4 text-green-500 shrink-0" />
              <span>
                Connected as{" "}
                <a
                  href={profile.github.profile_url ?? "#"}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="font-medium text-primary hover:underline"
                >
                  @{profile.github.username}
                </a>
              </span>
            </div>
          ) : (
            <div className="flex items-center gap-2 text-sm text-amber-600 dark:text-amber-400">
              <AlertCircle className="w-4 h-4 shrink-0" />
              GitHub account not connected.{" "}
              <a href="/auth/login" className="underline">Connect now</a>
            </div>
          )}
        </section>

        {/* Setup status */}
        <section className="bg-card border border-border rounded-lg p-5">
          <h2 className="font-semibold mb-3 flex items-center gap-2">
            <Server className="w-4 h-4" />
            Setup Status
          </h2>
          {setup ? (
            <div className="divide-y divide-border">
              <StatusRow label="GitHub OAuth" ok={setup.github_oauth_configured} />
              <StatusRow label="Webhook secret" ok={setup.github_webhook_configured} />
              <StatusRow label="AI analysis (Google Gemini)" ok={setup.ai_configured} />
              <StatusRow
                label="Token encryption"
                ok={setup.token_storage_configured}
              />
              <StatusRow
                label="Program years"
                ok={setup.program_years > 0}
                detail={`${setup.program_years}`}
              />
              <StatusRow
                label="Scoring rules"
                ok={setup.scoring_rules > 0}
                detail={`${setup.scoring_rules}`}
              />
              {Object.entries(setup.monitored_by_program ?? {}).map(([slug, count]) => (
                <StatusRow
                  key={slug}
                  label={`${slug.toUpperCase()} repositories`}
                  ok={count > 0}
                  detail={`${count}`}
                />
              ))}
              <StatusRow
                label="Issues tracked"
                ok={setup.issues_tracked > 0}
                detail={`${setup.issues_tracked}`}
              />
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">Loading setup status…</p>
          )}
          {setup && !setup.ready_to_track && setup.missing_steps.length > 0 && (
            <div className="mt-4 border-t border-border pt-3">
              <p className="text-sm font-medium mb-2">Remaining steps</p>
              <ul className="list-disc list-inside space-y-1 text-sm text-muted-foreground">
                {setup.missing_steps.map((step) => (
                  <li key={step}>{step}</li>
                ))}
              </ul>
            </div>
          )}
        </section>

        {/* Program Status */}
        <section className="bg-card border border-border rounded-lg p-5">
          <div className="flex items-center justify-between mb-3">
            <h2 className="font-semibold">Programs &amp; Verification</h2>
            <button
              type="button"
              onClick={() => setModalOpen(true)}
              className="inline-flex items-center gap-1 text-xs text-primary hover:underline"
            >
              <Plus className="w-3.5 h-3.5" /> Add / Join Program
            </button>
          </div>
          {programs && programs.length > 0 ? (
            <div className="divide-y divide-border">
              {programs.map((p) => (
                <div
                  key={p.id}
                  className="flex items-center justify-between gap-3 text-sm py-2.5"
                >
                  <div className="min-w-0">
                    <p className="font-medium truncate">{p.name}</p>
                    <p className="text-xs text-muted-foreground truncate">
                      /{p.slug}
                      {p.website_url ? ` · ${p.website_url}` : ""}
                    </p>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    {p.verification_status === "unverified" ? (
                      <>
                        <span className="px-2 py-0.5 text-xs rounded-full bg-amber-500/15 text-amber-700 dark:text-amber-300">
                          Unverified
                        </span>
                        {profile?.is_admin && (
                          <button
                            type="button"
                            onClick={() =>
                              approveMutation.mutate({ id: p.id, approve: true })
                            }
                            className="px-2.5 py-1 text-xs bg-emerald-600 text-white rounded-md hover:bg-emerald-700"
                          >
                            Approve
                          </button>
                        )}
                      </>
                    ) : (
                      <span className="inline-flex items-center gap-1 text-xs text-green-500">
                        <ShieldCheck className="w-3.5 h-3.5" />
                        Verified
                      </span>
                    )}
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">No programs configured.</p>
          )}
        </section>

        {/* Admin note */}
        {profile?.is_admin && (
          <section className="bg-amber-500/10 border border-amber-500/30 rounded-lg p-4">
            <p className="text-sm font-medium text-amber-700 dark:text-amber-400 mb-1">
              Admin access
            </p>
            <p className="text-sm text-muted-foreground">
              You have admin access. You can approve student-added programs in one click above or add/manage program years, scoring rules, and repositories.
            </p>
          </section>
        )}
      </div>

      <AddProgramModal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        initialTab="add"
      />
    </DashboardLayout>
  );
}
