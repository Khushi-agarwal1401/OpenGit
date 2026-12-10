"use client";

import { useEffect, useId, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  ExternalLink,
  Info,
  Loader2,
  MessageSquare,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import { api, type AssignmentDraft, type Issue } from "@/lib/api";

interface Props {
  issue: Issue;
  onClose: () => void;
}

type Step = "generating" | "review" | "posting" | "posted" | "error";

export function AssignmentRequestModal({ issue, onClose }: Props) {
  const [step, setStep] = useState<Step>("generating");
  const [draft, setDraft] = useState<AssignmentDraft | null>(null);
  const [draftText, setDraftText] = useState("");
  const [approved, setApproved] = useState(false);
  const [staleNotice, setStaleNotice] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState("");
  const [needsGithubReconnect, setNeedsGithubReconnect] = useState(false);
  const [isReconnecting, setIsReconnecting] = useState(false);
  const [validationError, setValidationError] = useState<string | null>(null);

  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const textareaId = useId();
  const helpId = useId();
  const approveId = useId();
  const queryClient = useQueryClient();

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (!dialog.open) {
      dialog.showModal();
    }
    return () => {
      if (dialog.open) {
        dialog.close();
      }
    };
  }, []);

  const applyDraft = (nextDraft: AssignmentDraft) => {
    setDraft(nextDraft);
    setDraftText(nextDraft.draft_text);
    setApproved(false);
    setValidationError(null);
    setStep("review");
  };

  // Generate or regenerate the personalized draft
  const { mutate: generateDraft, isPending: isGenerating } = useMutation({
    mutationFn: (options?: { regenerate?: boolean }) =>
      api.issues.createDraft(issue.id, options),
    onSuccess: (response) => {
      setStaleNotice(null);
      applyDraft(response.data);
    },
    onError: (err: any) => {
      const msg = err.response?.data?.detail ?? "Failed to generate draft";
      if (err.response?.status === 409) {
        queryClient.invalidateQueries({ queryKey: ["issues"] });
      }
      setErrorMessage(msg);
      setNeedsGithubReconnect(
        err.response?.status === 401 ||
          /github.*(token|expired|revoked|reconnect)/i.test(String(msg))
      );
      setStep("error");
    },
  });

  // Post the explicitly approved draft
  const { mutate: postDraft, isPending: isPosting } = useMutation({
    mutationFn: () =>
      api.issues.postAssignmentRequest(issue.id, draft!.id, draftText.trim()),
    onSuccess: (response) => {
      setDraft(response.data);
      setStep("posted");
      queryClient.invalidateQueries({ queryKey: ["issues"] });
    },
    onError: (err: any) => {
      const payload = err.response?.data;
      if (
        err.response?.status === 409 &&
        payload?.code === "issue_changed_substantially" &&
        payload?.regenerated_draft
      ) {
        const reasons = Array.isArray(payload.change_reasons)
          ? payload.change_reasons.join("; ")
          : "";
        setStaleNotice(
          reasons
            ? `Issue changed substantially before posting (${reasons}). A fresh comment was generated for your review.`
            : "Issue changed substantially before posting. A fresh comment was generated for your review."
        );
        applyDraft(payload.regenerated_draft as AssignmentDraft);
        return;
      }
      const msg = payload?.detail ?? "Failed to post comment";
      if (err.response?.status === 409) {
        queryClient.invalidateQueries({ queryKey: ["issues"] });
      }
      setErrorMessage(msg);
      setNeedsGithubReconnect(
        err.response?.status === 401 ||
          /github.*(token|expired|revoked|reconnect)/i.test(String(msg))
      );
      setStep("error");
    },
  });

  // Generate initial draft on mount
  useEffect(() => {
    generateDraft({ regenerate: false });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [issue.id]);

  const handleSubmit = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!draft) return;
    const trimmed = draftText.trim();
    if (trimmed.length < 10) {
      setValidationError("Comment must be at least 10 characters long.");
      return;
    }
    if (!approved) {
      setValidationError("Please confirm approval before posting to GitHub.");
      return;
    }
    setValidationError(null);
    setStep("posting");
    postDraft();
  };

  const checks = draft?.quality_checks;
  const isClarification = draft?.comment_type === "clarification_request";

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      onCancel={(e) => {
        if (step === "posting") {
          e.preventDefault();
          return;
        }
        onClose();
      }}
      className="bg-card text-foreground border border-border rounded-xl w-full max-w-2xl p-6 shadow-xl m-auto"
    >
      {/* Header */}
      <div className="flex items-center justify-between gap-3 mb-3">
        <div className="flex items-center gap-2">
          <MessageSquare className="w-5 h-5 text-primary" aria-hidden="true" />
          <h1 id={titleId} className="font-semibold text-base">
            AI Context-Aware GitHub Comment
          </h1>
        </div>
        {draft && (
          <span
            className={
              isClarification
                ? "px-2 py-0.5 text-xs font-medium rounded-full bg-amber-500/15 text-amber-600 dark:text-amber-400"
                : "px-2 py-0.5 text-xs font-medium rounded-full bg-primary/10 text-primary"
            }
          >
            {isClarification ? "Clarification Request" : "Assignment Request"}
          </span>
        )}
      </div>

      <p className="text-sm text-muted-foreground mb-4 line-clamp-2">
        <span className="font-medium text-foreground">
          Issue #{issue.github_issue_number}:
        </span>{" "}
        {issue.title}
      </p>

      {/* Generating */}
      {step === "generating" && (
        <div className="flex flex-col items-center gap-3 py-8 justify-center text-center">
          <Loader2 className="w-6 h-6 animate-spin text-primary" aria-hidden="true" />
          <div>
            <p className="text-sm font-medium">Analyzing issue context…</p>
            <p className="text-xs text-muted-foreground mt-1">
              Reviewing description, existing comments, README, CONTRIBUTING, and code context.
            </p>
          </div>
        </div>
      )}

      {/* Review & Edit */}
      {step === "review" && draft && (
        <form onSubmit={handleSubmit} className="space-y-4">
          {staleNotice && (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-800 dark:text-amber-200"
            >
              <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" aria-hidden="true" />
              <span>{staleNotice}</span>
            </div>
          )}

          {isClarification && (
            <div className="flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-foreground">
              <Info className="w-4 h-4 shrink-0 mt-0.5 text-amber-600" aria-hidden="true" />
              <div>
                <p className="font-medium">Insufficient issue details detected</p>
                <p className="text-muted-foreground mt-0.5">
                  {checks?.insufficient_info_reason ||
                    "Instead of guessing an implementation, the AI drafted a polite clarification request."}
                </p>
              </div>
            </div>
          )}

          {/* Context & Quality Summary */}
          {checks && (
            <div className="rounded-lg border border-border bg-muted/30 p-3 space-y-2 text-xs">
              <div className="flex items-center justify-between flex-wrap gap-2">
                <span className="font-semibold uppercase tracking-wide text-muted-foreground flex items-center gap-1.5">
                  <ShieldCheck className="w-3.5 h-3.5 text-primary" aria-hidden="true" />
                  Quality & Context Checks
                </span>
                <div className="flex flex-wrap gap-1.5">
                  {checks.checks?.relevant_to_issue && (
                    <span className="px-1.5 py-0.5 rounded bg-green-500/10 text-green-700 dark:text-green-400">
                      Issue-specific
                    </span>
                  )}
                  {checks.checks?.no_invented_files && (
                    <span className="px-1.5 py-0.5 rounded bg-green-500/10 text-green-700 dark:text-green-400">
                      Grounded files
                    </span>
                  )}
                  {checks.checks?.no_unrealistic_timeline && (
                    <span className="px-1.5 py-0.5 rounded bg-green-500/10 text-green-700 dark:text-green-400">
                      No unrealistic ETA
                    </span>
                  )}
                  {checks.checks?.open_and_unassigned_verified && (
                    <span className="px-1.5 py-0.5 rounded bg-green-500/10 text-green-700 dark:text-green-400">
                      Open & unassigned
                    </span>
                  )}
                </div>
              </div>

              {checks.problem_understood && (
                <p className="text-foreground">
                  <span className="font-medium">Understood problem:</span>{" "}
                  {checks.problem_understood}
                </p>
              )}

              {checks.referenced_files && checks.referenced_files.length > 0 && (
                <p className="text-muted-foreground">
                  <span className="font-medium text-foreground">Referenced files:</span>{" "}
                  <span className="font-mono">{checks.referenced_files.join(", ")}</span>
                </p>
              )}

              {checks.maintainer_instructions_detected &&
                checks.maintainer_instructions_detected.length > 0 && (
                  <p className="text-muted-foreground">
                    <span className="font-medium text-foreground">Guidelines applied:</span>{" "}
                    {checks.maintainer_instructions_detected.join("; ")}
                  </p>
                )}

              {checks.warnings && checks.warnings.length > 0 && (
                <div className="text-amber-700 dark:text-amber-300 space-y-0.5">
                  {checks.warnings.map((warning) => (
                    <p key={warning}>• {warning}</p>
                  ))}
                </div>
              )}

              <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-muted-foreground pt-1 border-t border-border/60">
                {draft.model_used && <span>Model: {draft.model_used}</span>}
                {typeof checks.existing_comments_reviewed === "number" && (
                  <span>Comments reviewed: {checks.existing_comments_reviewed}</span>
                )}
                {checks.context_sources_used && checks.context_sources_used.length > 0 && (
                  <span>Sources: {checks.context_sources_used.join(", ")}</span>
                )}
              </div>
            </div>
          )}

          {/* Editable Preview */}
          <div>
            <div className="flex items-center justify-between mb-1.5">
              <label
                htmlFor={textareaId}
                className="block text-xs font-semibold text-muted-foreground uppercase tracking-wide"
              >
                Editable comment preview
              </label>
              <span className="text-xs text-muted-foreground">
                {draftText.length} / 4000
              </span>
            </div>
            <textarea
              id={textareaId}
              name="draft_text"
              required
              minLength={10}
              maxLength={4000}
              aria-describedby={helpId}
              aria-invalid={validationError ? "true" : undefined}
              className="w-full bg-muted border border-border rounded-md px-3 py-2 text-sm resize-y min-h-[140px] focus:outline-none focus:ring-2 focus:ring-ring"
              value={draftText}
              onChange={(e) => {
                setDraftText(e.target.value);
                if (validationError) setValidationError(null);
              }}
            />
            <p id={helpId} className="text-xs text-muted-foreground mt-1.5">
              Review or edit this comment before posting. Nothing is sent to GitHub until you approve.
            </p>
          </div>

          {/* Explicit Approval Checkbox */}
          <div className="flex items-start gap-2.5 pt-1">
            <input
              id={approveId}
              type="checkbox"
              checked={approved}
              onChange={(e) => {
                setApproved(e.target.checked);
                if (validationError) setValidationError(null);
              }}
              className="mt-0.5 rounded border-border"
              required
            />
            <label htmlFor={approveId} className="text-xs text-foreground cursor-pointer">
              I have reviewed the final comment text and approve posting it from my authenticated GitHub account.
            </label>
          </div>

          {validationError && (
            <p role="alert" className="text-xs text-destructive font-medium">
              {validationError}
            </p>
          )}

          {/* Actions */}
          <div className="flex flex-wrap items-center justify-between gap-3 pt-2">
            <button
              type="button"
              onClick={() => {
                setStep("generating");
                generateDraft({ regenerate: true });
              }}
              disabled={isGenerating || isPosting}
              className="flex items-center gap-1.5 px-3 py-2 text-sm border border-border rounded-md hover:bg-muted transition-colors disabled:opacity-50"
            >
              <RefreshCw className="w-3.5 h-3.5" aria-hidden="true" />
              Regenerate
            </button>

            <div className="flex gap-2">
              <button
                type="button"
                onClick={onClose}
                className="px-4 py-2 text-sm border border-border rounded-md hover:bg-muted transition-colors"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={isPosting}
                className="px-4 py-2 text-sm bg-primary text-primary-foreground rounded-md hover:bg-primary/90 transition-colors font-medium disabled:opacity-50"
              >
                Approve &amp; Post Comment
              </button>
            </div>
          </div>
        </form>
      )}

      {/* Posting */}
      {step === "posting" && (
        <div className="flex items-center gap-3 py-8 justify-center">
          <Loader2 className="w-5 h-5 animate-spin text-primary" aria-hidden="true" />
          <span className="text-sm text-muted-foreground">
            Verifying issue state and posting to GitHub…
          </span>
        </div>
      )}

      {/* Posted */}
      {step === "posted" && (
        <div className="text-center py-4 space-y-4">
          <CheckCircle2 className="w-10 h-10 text-green-500 mx-auto" aria-hidden="true" />
          <div>
            <p className="font-medium mb-1">Comment posted to GitHub!</p>
            <p className="text-sm text-muted-foreground">
              Saved posting metadata and comment audit record.
            </p>
          </div>
          {draft?.final_comment && (
            <div className="text-left bg-muted/40 border border-border rounded-md p-3 text-xs whitespace-pre-wrap">
              {draft.final_comment}
            </div>
          )}
          <div className="flex items-center justify-center gap-3 pt-1">
            {draft?.posted_comment_url && (
              <a
                href={draft.posted_comment_url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 px-4 py-2 text-sm border border-border rounded-md hover:bg-muted transition-colors"
              >
                View on GitHub
                <ExternalLink className="w-3.5 h-3.5" aria-hidden="true" />
              </a>
            )}
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 text-sm bg-primary text-primary-foreground rounded-md hover:bg-primary/90 transition-colors"
            >
              Done
            </button>
          </div>
        </div>
      )}

      {/* Error */}
      {step === "error" && (
        <div className="text-center py-4 space-y-4">
          <AlertTriangle className="w-10 h-10 text-destructive mx-auto" aria-hidden="true" />
          <div>
            <p className="font-medium mb-1">Could not complete request</p>
            <p role="alert" className="text-sm text-muted-foreground">
              {errorMessage}
            </p>
          </div>
          <div className="flex justify-center gap-2">
            {needsGithubReconnect && (
              <button
                type="button"
                disabled={isReconnecting}
                onClick={async () => {
                  setIsReconnecting(true);
                  try {
                    const res = await api.auth.getLoginUrl();
                    window.location.href = res.data.authorization_url;
                  } catch {
                    setIsReconnecting(false);
                  }
                }}
                className="px-4 py-2 text-sm bg-primary text-primary-foreground rounded-md hover:bg-primary/90 font-medium disabled:opacity-50"
              >
                {isReconnecting ? "Redirecting..." : "Reconnect GitHub"}
              </button>
            )}
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 text-sm border border-border rounded-md hover:bg-muted"
            >
              Close
            </button>
          </div>
        </div>
      )}
    </dialog>
  );
}
