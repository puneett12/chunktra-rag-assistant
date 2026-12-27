"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { AuthPanel } from "@/components/auth-panel";
import { OnlineAiNote } from "@/components/online-ai-note";
import { Logo } from "@/components/logo";
import { useSession } from "@/components/session";
import { Button, buttonVariants } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { logIn, signUp, told } from "@/lib/api";
import { cn } from "@/lib/utils";

/** Why Google sent someone back here. The API sends only these codes. */
const PROBLEMS: Record<string, string> = {
  cancelled: "Google sign-in was cancelled.",
  password: "That email already has an account with a password. Log in with it below.",
  invite: "New accounts need an invite code. Sign up with your email and the code instead.",
  google: "Google sign-in did not work. Try again, or use your email.",
};

const WORDS = {
  login: { title: "Welcome back", button: "Log in", busy: "Logging in…", other: "New here?", link: "Sign up", href: "/signup" },
  signup: { title: "Create your account", button: "Sign up", busy: "Creating…", other: "Have an account?", link: "Log in", href: "/login" },
};

export function AuthPage({ mode }: { mode: "login" | "signup" }) {
  const { google, invite, signedIn, problem } = useSession();
  const code = useSearchParams().get("problem");
  const [error, setError] = useState<string | null>(code && Object.hasOwn(PROBLEMS, code) ? PROBLEMS[code] : null);
  const [busy, setBusy] = useState(false);
  const words = WORDS[mode];
  const signup = mode === "signup";

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const field = (name: string) => String(form.get(name) ?? "");
    setBusy(true);
    setError(null);
    try {
      signedIn(
        signup
          ? await signUp(field("name"), field("email"), field("password"), field("invite"))
          : await logIn(field("email"), field("password")),
      );
    } catch (e) {
      setError(told(e));
      setBusy(false);
    }
  }

  return (
    <div className="grid flex-1 grid-cols-[minmax(0,1fr)] md:grid-cols-2">
      <AuthPanel />
      <main className="mx-auto flex w-full max-w-md flex-col justify-center px-6 py-20">
        <Logo className="mx-auto w-fit" size="w-48" />
        <h1 className="mt-10 text-center font-heading text-3xl tracking-tight text-balance">{words.title}</h1>

        {(error ?? problem) && (
          <p role="alert" className="mt-8 rounded-xl border border-destructive/40 px-4 py-3 text-sm text-destructive">
            {error ?? problem}
          </p>
        )}

        {google && (
          <>
            {/* a full page visit, not a request from this page: Google shows its own page */}
            <a href="/api/auth/google" className={cn(buttonVariants({ variant: "outline" }), "mt-8 h-11 gap-3 rounded-xl bg-card text-[0.95rem]")}>
              <GoogleMark />
              Continue with Google
            </a>
            <div className="mt-6 flex items-center gap-4 text-sm text-muted-foreground before:h-px before:flex-1 before:bg-border after:h-px after:flex-1 after:bg-border">
              or
            </div>
          </>
        )}

        <form onSubmit={submit} className={cn("flex flex-col gap-5", google ? "mt-6" : "mt-8")}>
          {signup && <Field label="Name" name="name" autoComplete="name" maxLength={80} />}
          <Field label="Email" name="email" type="email" autoComplete="email" maxLength={254} />
          <Field
            label="Password"
            name="password"
            type="password"
            autoComplete={signup ? "new-password" : "current-password"}
            minLength={signup ? 10 : undefined}
            maxLength={200}
            hint={signup ? "At least 10 characters." : undefined}
          />
          {signup && invite && (
            <Field label="Invite code" name="invite" autoComplete="off" maxLength={40} hint="From the person who invited you. It works once." />
          )}
          <Button type="submit" disabled={busy} className="mt-1 h-11 rounded-xl text-[0.95rem]">
            {busy ? words.busy : words.button}
          </Button>
        </form>

        {signup && (
          <p className="mt-5 text-center text-sm text-muted-foreground">
            New accounts see public documents. An admin can give you more access.
          </p>
        )}
        {signup && <OnlineAiNote />}
        <p className="mt-6 text-center text-sm text-muted-foreground">
          {words.other}{" "}
          <Link href={words.href} className="text-foreground underline underline-offset-4 outline-none hover:text-primary focus-visible:text-primary">
            {words.link}
          </Link>
        </p>
      </main>
    </div>
  );
}

function Field({ label, hint, name, ...props }: { label: string; hint?: string; name: string } & React.ComponentProps<"input">) {
  return (
    <div className="flex flex-col gap-2">
      <label htmlFor={name} className="text-sm">
        {label}
      </label>
      <Input
        id={name}
        name={name}
        required
        aria-describedby={hint ? `${name}-hint` : undefined}
        className="h-11 rounded-xl bg-card px-4 md:text-base"
        {...props}
      />
      {hint && (
        <p id={`${name}-hint`} className="text-sm text-muted-foreground">
          {hint}
        </p>
      )}
    </div>
  );
}

function GoogleMark() {
  return (
    <svg viewBox="0 0 48 48" aria-hidden="true" className="size-5">
      <path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z" />
      <path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z" />
      <path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z" />
      <path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z" />
    </svg>
  );
}
