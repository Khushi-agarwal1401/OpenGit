"use client";

import { useRef, useState, type KeyboardEvent } from "react";
import {
  AlertTriangle,
  ArrowUpRight,
  CheckCircle2,
  GitMerge,
  Lock,
  Sparkles,
  Tag,
  Trophy,
} from "lucide-react";

type ProgramId = "nsoc" | "wocs";
type LabelScenario = "level 1" | "level 2" | "level 3" | "conflict";

interface ProgramMeta {
  id: ProgramId;
  cohort: string;
  repo: string;
  basePoints: number;
  baseRank: number;
  weights: Record<Exclude<LabelScenario, "conflict">, number>;
  peers: Array<{ handle: string; pts: number }>;
}

const PROGRAMS: Record<ProgramId, ProgramMeta> = {
  nsoc: {
    id: "nsoc",
    cohort: "NSOC 2026",
    repo: "null-setters/core-engine",
    basePoints: 28,
    baseRank: 18,
    weights: {
      "level 1": 3,
      "level 2": 5,
      "level 3": 10,
    },
    peers: [
      { handle: "arjun-dev", pts: 37 },
      { handle: "maya-codes", pts: 32 },
      { handle: "rohan-oss", pts: 29 },
    ],
  },
  wocs: {
    id: "wocs",
    cohort: "WOCS 2026",
    repo: "winter-oss/cli-toolkit",
    basePoints: 34,
    baseRank: 14,
    weights: {
      "level 1": 2,
      "level 2": 5,
      "level 3": 11,
    },
    peers: [
      { handle: "tara-sharma", pts: 44 },
      { handle: "dev-kulkarni", pts: 38 },
      { handle: "neha-git", pts: 35 },
    ],
  },
};

interface ScenarioDetail {
  id: LabelScenario;
  buttonLabel: string;
  issueNumber: string;
  issueTitle: string;
  prNumber: string;
  commitSha: string;
  aiSummary: string;
  aiEstimate: string;
  draftSnippet: string;
  labels: string[];
}

const SCENARIOS: Record<LabelScenario, ScenarioDetail> = {
  "level 1": {
    id: "level 1",
    buttonLabel: "level 1",
    issueNumber: "#119",
    issueTitle: "Add keyboard focus styles to repository filter chips",
    prNumber: "PR #204",
    commitSha: "4c8e12a",
    aiSummary:
      "Single stylesheet update in filter controls; clean test coverage via component spec.",
    aiEstimate: "Advisory: small scope (1 file)",
    draftSnippet:
      "I can update the focus-visible ring tokens on the filter bar and verify keyboard tab order.",
    labels: ["level 1"],
  },
  "level 2": {
    id: "level 2",
    buttonLabel: "level 2",
    issueNumber: "#142",
    issueTitle: "Add exponential retry backoff for webhook delivery queue",
    prNumber: "PR #219",
    commitSha: "9f4c2a1",
    aiSummary:
      "Touches Celery retry policy in webhooks queue; unit-testable with mocked Redis.",
    aiEstimate: "Advisory: moderate scope (2 files)",
    draftSnippet:
      "I traced the webhook retry handler and can add capped backoff with unit tests.",
    labels: ["level 2"],
  },
  "level 3": {
    id: "level 3",
    buttonLabel: "level 3",
    issueNumber: "#187",
    issueTitle: "Support incremental diff parsing across nested monorepos",
    prNumber: "PR #241",
    commitSha: "3d8e7b4",
    aiSummary:
      "Requires streaming parser state across workspace manifests and regression fixtures.",
    aiEstimate: "Advisory: deep refactor (5 files)",
    draftSnippet:
      "I mapped out the manifest walker and would like to implement incremental AST diffing.",
    labels: ["level 3"],
  },
  conflict: {
    id: "conflict",
    buttonLabel: "conflict",
    issueNumber: "#195",
    issueTitle: "Refactor token refresh lock during concurrent webhook bursts",
    prNumber: "PR #248",
    commitSha: "7a1d90e",
    aiSummary:
      "Multiple difficulty labels detected on GitHub issue; deterministic scorer halts auto-award.",
    aiEstimate: "Advisory: flagged for maintainer review",
    draftSnippet:
      "Maintainers will resolve the conflicting level labels before points are committed.",
    labels: ["level 1", "level 2"],
  },
};

const TABS: ProgramId[] = ["nsoc", "wocs"];
const SCENARIO_KEYS: LabelScenario[] = [
  "level 1",
  "level 2",
  "level 3",
  "conflict",
];

export function LedgerSpecimen() {
  const [selectedProgram, setSelectedProgram] = useState<ProgramId>("nsoc");
  const [scenario, setScenario] = useState<LabelScenario>("level 2");
  const tabRefs = useRef<Record<ProgramId, HTMLButtonElement | null>>({
    nsoc: null,
    wocs: null,
  });

  const program = PROGRAMS[selectedProgram];
  const detail = SCENARIOS[scenario];
  const isConflict = scenario === "conflict";
  const awardedPoints = isConflict
    ? 0
    : program.weights[scenario as Exclude<LabelScenario, "conflict">];
  const nextPoints = program.basePoints + awardedPoints;

  const leaderboardRows = [
    ...program.peers.map((peer) => ({
      handle: peer.handle,
      pts: peer.pts,
      isYou: false,
    })),
    { handle: "you (demo)", pts: nextPoints, isYou: true },
  ].sort((a, b) => b.pts - a.pts);

  const youIndex = leaderboardRows.findIndex((row) => row.isYou);
  const simulatedRank = program.baseRank - (3 - youIndex);

  const handleTabKeyDown = (
    event: KeyboardEvent<HTMLButtonElement>,
    index: number
  ) => {
    let nextTab: ProgramId | null = null;
    if (event.key === "ArrowRight") {
      nextTab = TABS[(index + 1) % TABS.length];
    } else if (event.key === "ArrowLeft") {
      nextTab = TABS[(index - 1 + TABS.length) % TABS.length];
    }
    if (nextTab) {
      event.preventDefault();
      setSelectedProgram(nextTab);
      tabRefs.current[nextTab]?.focus();
    }
  };

  return (
    <section
      aria-label="Interactive contribution scoring workbench"
      className="workbench-frame overflow-hidden rounded-2xl border border-border bg-card text-card-foreground"
    >
      {/* Top window bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border bg-muted/50 px-4 pt-2 sm:px-6">
        <div className="flex items-center gap-2 pb-2">
          <span
            className="h-2.5 w-2.5 rounded-full bg-rose-500/70"
            aria-hidden="true"
          />
          <span
            className="h-2.5 w-2.5 rounded-full bg-amber-500/70"
            aria-hidden="true"
          />
          <span
            className="h-2.5 w-2.5 rounded-full bg-emerald-500/70"
            aria-hidden="true"
          />
          <span className="ml-2 font-mono text-xs text-muted-foreground">
            opengit-workbench · sample simulator
          </span>
        </div>

        <div
          role="tablist"
          aria-label="Select program cohort"
          className="workbench-tablist flex items-center gap-1"
        >
          {TABS.map((tabId, index) => {
            const isSelected = selectedProgram === tabId;
            return (
              <button
                key={tabId}
                ref={(el) => {
                  tabRefs.current[tabId] = el;
                }}
                id={`specimen-tab-${tabId}`}
                role="tab"
                type="button"
                aria-selected={isSelected}
                tabIndex={isSelected ? 0 : -1}
                onClick={() => setSelectedProgram(tabId)}
                onKeyDown={(e) => handleTabKeyDown(e, index)}
                translate="no"
                className={`workbench-tab min-h-[44px] cursor-pointer touch-manipulation px-3.5 font-mono text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${
                  isSelected
                    ? "text-foreground"
                    : "text-muted-foreground hover:text-foreground"
                }`}
              >
                {PROGRAMS[tabId].cohort}
              </button>
            );
          })}
        </div>
      </div>

      {/* Interactive 3-pane workbench */}
      <div
        id={`specimen-panel-${program.id}`}
        role="tabpanel"
        aria-labelledby={`specimen-tab-${program.id}`}
        tabIndex={0}
        className="grid grid-cols-1 divide-y divide-border focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring lg:grid-cols-12 lg:divide-x lg:divide-y-0"
      >
        {/* Pane 1: Issue & Label Picker */}
        <div className="flex flex-col justify-between gap-4 p-5 lg:col-span-4">
          <div className="space-y-3">
            <div className="flex items-center justify-between gap-2">
              <span className="font-mono text-xs font-semibold text-muted-foreground">
                1. Issue &amp; Maintainer Label
              </span>
              <span
                className="truncate font-mono text-xs text-primary"
                translate="no"
              >
                {detail.issueNumber}
              </span>
            </div>

            <div
              role="group"
              aria-label="Simulate maintainer GitHub label"
              className="grid grid-cols-2 gap-1.5"
            >
              {SCENARIO_KEYS.map((key) => {
                const active = scenario === key;
                const isConflictBtn = key === "conflict";
                return (
                  <button
                    key={key}
                    type="button"
                    aria-pressed={active}
                    onClick={() => setScenario(key)}
                    translate="no"
                    className={`min-h-[44px] cursor-pointer touch-manipulation rounded-lg border px-3 font-mono text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${
                      active
                        ? isConflictBtn
                          ? "border-amber-600/60 bg-amber-500/15 text-amber-800 dark:text-amber-300"
                          : "border-primary bg-primary text-primary-foreground"
                        : "border-border bg-background text-muted-foreground hover:border-foreground/30 hover:text-foreground"
                    }`}
                  >
                    {SCENARIOS[key].buttonLabel}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="space-y-2.5 rounded-xl border border-border bg-background/80 p-3.5">
            <div className="flex flex-wrap items-center justify-between gap-1.5">
              <span
                className="truncate font-mono text-xs text-muted-foreground"
                translate="no"
              >
                {program.repo}
              </span>
              <div className="flex flex-wrap gap-1">
                {detail.labels.map((lbl) => (
                  <span
                    key={lbl}
                    className="inline-flex items-center gap-1 rounded border border-amber-500/35 bg-amber-500/10 px-2 py-0.5 font-mono text-xs font-medium text-amber-800 dark:text-amber-300"
                  >
                    <Tag className="h-3 w-3" aria-hidden="true" />
                    <span translate="no">{lbl}</span>
                  </span>
                ))}
              </div>
            </div>
            <p className="text-sm font-semibold leading-snug text-foreground text-pretty">
              {detail.issueTitle}
            </p>
          </div>
        </div>

        {/* Pane 2: AI Brief & Signed Webhook */}
        <div className="flex flex-col justify-between gap-4 bg-muted/20 p-5 lg:col-span-4">
          <div className="space-y-3">
            <div className="flex items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 font-mono text-xs font-semibold text-foreground">
                <Sparkles className="h-3.5 w-3.5 text-primary" aria-hidden="true" />
                2. AI Brief &amp; Webhook
              </span>
              <span className="rounded border border-border bg-background px-2 py-0.5 font-mono text-xs text-muted-foreground">
                Advisory
              </span>
            </div>

            <div className="space-y-2 rounded-xl border border-border bg-background/80 p-3.5">
              <p className="text-xs leading-relaxed text-muted-foreground text-pretty">
                {detail.aiSummary}
              </p>
              <p className="font-mono text-xs font-medium text-foreground/85">
                {detail.aiEstimate}
              </p>
              <p className="border-t border-border pt-2 font-mono text-xs text-muted-foreground">
                “{detail.draftSnippet}”
              </p>
            </div>
          </div>

          <div className="flex items-center justify-between gap-3 rounded-xl border border-border bg-card px-3.5 py-2.5">
            <div className="flex min-w-0 items-center gap-2.5">
              <GitMerge
                className="h-4 w-4 shrink-0 text-emerald-700 dark:text-emerald-400"
                aria-hidden="true"
              />
              <div className="min-w-0">
                <p className="truncate text-xs font-semibold text-foreground">
                  <span className="font-mono" translate="no">
                    {detail.prNumber}
                  </span>{" "}
                  Merged
                </p>
                <p
                  className="truncate font-mono text-xs text-muted-foreground"
                  translate="no"
                >
                  HMAC-SHA256 verified
                </p>
              </div>
            </div>
            <span
              className="shrink-0 rounded border border-border bg-background px-2 py-0.5 font-mono text-xs text-muted-foreground"
              translate="no"
            >
              {detail.commitSha}
            </span>
          </div>
        </div>

        {/* Pane 3: Deterministic Award & Live Standings */}
        <div className="flex flex-col justify-between gap-4 p-5 lg:col-span-4">
          <div className="space-y-3" aria-live="polite">
            <div className="flex items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 font-mono text-xs font-semibold text-foreground">
                <Trophy className="h-3.5 w-3.5 text-primary" aria-hidden="true" />
                3. {program.cohort} Standings
              </span>
              {isConflict ? (
                <span className="inline-flex items-center gap-1 rounded-md border border-amber-600/35 bg-amber-500/15 px-2.5 py-1 font-mono text-xs font-semibold tabular-nums text-amber-800 dark:text-amber-300">
                  <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                  Held (0 pts)
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 rounded-md border border-emerald-600/35 bg-emerald-600/10 px-2.5 py-1 font-mono text-xs font-semibold tabular-nums text-emerald-800 dark:text-emerald-300">
                  <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />+
                  {awardedPoints} pts
                </span>
              )}
            </div>

            <ul className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-background/80">
              {leaderboardRows.map((entry, idx) => {
                const rowRank = program.baseRank - (3 - idx);
                return (
                  <li
                    key={entry.handle}
                    className={`flex items-center justify-between gap-2 px-3 py-2 text-xs transition-colors ${
                      entry.isYou
                        ? isConflict
                          ? "bg-amber-500/10 font-semibold text-foreground"
                          : "bg-primary/10 font-semibold text-foreground"
                        : "text-muted-foreground"
                    }`}
                  >
                    <span className="flex min-w-0 items-center gap-2">
                      <span className="w-6 font-mono tabular-nums">
                        #{rowRank}
                      </span>
                      <span className="truncate font-mono" translate="no">
                        {entry.handle}
                      </span>
                    </span>
                    <span className="shrink-0 font-mono tabular-nums text-foreground">
                      {entry.pts} pts
                    </span>
                  </li>
                );
              })}
            </ul>
          </div>

          <div className="flex items-center justify-between gap-2 border-t border-border pt-3 text-xs text-muted-foreground">
            <span className="inline-flex items-center gap-1.5">
              {isConflict ? (
                <>
                  <AlertTriangle
                    className="h-3.5 w-3.5 text-amber-700 dark:text-amber-400"
                    aria-hidden="true"
                  />
                  <span>Flagged for manual review</span>
                </>
              ) : (
                <>
                  <Lock
                    className="h-3.5 w-3.5 text-primary"
                    aria-hidden="true"
                  />
                  <span>Immutable award</span>
                </>
              )}
            </span>
            <span className="inline-flex items-center gap-1 font-mono font-semibold tabular-nums text-foreground">
              <ArrowUpRight className="h-3.5 w-3.5 text-primary" aria-hidden="true" />
              Rank #{simulatedRank}
            </span>
          </div>
        </div>
      </div>
    </section>
  );
}
