"use client";

import { useState } from "react";
import { Brain, Loader2, ChevronDown, ChevronUp, AlertCircle } from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type AIAnalysis } from "@/lib/api";
import { DifficultyBadge } from "./DifficultyBadge";
import { cn } from "@/lib/utils";

interface Props {
  issueId: string;
}

export function AIAnalysisPanel({ issueId }: Props) {
  const [expanded, setExpanded] = useState(false);
  const queryClient = useQueryClient();

  const { data: analysis, isLoading } = useQuery({
    queryKey: ["issue-analysis", issueId],
    queryFn: () => api.issues.getAnalysis(issueId).then((r) => r.data),
  });

  const { mutate: triggerAnalysis, isPending } = useMutation({
    mutationFn: () => api.issues.analyze(issueId),
    onSuccess: () => {
      setTimeout(() => {
        queryClient.invalidateQueries({ queryKey: ["issue-analysis", issueId] });
      }, 3000);
    },
  });

  if (isLoading) {
    return (
      <div className="flex items-center gap-2 text-sm text-muted-foreground p-3">
        <Loader2 className="w-4 h-4 animate-spin" />
        Loading analysis...
      </div>
    );
  }

  if (!analysis) {
    return (
      <div className="border border-border rounded-lg p-4 bg-muted/30">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2 text-sm text-muted-foreground">
            <Brain className="w-4 h-4" />
            No AI analysis yet
          </div>
          <button
            onClick={() => triggerAnalysis()}
            disabled={isPending}
            className="flex items-center gap-1.5 text-xs font-medium text-primary hover:text-primary/80 disabled:opacity-50"
          >
            {isPending ? <Loader2 className="w-3 h-3 animate-spin" /> : null}
            {isPending ? "Analyzing..." : "Analyze with AI"}
          </button>
        </div>
        {isPending && (
          <p className="mt-2 text-xs text-muted-foreground">
            Analysis is running in the background. Refresh in a moment.
          </p>
        )}
      </div>
    );
  }

  return (
    <div className="border border-border rounded-lg bg-card">
      {/* Header */}
      <button
        onClick={() => setExpanded(!expanded)}
        className="w-full flex items-center justify-between p-4 text-left"
      >
        <div className="flex items-center gap-2">
          <Brain className="w-4 h-4 text-primary" />
          <span className="text-sm font-medium">AI Analysis</span>
          {analysis.difficulty_estimate && (
            <DifficultyBadge level={analysis.difficulty_estimate} />
          )}
          {analysis.confidence_score !== null && (
            <span className="text-xs text-muted-foreground">
              {Math.round((analysis.confidence_score ?? 0) * 100)}% confidence
            </span>
          )}
          <span className="text-xs text-amber-600 dark:text-amber-400 flex items-center gap-1">
            <AlertCircle className="w-3 h-3" />
            Advisory only
          </span>
        </div>
        {expanded ? (
          <ChevronUp className="w-4 h-4 text-muted-foreground" />
        ) : (
          <ChevronDown className="w-4 h-4 text-muted-foreground" />
        )}
      </button>

      {expanded && (
        <div className="px-4 pb-4 space-y-4 border-t border-border pt-4">
          {analysis.plain_explanation && (
            <Section title="What this issue is about">
              <p className="text-sm text-foreground">{analysis.plain_explanation}</p>
            </Section>
          )}

          {analysis.expected_outcome && (
            <Section title="Expected outcome">
              <p className="text-sm text-foreground">{analysis.expected_outcome}</p>
            </Section>
          )}

          {analysis.skills_required && analysis.skills_required.length > 0 && (
            <Section title="Skills required">
              <div className="flex flex-wrap gap-1.5">
                {analysis.skills_required.map((skill) => (
                  <span
                    key={skill}
                    className="px-2 py-0.5 bg-secondary text-secondary-foreground text-xs rounded-md"
                  >
                    {skill}
                  </span>
                ))}
              </div>
            </Section>
          )}

          {analysis.implementation_approach && (
            <Section title="Implementation approach">
              <p className="text-sm text-foreground whitespace-pre-line">
                {analysis.implementation_approach}
              </p>
            </Section>
          )}

          {analysis.files_to_investigate && analysis.files_to_investigate.length > 0 && (
            <Section title="Files to investigate">
              <ul className="space-y-1">
                {analysis.files_to_investigate.map((f) => (
                  <li key={f} className="text-sm font-mono text-primary">
                    {f}
                  </li>
                ))}
              </ul>
            </Section>
          )}

          {analysis.complexity_assessment && (
            <Section title="Complexity & blockers">
              <p className="text-sm text-foreground">{analysis.complexity_assessment}</p>
            </Section>
          )}
        </div>
      )}
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div>
      <h4 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground mb-1.5">
        {title}
      </h4>
      {children}
    </div>
  );
}
