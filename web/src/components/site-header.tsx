"use client";

import { Moon, Sun } from "lucide-react";
import { useTheme } from "next-themes";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import type { User } from "@/lib/api";

type Props = { users: User[]; user: User | null; onUser: (id: string) => void };

export function SiteHeader({ users, user, onUser }: Props) {
  const { resolvedTheme, setTheme } = useTheme();
  return (
    <header className="mx-auto flex h-20 w-full max-w-6xl items-center justify-between gap-4 px-6">
      <span className="font-heading text-2xl tracking-tight">Chunktra</span>
      <div className="flex items-center gap-2">
        {user && (
          <Select
            value={user.id}
            onValueChange={(id) => id && onUser(id)}
            items={users.map((u) => ({ value: u.id, label: u.name }))}
          >
            <SelectTrigger aria-label="Acting as" className="h-9 rounded-full bg-card px-4 text-sm">
              <span className="hidden text-muted-foreground sm:inline">Acting as</span>
              <SelectValue />
            </SelectTrigger>
            <SelectContent align="end" alignItemWithTrigger={false} className="min-w-60 p-1">
              {users.map((u) => (
                <SelectItem key={u.id} value={u.id} className="px-3 py-2">
                  <span className="flex flex-col">
                    <span>{u.name}</span>
                    <span className="text-xs text-muted-foreground">Sees {u.sees.join(", ")}</span>
                  </span>
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
        <Button
          variant="ghost"
          size="icon"
          className="size-9 rounded-full"
          aria-label="Switch between light and dark"
          onClick={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")}
        >
          <Sun className="hidden dark:block" />
          <Moon className="dark:hidden" />
        </Button>
      </div>
    </header>
  );
}
