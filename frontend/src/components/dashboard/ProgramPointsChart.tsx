"use client";

import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Cell } from "recharts";
import type { PointsSummary } from "@/lib/api";

interface Props {
  data: PointsSummary[];
  programSlug: "nsoc" | "wocs";
}

const NSOC_COLOR = "#3b82f6";
const WOCS_COLOR = "#8b5cf6";

export function ProgramPointsChart({ data, programSlug }: Props) {
  const programData = data.filter((d) => d.program_slug === programSlug);

  if (programData.length === 0) {
    return (
      <div className="flex items-center justify-center h-32 text-sm text-muted-foreground">
        No point data yet
      </div>
    );
  }

  const color = programSlug === "nsoc" ? NSOC_COLOR : WOCS_COLOR;

  return (
    <ResponsiveContainer width="100%" height={160}>
      <BarChart data={programData} margin={{ top: 4, right: 8, left: -20, bottom: 0 }}>
        <CartesianGrid strokeDasharray="3 3" className="stroke-border" />
        <XAxis
          dataKey="year_label"
          tick={{ fontSize: 12 }}
          className="text-muted-foreground"
        />
        <YAxis tick={{ fontSize: 12 }} className="text-muted-foreground" />
        <Tooltip
          contentStyle={{
            background: "hsl(var(--card))",
            border: "1px solid hsl(var(--border))",
            borderRadius: "6px",
            fontSize: "12px",
          }}
          formatter={(value) => [`${value} pts`, "Points"]}
        />
        <Bar dataKey="total_points" radius={[4, 4, 0, 0]} fill={color} />
      </BarChart>
    </ResponsiveContainer>
  );
}
