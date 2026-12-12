import Link from "next/link";
import {
  AlertTriangle,
  CheckCircle2,
  FolderGit2,
  GitBranch,
  GitMerge,
  GitPullRequest,
  Github,
  Globe,
  Lock,
  ShieldCheck,
  Sparkles,
  Trophy,
  Webhook,
} from "lucide-react";
import { LandingHeader } from "@/components/landing/LandingHeader";
import { LedgerSpecimen } from "@/components/landing/LedgerSpecimen";
import { SpotlightCard } from "@/components/landing/SpotlightCard";

const WORKFLOW_STEPS = [
  {
    step: "01",
    branch: "main",
    title: "Connect GitHub & Enroll in Cohorts",
    description:
      "Sign in with GitHub OAuth, join NSOC or WOCS, or add any open-source program by pasting its official website URL.",
    detail: "Auto-discovers repositories and extracts level scoring tables.",
  },
  {
    step: "02",
    branch: "ai-brief",
    title: "Inspect Open Issues & Draft Requests",
    description:
      "Filter unassigned issues across verified repositories, run background AI feasibility analysis, and generate tailored assignment comments.",
    detail: "Review every draft before posting directly to GitHub.",
  },
  {
    step: "03",
    branch: "pr-sync",
    title: "Ship Pull Requests with Webhook Sync",
    description:
      "Open your PR on GitHub as usual. Signed webhooks track assignments, review state, and merge events automatically.",
    detail: "Zero manual spreadsheets or self-reported proof links.",
  },
  {
    step: "04",
    branch: "ledger",
    title: "Verify Awards on Program Leaderboards",
    description:
      "Each merged PR triggers deterministic scoring isolated per program and year, updating your contributor timeline and standings.",
    detail: "Conflicting difficulty labels are flagged for maintainer review.",
  },
];

const SCORING_ROWS = [
  {
    level: "Level 1",
    nsoc: 3,
    wocs: 2,
    rule: "Case-insensitive label match",
  },
  {
    level: "Level 2",
    nsoc: 5,
    wocs: 5,
    rule: "Trimmed whitespace match",
  },
  {
    level: "Level 3",
    nsoc: 10,
    wocs: 11,
    rule: "Awarded once on PR merge",
  },
];

const QUEUE_ROWS = [
  {
    queue: "webhooks",
    role: "Validates HMAC-SHA256 signatures and computes awards",
  },
  {
    queue: "analysis",
    role: "Runs background AI issue scoping and assignment drafts",
  },
  {
    queue: "sync",
    role: "Refreshes repository verification and open issue catalogs",
  },
];

const REPO_STATUS_SAMPLES = [
  {
    repo: "null-setters/core-engine",
    status: "Verified",
    tone: "ok" as const,
  },
  {
    repo: "winter-oss/legacy-docs",
    status: "Issues Off",
    tone: "warn" as const,
  },
];

export default function LandingPage() {
  return (
    <div className="min-h-dvh overflow-x-hidden bg-background text-foreground">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded-md focus:bg-primary focus:px-4 focus:py-2.5 focus:text-sm focus:font-medium focus:text-primary-foreground focus:outline-none focus:ring-2 focus:ring-ring"
      >
        Skip to main content
      </a>

      <LandingHeader />

      <main id="main-content">
        {/* Monumental Hero + Full-Width Interactive Workbench */}
        <section className="hero-horizon border-b border-border">
          <div className="mx-auto max-w-6xl px-4 pb-16 pt-14 sm:px-6 sm:pb-24 sm:pt-20">
            <div className="mx-auto max-w-3xl text-center">
              <p className="inline-flex items-center gap-2 rounded-full border border-border bg-card/90 px-4 py-1.5 text-xs font-medium text-muted-foreground shadow-sm">
                <GitPullRequest
                  className="h-3.5 w-3.5 text-primary"
                  aria-hidden="true"
                />
                <span>
                  Built for{" "}
                  <span
                    translate="no"
                    className="font-mono font-semibold text-foreground"
                  >
                    NSOC
                  </span>{" "}
                  and{" "}
                  <span
                    translate="no"
                    className="font-mono font-semibold text-foreground"
                  >
                    WOCS
                  </span>{" "}
                  Open-Source Cohorts
                </span>
              </p>

              <h1 className="mt-6 font-display text-balance text-4xl font-bold tracking-[-0.035em] text-foreground sm:text-5xl lg:text-[4.25rem] lg:leading-[1.03]">
                Track Open-Source Contributions Without Guesswork
              </h1>

              <p className="mx-auto mt-5 max-w-[56ch] text-pretty text-base leading-relaxed text-muted-foreground sm:text-lg">
                <span translate="no">OpenGit</span> connects your GitHub
                account to seasonal open-source programs. Explore unassigned
                issues, run advisory AI briefings, and verify immutable point
                awards when pull requests merge.
              </p>

              <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
                <Link
                  href="/auth/login"
                  className="inline-flex min-h-[44px] touch-manipulation items-center justify-center gap-2 rounded-lg bg-primary px-6 py-2.5 text-sm font-semibold text-primary-foreground transition-colors hover:bg-primary/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
                >
                  <Github className="h-4 w-4" aria-hidden="true" />
                  <span>Continue with GitHub</span>
                </Link>

                <Link
                  href="/dashboard"
                  className="inline-flex min-h-[44px] touch-manipulation items-center justify-center gap-2 rounded-lg border border-border bg-card px-6 py-2.5 text-sm font-medium text-foreground transition-colors hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
                >
                  <span>Open Dashboard</span>
                </Link>
              </div>

              <dl className="mx-auto mt-10 grid max-w-2xl grid-cols-1 gap-4 border-t border-border/80 pt-6 sm:grid-cols-3">
                <div>
                  <dt className="text-xs font-medium text-muted-foreground">
                    Webhook Verification
                  </dt>
                  <dd
                    className="mt-1 font-mono text-sm font-semibold text-foreground"
                    translate="no"
                  >
                    HMAC-SHA256
                  </dd>
                </div>
                <div>
                  <dt className="text-xs font-medium text-muted-foreground">
                    Scoring Authority
                  </dt>
                  <dd className="mt-1 font-mono text-sm font-semibold text-foreground">
                    Maintainer Labels
                  </dd>
                </div>
                <div>
                  <dt className="text-xs font-medium text-muted-foreground">
                    Leaderboard Scope
                  </dt>
                  <dd className="mt-1 font-mono text-sm font-semibold text-foreground">
                    Per Program &amp; Year
                  </dd>
                </div>
              </dl>
            </div>

            {/* Full-Width Interactive 3-Pane Workbench */}
            <div className="mt-12">
              <LedgerSpecimen />
            </div>
          </div>
        </section>

        {/* Asymmetric 12-column Capabilities Bento with Pointer Spotlight */}
        <section
          id="architecture"
          aria-labelledby="architecture-heading"
          className="scroll-mt-20 scroll-reveal mx-auto max-w-6xl px-4 py-16 sm:px-6 sm:py-24"
        >
          <div className="max-w-2xl space-y-3">
            <h2
              id="architecture-heading"
              className="font-display text-balance text-2xl font-bold tracking-[-0.025em] text-foreground sm:text-3xl"
            >
              Deterministic Scoring Paired With Practical Issue Intelligence
            </h2>
            <p className="text-pretty text-sm leading-relaxed text-muted-foreground sm:text-base">
              Contributors get faster issue triage and draft assistance while
              program maintainers keep strict, auditable scoring rules.
            </p>
          </div>

          <div className="mt-10 grid grid-cols-1 gap-4 lg:grid-cols-12">
            {/* Wide Panel A: AI Analysis & Draft Preview */}
            <SpotlightCard className="lg:col-span-7">
              <div className="space-y-3">
                <div className="inline-flex h-10 w-10 items-center justify-center rounded-lg border border-primary/25 bg-primary/10 text-primary">
                  <Sparkles className="h-5 w-5" aria-hidden="true" />
                </div>
                <h3 className="font-display text-lg font-semibold text-foreground">
                  Advisory AI Issue Briefings &amp; Assignment Drafts
                </h3>
                <p className="max-w-[56ch] text-sm leading-relaxed text-muted-foreground text-pretty">
                  Analyze any unassigned open issue in the background before
                  claiming it. Generate an editable assignment request draft and
                  post to GitHub only after you review it.
                </p>
              </div>

              <div className="space-y-3 rounded-xl border border-border bg-background/90 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-2.5">
                  <span className="font-mono text-xs font-semibold text-foreground">
                    Assignment Request Draft
                  </span>
                  <span className="rounded border border-border bg-muted/60 px-2 py-0.5 font-mono text-xs text-muted-foreground">
                    Advisory Only
                  </span>
                </div>
                <p className="font-mono text-xs leading-relaxed text-muted-foreground">
                  “I traced the webhook retry handler and can add exponential
                  backoff with unit tests. May I take this issue?”
                </p>
              </div>
            </SpotlightCard>

            {/* Compact Panel B: Celery Queue Architecture */}
            <SpotlightCard className="lg:col-span-5">
              <div className="space-y-3">
                <div className="inline-flex h-10 w-10 items-center justify-center rounded-lg border border-border bg-muted/60 text-primary">
                  <Webhook className="h-5 w-5" aria-hidden="true" />
                </div>
                <h3 className="font-display text-lg font-semibold text-foreground">
                  Dedicated Three-Queue Processing
                </h3>
                <p className="text-sm leading-relaxed text-muted-foreground text-pretty">
                  Webhook awards, background AI analysis, and GitHub catalog
                  sync run on isolated worker queues backed by Redis
                  deduplication.
                </p>
              </div>

              <ul className="divide-y divide-border rounded-xl border border-border bg-background/90">
                {QUEUE_ROWS.map((item) => (
                  <li
                    key={item.queue}
                    className="flex items-start gap-3 px-3.5 py-2.5 text-xs"
                  >
                    <span
                      className="mt-0.5 shrink-0 rounded bg-primary/10 px-2 py-0.5 font-mono font-semibold text-primary"
                      translate="no"
                    >
                      {item.queue}
                    </span>
                    <span className="text-muted-foreground">{item.role}</span>
                  </li>
                ))}
              </ul>
            </SpotlightCard>

            {/* Compact Panel C: Security & Ledger Integrity */}
            <SpotlightCard className="lg:col-span-5">
              <div className="space-y-3">
                <div className="inline-flex h-10 w-10 items-center justify-center rounded-lg border border-border bg-muted/60 text-primary">
                  <ShieldCheck className="h-5 w-5" aria-hidden="true" />
                </div>
                <h3 className="font-display text-lg font-semibold text-foreground">
                  Immutable Awards &amp; Encrypted Auth
                </h3>
                <p className="text-sm leading-relaxed text-muted-foreground text-pretty">
                  Built with strict database constraints so historical records
                  stay tamper-proof across rule changes and token rotations.
                </p>
              </div>

              <ul className="space-y-2.5 border-t border-border pt-4 text-xs text-muted-foreground">
                <li className="flex items-start gap-2">
                  <Lock
                    className="mt-0.5 h-3.5 w-3.5 shrink-0 text-primary"
                    aria-hidden="true"
                  />
                  <span>
                    GitHub tokens encrypted with Fernet at rest; HttpOnly
                    cookies only
                  </span>
                </li>
                <li className="flex items-start gap-2">
                  <CheckCircle2
                    className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-700 dark:text-emerald-400"
                    aria-hidden="true"
                  />
                  <span>
                    One award per issue enforced via PostgreSQL unique
                    constraint
                  </span>
                </li>
                <li className="flex items-start gap-2">
                  <GitMerge
                    className="mt-0.5 h-3.5 w-3.5 shrink-0 text-primary"
                    aria-hidden="true"
                  />
                  <span>
                    Rule edits apply forward only without altering past awards
                  </span>
                </li>
              </ul>
            </SpotlightCard>

            {/* Wide Panel D: URL Program Discovery */}
            <SpotlightCard id="programs" className="scroll-mt-20 lg:col-span-7">
              <div className="space-y-3">
                <div className="inline-flex h-10 w-10 items-center justify-center rounded-lg border border-primary/25 bg-primary/10 text-primary">
                  <Globe className="h-5 w-5" aria-hidden="true" />
                </div>
                <h3 className="font-display text-lg font-semibold text-foreground">
                  Bring Any Open-Source Program by URL
                </h3>
                <p className="max-w-[56ch] text-sm leading-relaxed text-muted-foreground text-pretty">
                  Participating beyond NSOC and WOCS? Paste a program’s website
                  URL to preview its project catalog, verify GitHub repository
                  health, and import its difficulty weights automatically.
                </p>
              </div>

              <div className="space-y-3 rounded-xl border border-border bg-background/90 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-mono text-xs text-muted-foreground">
                    Repository Verification Snapshot
                  </span>
                  <Link
                    href="/projects"
                    className="inline-flex min-h-[44px] items-center rounded-md px-2 text-xs font-semibold text-primary transition-colors hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    Browse Programs
                  </Link>
                </div>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {REPO_STATUS_SAMPLES.map((item) => (
                    <div
                      key={item.repo}
                      className="flex items-center justify-between gap-2 rounded-lg border border-border bg-card px-3 py-2"
                    >
                      <span
                        className="min-w-0 truncate font-mono text-xs text-foreground"
                        translate="no"
                      >
                        {item.repo}
                      </span>
                      {item.tone === "ok" ? (
                        <span className="inline-flex shrink-0 items-center gap-1 rounded border border-emerald-600/30 bg-emerald-600/10 px-2 py-0.5 text-xs font-medium text-emerald-800 dark:text-emerald-300">
                          <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                          <span>{item.status}</span>
                        </span>
                      ) : (
                        <span className="inline-flex shrink-0 items-center gap-1 rounded border border-amber-600/30 bg-amber-500/10 px-2 py-0.5 text-xs font-medium text-amber-800 dark:text-amber-300">
                          <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                          <span>{item.status}</span>
                        </span>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            </SpotlightCard>
          </div>
        </section>

        {/* Chronological Workflow with Bespoke SVG Git Topology */}
        <section
          id="workflow"
          aria-labelledby="workflow-heading"
          className="scroll-mt-20 scroll-reveal border-y border-border bg-card/40"
        >
          <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6 sm:py-24">
            <div className="grid grid-cols-1 gap-10 lg:grid-cols-12 lg:gap-12">
              <div className="space-y-5 lg:sticky lg:top-24 lg:col-span-4 lg:self-start">
                <h2
                  id="workflow-heading"
                  className="font-display text-balance text-2xl font-bold tracking-[-0.025em] text-foreground sm:text-3xl"
                >
                  From Open Issue to Verified Award
                </h2>
                <p className="text-pretty text-sm leading-relaxed text-muted-foreground sm:text-base">
                  Every stage keeps GitHub as the canonical source of work while
                  removing manual tracking across seasonal cohorts.
                </p>

                <div className="rounded-xl border border-border bg-card p-4 space-y-3">
                  <p className="font-mono text-xs font-semibold text-foreground">
                    Pipeline Topology
                  </p>
                  <div className="space-y-2 text-xs text-muted-foreground">
                    <div className="flex items-center gap-2">
                      <GitBranch
                        className="h-3.5 w-3.5 text-primary"
                        aria-hidden="true"
                      />
                      <span className="font-mono" translate="no">
                        main → ai-brief → pr-sync
                      </span>
                    </div>
                    <div className="flex items-center gap-2">
                      <FolderGit2
                        className="h-3.5 w-3.5 text-primary"
                        aria-hidden="true"
                      />
                      <span>Verified repos with active webhooks</span>
                    </div>
                    <div className="flex items-center gap-2">
                      <Trophy
                        className="h-3.5 w-3.5 text-emerald-700 dark:text-emerald-400"
                        aria-hidden="true"
                      />
                      <span>Isolated program-year leaderboards</span>
                    </div>
                  </div>
                </div>
              </div>

              <div className="relative lg:col-span-8">
                <svg
                  aria-hidden="true"
                  className="pointer-events-none absolute left-6 top-8 hidden h-[calc(100%-4rem)] w-6 sm:block"
                  viewBox="0 0 24 400"
                  preserveAspectRatio="none"
                >
                  <line
                    x1="12"
                    y1="0"
                    x2="12"
                    y2="400"
                    stroke="currentColor"
                    strokeWidth="1.5"
                    strokeDasharray="4 4"
                    className="text-border"
                  />
                </svg>

                <ol className="space-y-4">
                  {WORKFLOW_STEPS.map((item) => (
                    <li
                      key={item.step}
                      className="relative grid grid-cols-1 gap-4 rounded-2xl border border-border bg-card p-6 sm:grid-cols-[3.75rem_1fr]"
                    >
                      <div className="flex items-center gap-2 sm:flex-col sm:items-center sm:justify-start">
                        <span className="relative z-10 inline-flex h-9 w-9 items-center justify-center rounded-full border border-primary/40 bg-background font-mono text-xs font-semibold tabular-nums text-primary">
                          {item.step}
                        </span>
                        <span
                          className="rounded border border-border bg-muted/50 px-1.5 py-0.5 font-mono text-xs text-muted-foreground sm:hidden"
                          translate="no"
                        >
                          {item.branch}
                        </span>
                      </div>

                      <div className="space-y-2">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <h3 className="font-display text-base font-semibold text-foreground">
                            {item.title}
                          </h3>
                          <span
                            className="hidden rounded border border-border bg-muted/50 px-2 py-0.5 font-mono text-xs text-muted-foreground sm:inline-block"
                            translate="no"
                          >
                            branch: {item.branch}
                          </span>
                        </div>
                        <p className="text-sm leading-relaxed text-muted-foreground text-pretty">
                          {item.description}
                        </p>
                        <p className="font-mono text-xs text-foreground/80">
                          {item.detail}
                        </p>
                      </div>
                    </li>
                  ))}
                </ol>
              </div>
            </div>
          </div>
        </section>

        {/* Scoring Matrix */}
        <section
          id="scoring-rules"
          aria-labelledby="scoring-heading"
          className="scroll-mt-20 scroll-reveal mx-auto max-w-6xl px-4 py-16 sm:px-6 sm:py-24"
        >
          <div className="grid grid-cols-1 gap-10 lg:grid-cols-12 lg:items-start">
            <div className="space-y-4 lg:col-span-7">
              <div>
                <h2
                  id="scoring-heading"
                  className="font-display text-balance text-2xl font-bold tracking-[-0.025em] text-foreground sm:text-3xl"
                >
                  Default Program Scoring Matrix
                </h2>
                <p className="mt-2 max-w-[58ch] text-pretty text-sm leading-relaxed text-muted-foreground">
                  Reference point weights for{" "}
                  <span translate="no">NSOC</span> and{" "}
                  <span translate="no">WOCS</span> cohorts. Program admins can
                  configure custom point rules per year without altering past
                  awards.
                </p>
              </div>

              <div className="overflow-x-auto rounded-2xl border border-border bg-card">
                <table className="w-full border-collapse text-left text-sm">
                  <thead>
                    <tr className="border-b border-border bg-muted/40 text-xs font-medium text-muted-foreground">
                      <th scope="col" className="px-4 py-3">
                        Difficulty Label
                      </th>
                      <th scope="col" className="px-4 py-3" translate="no">
                        NSOC
                      </th>
                      <th scope="col" className="px-4 py-3" translate="no">
                        WOCS
                      </th>
                      <th scope="col" className="px-4 py-3">
                        Evaluation Rule
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {SCORING_ROWS.map((row) => (
                      <tr key={row.level}>
                        <td className="px-4 py-3.5 font-mono font-medium text-foreground">
                          {row.level}
                        </td>
                        <td className="px-4 py-3.5 font-mono tabular-nums text-foreground">
                          <div className="flex items-center gap-2.5">
                            <span className="w-12">{row.nsoc} pts</span>
                            <span
                              aria-hidden="true"
                              className="hidden h-1.5 rounded-full bg-primary/80 sm:inline-block"
                              style={{ width: `${row.nsoc * 4}px` }}
                            />
                          </div>
                        </td>
                        <td className="px-4 py-3.5 font-mono tabular-nums text-foreground">
                          <div className="flex items-center gap-2.5">
                            <span className="w-12">{row.wocs} pts</span>
                            <span
                              aria-hidden="true"
                              className="hidden h-1.5 rounded-full bg-emerald-600/80 dark:bg-emerald-400/80 sm:inline-block"
                              style={{ width: `${row.wocs * 4}px` }}
                            />
                          </div>
                        </td>
                        <td className="px-4 py-3.5 text-muted-foreground">
                          {row.rule}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <p className="text-xs leading-relaxed text-muted-foreground">
                If an issue carries multiple conflicting difficulty labels,{" "}
                <span translate="no">OpenGit</span> flags the award for manual
                maintainer review instead of guessing.
              </p>
            </div>

            <aside className="space-y-5 rounded-2xl border border-border bg-card p-6 lg:col-span-5">
              <div className="inline-flex h-10 w-10 items-center justify-center rounded-lg border border-border bg-muted/60 text-primary">
                <Trophy className="h-5 w-5" aria-hidden="true" />
              </div>
              <div className="space-y-2">
                <h3 className="font-display text-xl font-bold tracking-tight text-foreground">
                  Separate Cohort Leaderboards
                </h3>
                <p className="text-sm leading-relaxed text-muted-foreground text-pretty">
                  <span translate="no">NSOC</span> and{" "}
                  <span translate="no">WOCS</span> scores never bleed into one
                  another. Each program year maintains its own rules, verified
                  repositories, and public standings.
                </p>
              </div>
              <div className="flex flex-wrap gap-3 border-t border-border pt-4">
                <Link
                  href="/leaderboard"
                  className="inline-flex min-h-[44px] touch-manipulation items-center justify-center rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-primary-foreground transition-colors hover:bg-primary/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  View Leaderboards
                </Link>
                <Link
                  href="/issues"
                  className="inline-flex min-h-[44px] touch-manipulation items-center justify-center rounded-lg border border-border bg-background px-4 py-2 text-sm font-medium text-foreground transition-colors hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  Explore Issues
                </Link>
              </div>
            </aside>
          </div>
        </section>

        {/* Bottom Conversion Band */}
        <section
          aria-labelledby="cta-heading"
          className="hero-horizon border-t border-border"
        >
          <div className="mx-auto flex max-w-6xl flex-col items-start justify-between gap-6 px-4 py-16 sm:px-6 md:flex-row md:items-center">
            <div className="space-y-2">
              <h2
                id="cta-heading"
                className="font-display text-balance text-2xl font-bold tracking-[-0.025em] text-foreground sm:text-3xl"
              >
                Start Tracking Your Season
              </h2>
              <p className="max-w-[54ch] text-pretty text-sm text-muted-foreground sm:text-base">
                Connect GitHub once to explore open issues, draft assignment
                requests, and monitor verified point awards across cohorts.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <Link
                href="/auth/login"
                className="inline-flex min-h-[44px] touch-manipulation items-center justify-center gap-2 rounded-lg bg-primary px-6 py-2.5 text-sm font-semibold text-primary-foreground transition-colors hover:bg-primary/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
              >
                <Github className="h-4 w-4" aria-hidden="true" />
                <span>Continue with GitHub</span>
              </Link>
              <Link
                href="/dashboard"
                className="inline-flex min-h-[44px] touch-manipulation items-center justify-center rounded-lg border border-border bg-card px-6 py-2.5 text-sm font-medium text-foreground transition-colors hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
              >
                Open Dashboard
              </Link>
            </div>
          </div>
        </section>
      </main>

      <footer className="border-t border-border bg-card/50 pb-[env(safe-area-inset-bottom)]">
        <div className="mx-auto flex max-w-6xl flex-col items-start justify-between gap-4 px-4 py-8 text-xs text-muted-foreground sm:flex-row sm:items-center sm:px-6">
          <div className="flex flex-wrap items-center gap-2">
            <span
              className="font-display font-bold text-foreground"
              translate="no"
            >
              OpenGit
            </span>
            <span>Open-Source Contribution Tracker for NSOC &amp; WOCS</span>
          </div>
          <nav aria-label="Footer" className="flex flex-wrap items-center gap-1">
            <Link
              href="/dashboard"
              className="inline-flex min-h-[44px] items-center rounded-sm px-2.5 transition-colors hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              Dashboard
            </Link>
            <Link
              href="/issues"
              className="inline-flex min-h-[44px] items-center rounded-sm px-2.5 transition-colors hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              Issues
            </Link>
            <Link
              href="/contributions"
              className="inline-flex min-h-[44px] items-center rounded-sm px-2.5 transition-colors hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              Contributions
            </Link>
            <Link
              href="/leaderboard"
              className="inline-flex min-h-[44px] items-center rounded-sm px-2.5 transition-colors hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              Leaderboard
            </Link>
            <Link
              href="/auth/login"
              className="inline-flex min-h-[44px] items-center rounded-sm px-2.5 transition-colors hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              Sign In
            </Link>
          </nav>
        </div>
      </footer>
    </div>
  );
}
