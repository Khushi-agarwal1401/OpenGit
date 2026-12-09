import { cn, getDifficultyColor, getLabelDisplayName } from "@/lib/utils";

interface DifficultyBadgeProps {
  level: string;
  className?: string;
}

export function DifficultyBadge({ level, className }: DifficultyBadgeProps) {
  return (
    <span
      className={cn(
        "inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium",
        getDifficultyColor(level),
        className
      )}
    >
      {getLabelDisplayName(level)}
    </span>
  );
}
