"use client";

import { Moon, Settings, Sun } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useTheme } from "next-themes";
import { SIGN_IN_PAGES } from "@/components/gate";
import { Logo } from "@/components/logo";
import { useSession } from "@/components/session";
import { Button, buttonVariants } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

const PAGES = [
  { href: "/", label: "Ask" },
  { href: "/review", label: "Renewal review" },
  { href: "/documents", label: "Documents" },
];

export function SiteHeader() {
  const { login, signOut, users, user, switchUser, pick } = useSession();
  const path = usePathname();
  // these pages show the logo above their form
  if (SIGN_IN_PAGES.includes(path)) {
    return (
      <header className="absolute top-5 right-6">
        <ThemeButton />
      </header>
    );
  }
  return (
    <header className="mx-auto flex w-full max-w-6xl flex-wrap items-center justify-between gap-x-4 gap-y-3 sm:gap-x-10 px-6 py-5">
      <Logo />
      {!(login && !user) && (
        <nav aria-label="Pages" className="order-last flex w-full gap-6 text-[0.95rem] sm:order-none sm:w-auto sm:flex-1">
          {PAGES.map(({ href, label }) => (
            <Link
              key={href}
              href={href}
              aria-current={path === href ? "page" : undefined}
              onClick={() => pick(null)}
              className="py-1 text-muted-foreground transition-colors outline-none hover:text-foreground focus-visible:underline aria-[current=page]:text-foreground aria-[current=page]:underline aria-[current=page]:decoration-primary aria-[current=page]:decoration-2 aria-[current=page]:underline-offset-8"
            >
              {label}
            </Link>
          ))}
        </nav>
      )}
      <div className="flex items-center gap-2">
        {login && user && (
          <>
            <span className="hidden max-w-40 truncate px-2 text-sm sm:block" title={user.email}>
              {user.name}
            </span>
            <Button variant="outline" className="h-9 rounded-full bg-card px-4" onClick={signOut}>
              Log out
            </Button>
          </>
        )}
        {!login && user && (
          <Select
            value={user.id}
            onValueChange={(id) => id && switchUser(id)}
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
        {user && (
          <Link
            href="/settings"
            aria-label="Settings"
            aria-current={path === "/settings" ? "page" : undefined}
            onClick={() => pick(null)}
            className={buttonVariants({ variant: "ghost", size: "icon", className: "size-9 rounded-full aria-[current=page]:bg-muted" })}
          >
            <Settings />
          </Link>
        )}
        <ThemeButton />
      </div>
    </header>
  );
}

function ThemeButton() {
  const { resolvedTheme, setTheme } = useTheme();
  return (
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
  );
}
