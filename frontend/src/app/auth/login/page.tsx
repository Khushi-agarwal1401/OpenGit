"use client";

import { Github, ExternalLink, AlertCircle } from "lucide-react";
import { useMutation } from "@tanstack/react-query";
import { api } from "@/lib/api";

export default function LoginPage() {
  const {
    mutate: startLogin,
    isPending,
    error,
  } = useMutation({
    mutationFn: () => api.auth.getLoginUrl(),
    onSuccess: (response) => {
      window.location.href = response.data.authorization_url;
    },
  });

  const errorMessage =
    (error as any)?.response?.data?.detail ??
    ((error as any)?.request && !(error as any)?.response
      ? "Cannot reach the backend API. Make sure the backend server is running on port 8000."
      : error
      ? "Could not start GitHub sign-in. Please try again."
      : null);

  return (
    <div className="min-h-screen bg-background flex items-center justify-center">
      <div className="w-full max-w-md px-6">
        <div className="text-center mb-8">
          <div className="inline-flex items-center justify-center w-16 h-16 bg-primary/10 rounded-2xl mb-4">
            <Github className="w-8 h-8 text-primary" />
          </div>
          <h1 className="text-2xl font-bold mb-2">Contribution Tracker</h1>
          <p className="text-muted-foreground text-sm">
            Track your NSOC and WOCS open-source contributions
          </p>
        </div>

        <div className="bg-card border border-border rounded-xl p-6 space-y-4">
          <div className="space-y-2">
            <div className="flex items-center gap-2 text-sm">
              <div className="w-2 h-2 bg-blue-500 rounded-full" />
              <span className="font-semibold">NSOC</span>
              <span className="text-muted-foreground">— Null Setters Open Source</span>
            </div>
            <div className="flex items-center gap-2 text-sm">
              <div className="w-2 h-2 bg-purple-500 rounded-full" />
              <span className="font-semibold">WOCS</span>
              <span className="text-muted-foreground">— Winter of Code for Students</span>
            </div>
          </div>

          <div className="border-t border-border pt-4 space-y-3 text-sm text-muted-foreground">
            <p className="flex items-start gap-2">
              <span className="text-primary mt-0.5">✓</span>
              AI-powered issue analysis
            </p>
            <p className="flex items-start gap-2">
              <span className="text-primary mt-0.5">✓</span>
              Automatic PR tracking and point awards
            </p>
            <p className="flex items-start gap-2">
              <span className="text-primary mt-0.5">✓</span>
              Separate NSOC and WOCS leaderboards
            </p>
          </div>

          <button
            onClick={() => startLogin()}
            disabled={isPending}
            className="w-full flex items-center justify-center gap-2 bg-primary text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors rounded-md py-2.5 font-medium text-sm"
          >
            <Github className="w-4 h-4" />
            {isPending ? "Redirecting…" : "Continue with GitHub"}
          </button>

          {errorMessage && (
            <div className="flex items-start gap-2 rounded-md border border-amber-500/30 bg-amber-500/10 p-3 text-sm text-amber-700 dark:text-amber-400">
              <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
              <span>{errorMessage}</span>
            </div>
          )}

          <p className="text-xs text-muted-foreground text-center">
            Your GitHub token is stored securely on the server and never exposed to the browser.
          </p>
        </div>
      </div>
    </div>
  );
}
