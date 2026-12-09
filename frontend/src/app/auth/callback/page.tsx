"use client";

import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Loader2, AlertCircle } from "lucide-react";
import { api } from "@/lib/api";

/**
 * OAuth landing page.
 *
 * The backend completes the GitHub handshake, sets an HttpOnly session cookie,
 * and redirects here. This page only verifies the session and forwards the
 * user to the dashboard; the access token is never exposed to JavaScript.
 */
function CallbackContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;

    async function finish() {
      // The callback may also be reached with an explicit error from the
      // backend (e.g. a denied authorization).
      const oauthError = searchParams.get("error");
      if (oauthError) {
        setError(searchParams.get("error_description") ?? oauthError);
        return;
      }

      try {
        const { data } = await api.auth.getMe();
        if (cancelled) return;
        queryClient.setQueryData(["me"], data);
        router.replace("/dashboard");
      } catch {
        if (cancelled) return;
        setError(
          "We could not verify your GitHub session. Please sign in again."
        );
      }
    }

    finish();
    return () => {
      cancelled = true;
    };
  }, [router, searchParams, queryClient]);

  return (
    <div className="min-h-screen bg-background flex items-center justify-center px-6">
      <div className="w-full max-w-sm text-center space-y-4">
        {error ? (
          <>
            <div className="inline-flex items-center justify-center w-14 h-14 rounded-2xl bg-destructive/10">
              <AlertCircle className="w-7 h-7 text-destructive" />
            </div>
            <h1 className="text-lg font-semibold">Sign-in failed</h1>
            <p className="text-sm text-muted-foreground">{error}</p>
            <a
              href="/auth/login"
              className="inline-block mt-2 text-sm font-medium text-primary hover:underline"
            >
              Back to sign in
            </a>
          </>
        ) : (
          <>
            <div className="inline-flex items-center justify-center w-14 h-14 rounded-2xl bg-primary/10">
              <CheckCircle2 className="w-7 h-7 text-primary" />
            </div>
            <h1 className="text-lg font-semibold">Connected to GitHub</h1>
            <p className="text-sm text-muted-foreground flex items-center justify-center gap-2">
              <Loader2 className="w-4 h-4 animate-spin" />
              Loading your dashboard…
            </p>
          </>
        )}
      </div>
    </div>
  );
}

export default function AuthCallbackPage() {
  return (
    <Suspense
      fallback={
        <div className="min-h-screen bg-background flex items-center justify-center">
          <Loader2 className="w-6 h-6 animate-spin text-muted-foreground" />
        </div>
      }
    >
      <CallbackContent />
    </Suspense>
  );
}
