"use client";

import { useEffect, useState } from "react";
import { Moon, Sun, LogOut, User } from "lucide-react";
import { useTheme } from "next-themes";
import Image from "next/image";
import { api, setToken } from "@/lib/api";
import { useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";

export function TopBar() {
  const { resolvedTheme, setTheme } = useTheme();
  const [mounted, setMounted] = useState(false);
  const router = useRouter();

  useEffect(() => {
    setMounted(true);
  }, []);

  // Authentication uses an HttpOnly session cookie, so this request is
  // attempted unconditionally. A 401 is handled by the API client (redirect to
  // sign-in) rather than by a client-side token check.
  const { data: profile } = useQuery({
    queryKey: ["me"],
    queryFn: () => api.auth.getMe().then((r) => r.data),
    retry: false,
  });

  const handleLogout = async () => {
    try {
      await api.auth.logout();
    } catch {}
    setToken(null);
    router.push("/auth/login");
  };

  return (
    <header className="h-14 border-b border-border bg-card px-6 flex items-center justify-between">
      <div />
      <div className="flex items-center gap-3">
        {/* Theme toggle */}
        <button
          type="button"
          onClick={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")}
          className="p-2 rounded-md hover:bg-accent transition-colors"
          aria-label="Toggle theme"
        >
          {!mounted ? (
            <span className="block w-4 h-4" aria-hidden="true" />
          ) : resolvedTheme === "dark" ? (
            <Sun className="w-4 h-4" />
          ) : (
            <Moon className="w-4 h-4" />
          )}
        </button>

        {/* User profile */}
        {profile?.github.connected && (
          <div className="flex items-center gap-2">
            {profile.github.avatar_url ? (
              <Image
                src={profile.github.avatar_url}
                alt={profile.github.username ?? ""}
                width={28}
                height={28}
                className="rounded-full"
              />
            ) : (
              <div className="w-7 h-7 rounded-full bg-muted flex items-center justify-center">
                <User className="w-4 h-4" />
              </div>
            )}
            <span className="text-sm font-medium">{profile.github.username}</span>
          </div>
        )}

        <button
          type="button"
          onClick={handleLogout}
          className="p-2 rounded-md hover:bg-accent transition-colors"
          aria-label="Logout"
        >
          <LogOut className="w-4 h-4" />
        </button>
      </div>
    </header>
  );
}
