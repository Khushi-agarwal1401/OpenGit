import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";
import { formatDistanceToNow, format } from "date-fns";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function formatDate(dateStr: string | null | undefined): string {
  if (!dateStr) return "—";
  try {
    return format(new Date(dateStr), "MMM d, yyyy");
  } catch {
    return "—";
  }
}

export function formatRelativeDate(dateStr: string | null | undefined): string {
  if (!dateStr) return "—";
  try {
    return formatDistanceToNow(new Date(dateStr), { addSuffix: true });
  } catch {
    return "—";
  }
}

export function normalizeDifficultyLabel(level: string): string {
  const cleaned = level.toLowerCase().trim();
  const match = /^level[\s:_-]*([123])$/.exec(cleaned);
  return match ? `level ${match[1]}` : cleaned;
}

export function getDifficultyColor(level: string): string {
  const normalized = normalizeDifficultyLabel(level);
  if (normalized === "level 1") return "bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-200";
  if (normalized === "level 2") return "bg-yellow-100 text-yellow-800 dark:bg-yellow-900 dark:text-yellow-200";
  if (normalized === "level 3") return "bg-red-100 text-red-800 dark:bg-red-900 dark:text-red-200";
  return "bg-gray-100 text-gray-700 dark:bg-gray-800 dark:text-gray-300";
}

export function getPRStatusColor(state: string, isMerged: boolean): string {
  if (isMerged) return "bg-purple-100 text-purple-800 dark:bg-purple-900 dark:text-purple-200";
  if (state === "open") return "bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-200";
  return "bg-red-100 text-red-800 dark:bg-red-900 dark:text-red-200";
}

export function getLabelDisplayName(level: string): string {
  const map: Record<string, string> = {
    "level 1": "Level 1",
    "level 2": "Level 2",
    "level 3": "Level 3",
  };
  return map[normalizeDifficultyLabel(level)] ?? level;
}
