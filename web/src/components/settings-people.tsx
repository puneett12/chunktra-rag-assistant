"use client";

import { useEffect, useState } from "react";
import { useSession } from "@/components/session";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { changeRole, getPeople, type Person, resetPassword, told, type User } from "@/lib/api";

export function People() {
  const { user } = useSession();
  const userId = user?.id;
  const [all, setAll] = useState<{ people: Person[]; roles: User[] } | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!userId) return;
    const stop = new AbortController();
    getPeople(userId, stop.signal).then(
      (a) => !stop.signal.aborted && setAll(a),
      (e) => !stop.signal.aborted && setError(told(e)),
    );
    return () => stop.abort();
  }, [userId]);

  if (error) return <p role="alert" className="mt-6 text-sm text-destructive">{error}</p>;
  if (!all || !userId) return <Skeleton className="mt-6 h-40 w-full" />;
  return (
    <>
      <p className="mt-2 text-muted-foreground">
        Email addresses are not verified. Make sure you know who somebody is before giving them more access.
      </p>
      <ul aria-label="People" className="mt-8 border-t">
        {all.people.map((p) => (
          <PersonRow
            key={p.id}
            person={p}
            roles={all.roles}
            me={userId}
            onChange={(next) => setAll((a) => a && { ...a, people: a.people.map((x) => (x.id === next.id ? next : x)) })}
          />
        ))}
      </ul>
    </>
  );
}

type RowProps = { person: Person; roles: User[]; me: string; onChange: (p: Person) => void };

function PersonRow({ person, roles, me, onChange }: RowProps) {
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState(false);
  const [password, setPassword] = useState<string | null>(null);
  const [note, setNote] = useState<{ text: string; bad?: boolean } | null>(null);
  const roleName = (id: string) => roles.find((r) => r.id === id)?.name ?? id;

  async function run(work: () => Promise<void>) {
    setBusy(true);
    setNote(null);
    setPassword(null);
    try {
      await work();
    } catch (e) {
      setNote({ text: told(e), bad: true });
    }
    setBusy(false);
    setAsking(false);
  }

  return (
    <li className="border-b py-4">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
        <span className="min-w-0 flex-1 basis-52 [overflow-wrap:anywhere]">
          <span className="block">{person.name}</span>
          <span className="block text-sm text-muted-foreground">
            {person.email}
            {!person.has_password && " · Google"}
          </span>
        </span>
        {person.id === me ? (
          <span className="text-sm text-muted-foreground">You · {roleName(person.role)}</span>
        ) : (
          <span className="flex flex-wrap items-center gap-2">
            <Select
              value={person.role}
              disabled={busy}
              onValueChange={(role) =>
                role &&
                role !== person.role &&
                run(async () => {
                  onChange(await changeRole(person.id, role, me));
                  setNote({ text: `${person.name} now has ${roleName(role)} access.` });
                })
              }
              items={roles.map((r) => ({ value: r.id, label: r.name }))}
            >
              <SelectTrigger aria-label={`Access for ${person.email}`} className="h-9 rounded-full bg-card px-4 text-sm">
                <SelectValue />
              </SelectTrigger>
              <SelectContent align="end" alignItemWithTrigger={false} className="min-w-52 p-1">
                {roles.map((r) => (
                  <SelectItem key={r.id} value={r.id} className="px-3 py-2">
                    <span className="flex flex-col">
                      <span>{r.name}</span>{" "}
                      <span className="text-xs text-muted-foreground">Sees {r.sees.join(", ")}</span>
                    </span>
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            {person.has_password && !asking && (
              <Button variant="ghost" className="h-9" disabled={busy} aria-label={`Reset password for ${person.email}`} onClick={() => { setNote(null); setPassword(null); setAsking(true); }}>
                Reset password
              </Button>
            )}
          </span>
        )}
      </div>
      {asking && (
        <div className="mt-3 flex flex-wrap items-center gap-2 text-sm">
          <span className="w-full">This logs {person.name} out everywhere and replaces their password.</span>
          <Button variant="destructive" disabled={busy} onClick={() => run(async () => setPassword(await resetPassword(person.id, me)))}>
            Reset it
          </Button>
          <Button variant="ghost" disabled={busy} onClick={() => setAsking(false)}>
            Cancel
          </Button>
        </div>
      )}
      {password && (
        <p role="status" className="mt-3 text-sm">
          New password: <code className="rounded bg-muted px-2 py-1 text-base select-all">{password}</code>
          <span className="mt-2 block text-muted-foreground">
            Shown only this once. Give it to {person.name}, who should change it under Profile.
          </span>
        </p>
      )}
      {note && (
        <p role={note.bad ? "alert" : "status"} className={note.bad ? "mt-3 text-sm text-destructive" : "mt-3 text-sm text-muted-foreground"}>
          {note.text}
        </p>
      )}
    </li>
  );
}
