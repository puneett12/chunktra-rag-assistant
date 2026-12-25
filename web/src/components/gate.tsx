"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";
import { useSession } from "@/components/session";

export const SIGN_IN_PAGES = ["/login", "/signup"];

/**
 * Sends people to the login page when they need it, and away when they do not.
 * This is only for convenience: the API refuses every request without a login.
 */
export function Gate({ children }: { children: React.ReactNode }) {
  const { login, user, problem } = useSession();
  const path = usePathname();
  const router = useRouter();
  const signingIn = SIGN_IN_PAGES.includes(path);

  let goTo: string | null = null;
  if (login && !user && !signingIn) goTo = "/login";
  if (login !== null && signingIn && (!login || user)) goTo = "/";

  useEffect(() => {
    if (goTo) router.replace(goTo);
  }, [goTo, router]);

  // until we know who this is, show nothing, unless there is a problem to explain
  if (goTo || (login === null && !problem)) return <main className="flex-1" aria-busy="true" />;
  return children;
}
