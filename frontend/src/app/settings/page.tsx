"use client";

import { useQuery } from "@tanstack/react-query";
import {
  Settings,
  Github,
  AlertCircle,
  CheckCircle2,
  ExternalLink,
  Server,
} from "lucide-react";
import { api } from "@/lib/api";
import { DashboardLayout } from "@/components/layout/DashboardLayout";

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
              <StatusRow
                label="NSOC repositories"
                ok={setup.monitored_nsoc_repositories > 0}
                detail={`${setup.monitored_nsoc_repositories}`}
              />
              <StatusRow
                label="WOCS repositories"
                ok={setup.monitored_wocs_repositories > 0}
                detail={`${setup.monitored_wocs_repositories}`}
              />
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
          <h2 className="font-semibold mb-3">Program Status</h2>
          {programs && programs.length > 0 ? (
            <div className="space-y-2">
              {programs.map((p) => (
                <div
                  key={p.id}
                  className="flex items-center justify-between text-sm py-1"
                >
                  <span className="font-medium">{p.name}</span>
                  <span
                    className={
                      p.is_active
                        ? "text-green-500"
                        : "text-muted-foreground"
                    }
                  >
                    {p.is_active ? "Active" : "Inactive"}
                  </span>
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
              You have admin access. Configure program years, scoring rules, and repositories 
              via the API. See the README for setup instructions.
            </p>
          </section>
        )}
      </div>
    </DashboardLayout>
  );
}
