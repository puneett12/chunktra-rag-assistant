"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useTheme } from "next-themes";
import { useState } from "react";
import { useSession } from "@/components/session";
import { People } from "@/components/settings-people";
import { Billing, Plans } from "@/components/settings-plans";
import { Usage } from "@/components/settings-usage";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { changePassword, rename, told, type User } from "@/lib/api";
import { savePreferences, usePreferences } from "@/lib/preferences";
import { cn } from "@/lib/utils";

type Section = { id: string; label: string; show: (user: User, login: boolean) => boolean; Body: React.ComponentType };

const SECTIONS: Section[] = [
  { id: "profile", label: "Profile", show: (_, login) => login, Body: Profile },
  { id: "preferences", label: "Preferences", show: () => true, Body: PreferencesSection },
  { id: "usage", label: "Usage", show: () => true, Body: Usage },
  // hiding it is only tidiness: the API refuses everyone who is not an admin
  { id: "people", label: "People", show: (user) => !!user.admin, Body: People },
  { id: "plans", label: "Plans", show: () => true, Body: Plans },
  { id: "billing", label: "Billing", show: () => true, Body: Billing },
];

export function SettingsPage() {
  const { user, login, problem } = useSession();
  const wanted = useSearchParams().get("section");
  const sections = user ? SECTIONS.filter((s) => s.show(user, !!login)) : [];
  const current = sections.find((s) => s.id === wanted) ?? sections[0];
  return (
    <main className="mx-auto w-full max-w-6xl flex-1 px-6 pt-4 pb-20">
      <h1 className="font-heading text-4xl tracking-tight">Settings</h1>
      {problem && <p role="alert" className="mt-6 text-sm text-destructive">{problem}</p>}
      {!current && !problem && <Skeleton className="mt-8 h-40 w-full" />}
      {user && current && (
        <div className="mt-8 grid grid-cols-[minmax(0,1fr)] gap-x-16 gap-y-8 md:grid-cols-[10rem_minmax(0,1fr)]">
          <nav aria-label="Settings" className="flex flex-wrap gap-x-5 gap-y-1 md:flex-col md:gap-y-0.5">
            {sections.map((s) => (
              <Link
                key={s.id}
                href={`/settings?section=${s.id}`}
                aria-current={s === current ? "page" : undefined}
                className="py-1.5 text-[0.95rem] text-muted-foreground transition-colors outline-none hover:text-foreground focus-visible:underline aria-[current=page]:font-medium aria-[current=page]:text-foreground"
              >
                {s.label}
              </Link>
            ))}
          </nav>
          {/* a new person or section starts fresh */}
          <section key={`${user.id} ${current.id}`} aria-label={current.label} className="max-w-3xl">
            <h2 className="font-heading text-2xl">{current.label}</h2>
            <current.Body />
          </section>
        </div>
      )}
    </main>
  );
}

function Profile() {
  const { user, updateUser, signOut } = useSession();
  if (!user) return null;
  return (
    <div className="max-w-md">
      <SaveForm
        button="Save name"
        done="Name saved."
        save={async (field) => updateUser(await rename(field("name"), user.id))}
      >
        <Field label="Name" name="name" autoComplete="name" defaultValue={user.name} maxLength={80} />
        <p className="text-sm">
          <span className="block">Email</span>
          <span className="mt-1 block text-base text-muted-foreground [overflow-wrap:anywhere]">{user.email}</span>
        </p>
      </SaveForm>

      <h3 className="mt-12 font-heading text-xl">Password</h3>
      {user.has_password ? (
        <SaveForm
          button="Change password"
          done="Password changed. You are logged out everywhere else."
          clear
          save={(field) => changePassword(field("current"), field("new"), user.id)}
        >
          <Field label="Current password" name="current" type="password" autoComplete="current-password" maxLength={200} />
          <Field label="New password" name="new" type="password" autoComplete="new-password" minLength={10} maxLength={200} hint="At least 10 characters." />
        </SaveForm>
      ) : (
        <p className="mt-3 text-muted-foreground">You log in with Google, so there is no password here.</p>
      )}

      <h3 className="mt-12 font-heading text-xl">This browser</h3>
      <Button variant="outline" className="mt-4 h-10 rounded-xl px-4" onClick={signOut}>
        Log out
      </Button>
    </div>
  );
}

type SaveFormProps = {
  button: string;
  done: string;
  clear?: boolean;
  save: (field: (name: string) => string) => Promise<unknown>;
  children: React.ReactNode;
};

function SaveForm({ button, done, clear, save, children }: SaveFormProps) {
  const [state, setState] = useState<{ busy?: boolean; saved?: boolean; error?: string }>({});
  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const data = new FormData(form);
    setState({ busy: true });
    try {
      await save((name) => String(data.get(name) ?? ""));
      if (clear) form.reset();
      setState({ saved: true });
    } catch (e) {
      setState({ error: told(e) });
    }
  }
  return (
    <form onSubmit={submit} className="mt-6 flex flex-col gap-5">
      {children}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <Button type="submit" disabled={state.busy} className="h-10 rounded-xl px-4">
          {button}
        </Button>
        {state.saved && <p role="status" className="text-sm text-muted-foreground">{done}</p>}
        {state.error && <p role="alert" className="text-sm text-destructive">{state.error}</p>}
      </div>
    </form>
  );
}

function Field({ label, hint, name, ...props }: { label: string; hint?: string; name: string } & React.ComponentProps<"input">) {
  return (
    <div className="flex flex-col gap-2">
      <label htmlFor={name} className="text-sm">
        {label}
      </label>
      <Input id={name} name={name} required aria-describedby={hint && `${name}-hint`} className="h-11 rounded-xl bg-card px-4 md:text-base" {...props} />
      {hint && <p id={`${name}-hint`} className="text-sm text-muted-foreground">{hint}</p>}
    </div>
  );
}

const THEMES = [
  ["system", "Same as this computer"],
  ["light", "Light"],
  ["dark", "Dark"],
] as const;

function PreferencesSection() {
  const { sources, rerank } = usePreferences();
  const { theme, setTheme } = useTheme();
  return (
    <div className="mt-2 divide-y">
      <p className="pb-5 text-muted-foreground">Kept in this browser only.</p>
      <fieldset className="py-6">
        <legend className="float-left mb-3 w-full">Theme</legend>
        <div className="clear-both flex flex-wrap gap-2">
          {THEMES.map(([id, label]) => (
            <label
              key={id}
              className={cn(
                "cursor-pointer rounded-full border bg-card px-4 py-1.5 text-sm transition-colors has-focus-visible:ring-3 has-focus-visible:ring-ring/50",
                theme === id && "border-primary bg-primary text-primary-foreground",
              )}
            >
              <input type="radio" name="theme" className="sr-only" checked={theme === id} onChange={() => setTheme(id)} />
              {label}
            </label>
          ))}
        </div>
      </fieldset>
      <div className="py-6">
        <label htmlFor="sources" className="flex justify-between gap-4">
          Passages for each answer <output className="tabular-nums">{sources ?? 5}</output>
        </label>
        <p id="sources-hint" className="mt-1 text-sm text-muted-foreground">
          How many passages the answer is written from. More can catch more, but takes longer.
        </p>
        <input
          id="sources"
          type="range"
          min={1}
          max={10}
          value={sources ?? 5}
          aria-describedby="sources-hint"
          onChange={(e) => savePreferences({ sources: Number(e.target.value) })}
          className="mt-4 w-full max-w-md accent-primary"
        />
      </div>
      <label className="flex cursor-pointer items-start justify-between gap-6 py-6">
        <span>
          Reranker
          <span className="mt-1 block text-sm text-muted-foreground">
            Reads the best matches a second time to put the right one first. Off is faster, but finds the right clause less often.
          </span>
        </span>
        <input
          type="checkbox"
          role="switch"
          aria-label="Reranker"
          checked={rerank}
          onChange={(e) => savePreferences({ rerank: e.target.checked })}
          className="mt-1 size-5 shrink-0 accent-primary"
        />
      </label>
    </div>
  );
}
