"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import {
  LayoutDashboard,
  Search,
  GitPullRequest,
  Trophy,
  History,
  Settings,
  Github,
  Star,
  Zap,
  FolderGit2,
  Layers,
} from "lucide-react";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

const baseNavItems = [
  { href: "/projects", label: "Projects", icon: FolderGit2 },
  { href: "/issues", label: "Issue Explorer", icon: Search },
  { href: "/contributions", label: "Contributions", icon: GitPullRequest },
  { href: "/leaderboard", label: "Leaderboard", icon: Trophy },
  { href: "/history", label: "History", icon: History },
];

export function Sidebar() {
  const pathname = usePathname();
  const { data: programs } = useQuery({
    queryKey: ["programs"],
    queryFn: () => api.programs.list().then((r) => r.data),
  });

  const enrolledPrograms = programs?.filter((p) => p.is_enrolled) ?? [];
  const sidebarPrograms =
    enrolledPrograms.length > 0 ? enrolledPrograms : programs ?? [];

  return (
    <aside className="flex flex-col w-64 min-h-screen bg-card border-r border-border">
      {/* Logo */}
      <div className="flex items-center gap-2 px-6 py-5 border-b border-border">
        <Github className="w-6 h-6 text-primary" />
        <span className="font-semibold text-sm">OpenGit</span>
      </div>

      {/* Navigation */}
      <nav className="flex-1 px-3 py-4 space-y-1">
        <Link
          href="/dashboard"
          className={cn(
            "flex items-center gap-3 px-3 py-2 rounded-md text-sm font-medium transition-colors",
            pathname === "/dashboard"
              ? "bg-primary/10 text-primary"
              : "text-muted-foreground hover:bg-accent hover:text-foreground"
          )}
        >
          <LayoutDashboard className="w-4 h-4" />
          Overview
        </Link>

        {sidebarPrograms.map((prog) => {
          const href = `/dashboard/${prog.slug}`;
          const Icon =
            prog.slug === "nsoc" ? Zap : prog.slug === "wocs" ? Star : Layers;
          const isActive = pathname === href || pathname.startsWith(`${href}/`);
          return (
            <Link
              key={prog.id}
              href={href}
              className={cn(
                "flex items-center justify-between gap-2 px-3 py-2 rounded-md text-sm font-medium transition-colors",
                isActive
                  ? "bg-primary/10 text-primary"
                  : "text-muted-foreground hover:bg-accent hover:text-foreground"
              )}
            >
              <span className="flex items-center gap-3 truncate">
                <Icon className="w-4 h-4 shrink-0" />
                <span className="truncate">{prog.name}</span>
              </span>
              {prog.verification_status === "unverified" && (
                <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-700 dark:text-amber-300 shrink-0">
                  Unverified
                </span>
              )}
            </Link>
          );
        })}

        {baseNavItems.map((item) => {
          const Icon = item.icon;
          const isActive =
            pathname === item.href || pathname.startsWith(item.href);
          return (
            <Link
              key={item.href}
              href={item.href}
              className={cn(
                "flex items-center gap-3 px-3 py-2 rounded-md text-sm font-medium transition-colors",
                isActive
                  ? "bg-primary/10 text-primary"
                  : "text-muted-foreground hover:bg-accent hover:text-foreground"
              )}
            >
              <Icon className="w-4 h-4" />
              {item.label}
            </Link>
          );
        })}
      </nav>

      {/* Bottom */}
      <div className="px-3 py-4 border-t border-border">
        <Link
          href="/settings"
          className="flex items-center gap-3 px-3 py-2 rounded-md text-sm font-medium text-muted-foreground hover:bg-accent hover:text-foreground transition-colors"
        >
          <Settings className="w-4 h-4" />
          Settings
        </Link>
      </div>
    </aside>
  );
}
