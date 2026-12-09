"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Trophy, Medal } from "lucide-react";
import Image from "next/image";
import { api } from "@/lib/api";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { cn } from "@/lib/utils";

const CURRENT_YEAR = new Date().getFullYear();

export default function LeaderboardPage() {
  const [program, setProgram] = useState<"nsoc" | "wocs">("nsoc");
  const [year, setYear] = useState(CURRENT_YEAR);

  const { data: entries, isLoading } = useQuery({
    queryKey: ["leaderboard", program, year],
    queryFn: () => api.leaderboard.get(program, year).then((r) => r.data),
  });

  return (
    <DashboardLayout>
      <div className="max-w-2xl mx-auto space-y-5">
        <div className="flex items-center gap-3">
          <Trophy className="w-6 h-6 text-yellow-500" />
          <div>
            <h1 className="text-xl font-bold">Leaderboard</h1>
            <p className="text-sm text-muted-foreground">
              Scores are separate per program and year
            </p>
          </div>
        </div>

        {/* Controls */}
        <div className="flex gap-3">
          <div className="flex bg-muted rounded-lg p-1 gap-1">
            {(["nsoc", "wocs"] as const).map((p) => (
              <button
                key={p}
                onClick={() => setProgram(p)}
                className={cn(
                  "px-4 py-1.5 rounded-md text-sm font-medium transition-colors",
                  program === p
                    ? "bg-card shadow text-foreground"
                    : "text-muted-foreground hover:text-foreground"
                )}
              >
                {p.toUpperCase()}
              </button>
            ))}
          </div>

          <select
            value={year}
            onChange={(e) => setYear(Number(e.target.value))}
            className="bg-card border border-border rounded-md px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
          >
            {[CURRENT_YEAR, CURRENT_YEAR - 1, CURRENT_YEAR - 2].map((y) => (
              <option key={y} value={y}>
                {y}
              </option>
            ))}
          </select>
        </div>

        {/* Table */}
        <div className="bg-card border border-border rounded-lg overflow-hidden">
          {isLoading ? (
            <div className="p-8 text-center text-muted-foreground text-sm">Loading…</div>
          ) : !entries?.length ? (
            <div className="p-8 text-center text-muted-foreground text-sm">
              No contributions recorded for {program.toUpperCase()} {year} yet.
            </div>
          ) : (
            <div className="divide-y divide-border">
              {entries.map((entry) => (
                <div
                  key={entry.github_username}
                  className={cn(
                    "flex items-center gap-4 px-5 py-3",
                    entry.rank <= 3 && "bg-yellow-500/5"
                  )}
                >
                  <div className="w-8 text-center">
                    {entry.rank === 1 ? (
                      <span className="text-yellow-500 text-lg">🥇</span>
                    ) : entry.rank === 2 ? (
                      <span className="text-gray-400 text-lg">🥈</span>
                    ) : entry.rank === 3 ? (
                      <span className="text-amber-600 text-lg">🥉</span>
                    ) : (
                      <span className="text-sm text-muted-foreground">{entry.rank}</span>
                    )}
                  </div>

                  <div className="flex items-center gap-2 flex-1 min-w-0">
                    {entry.avatar_url ? (
                      <Image
                        src={entry.avatar_url}
                        alt={entry.github_username}
                        width={28}
                        height={28}
                        className="rounded-full shrink-0"
                      />
                    ) : (
                      <div className="w-7 h-7 rounded-full bg-muted shrink-0" />
                    )}
                    <span className="font-medium text-sm truncate">{entry.github_username}</span>
                  </div>

                  <div className="text-right shrink-0">
                    <p className="font-bold text-sm">
                      {entry.total_points}{" "}
                      <span className="font-normal text-muted-foreground text-xs">pts</span>
                    </p>
                    <p className="text-xs text-muted-foreground">
                      {entry.contributions} contribution{entry.contributions !== 1 ? "s" : ""}
                    </p>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        <p className="text-xs text-muted-foreground text-center">
          NSOC and WOCS points are never combined. Points above reflect only the selected program and year.
        </p>
      </div>
    </DashboardLayout>
  );
}
