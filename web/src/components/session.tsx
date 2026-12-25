"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { type Doc, getDocuments, getUsers, told, type User } from "@/lib/api";

type Session = {
  users: User[];
  user: User | null;
  /** What this user may see, or null until it is known. */
  documents: Doc[] | null;
  problem: string | null;
  switchUser: (id: string) => void;
  /** The document chosen on the Documents page, for the next page to start with. */
  picked: Doc | null;
  pick: (doc: Doc | null) => void;
};

const Context = createContext<Session | null>(null);

export function useSession() {
  const session = useContext(Context);
  if (!session) throw new Error("useSession needs a SessionProvider above it");
  return session;
}

/** Who is asking, kept while moving between pages. */
export function SessionProvider({ children }: { children: React.ReactNode }) {
  const [users, setUsers] = useState<User[]>([]);
  const [userId, setUserId] = useState<string | null>(null);
  const [documents, setDocuments] = useState<Doc[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [picked, pick] = useState<Doc | null>(null);

  useEffect(() => {
    getUsers().then(
      (all) => {
        setUsers(all);
        setUserId((all.find((u) => u.id === "guest") ?? all[0]).id);
      },
      (e) => setProblem(told(e)),
    );
  }, []);

  useEffect(() => {
    if (!userId) return;
    const stop = new AbortController();
    getDocuments(userId, stop.signal).then(
      (docs) => {
        if (stop.signal.aborted) return;
        setDocuments(docs);
        setProblem(null);
      },
      (e) => !stop.signal.aborted && setProblem(told(e)),
    );
    return () => stop.abort();
  }, [userId]);

  const switchUser = useCallback(
    (id: string) => {
      if (id === userId) return;
      // nothing one person could see may stay for the next
      setDocuments(null);
      pick(null);
      setUserId(id);
    },
    [userId],
  );

  const user = users.find((u) => u.id === userId) ?? null;
  const value = useMemo(
    () => ({ users, user, documents, problem, switchUser, picked, pick }),
    [users, user, documents, problem, switchUser, picked],
  );
  return <Context.Provider value={value}>{children}</Context.Provider>;
}
