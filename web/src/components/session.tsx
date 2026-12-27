"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { type Doc, getDocuments, getMe, getUsers, logOut, onWhoChanged, told, type User } from "@/lib/api";

type Session = {
  /** Must people log in? Null until the API says. If not, anyone picks a demo user. */
  login: boolean | null;
  google: boolean;
  /** Does signing up take an invite code? */
  invite: boolean;
  /** Do questions leave the server, to an online AI service? */
  onlineAi: boolean;
  signedIn: (user: User) => void;
  /** The same person, with a new name. */
  updateUser: (user: User) => void;
  signOut: () => Promise<void>;
  users: User[];
  user: User | null;
  /** What this user may see, or null until it is known. */
  documents: Doc[] | null;
  /** A document this person has just added. Ignored if somebody else is here by now. */
  addDocument: (doc: Doc, addedBy: string) => void;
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
  const [login, setLogin] = useState<boolean | null>(null);
  const [google, setGoogle] = useState(false);
  const [invite, setInvite] = useState(false);
  const [onlineAi, setOnlineAi] = useState(false);
  const [users, setUsers] = useState<User[]>([]);
  const [userId, setUserId] = useState<string | null>(null);
  const [documents, setDocuments] = useState<Doc[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [picked, pick] = useState<Doc | null>(null);

  const here = useRef<string | null>(null);

  const become = useCallback((id: string | null) => {
    here.current = id;
    // nothing one person could see may stay for the next
    setDocuments(null);
    pick(null);
    setUserId(id);
  }, []);

  const enter = useCallback(
    (person: User | null) => {
      setUsers(person ? [person] : []);
      setProblem(null);
      become(person?.id ?? null);
    },
    [become],
  );

  useEffect(() => {
    getMe()
      .then(async (me) => {
        if (me.login) enter(me.user);
        else {
          const all = await getUsers();
          setUsers(all);
          become((all.find((u) => u.id === "guest") ?? all[0]).id);
        }
        setGoogle(me.google);
        setInvite(me.invite ?? false);
        setOnlineAi(me.online_ai ?? false);
        setLogin(me.login);
      })
      .catch((e) => setProblem(told(e)));
  }, [enter, become]);

  // the login ran out, or somebody else logged in from another tab
  useEffect(() => {
    if (!login) return;
    return onWhoChanged(() => {
      getMe().then(
        (me) => enter(me.user),
        (e) => setProblem(told(e)),
      );
    });
  }, [login, enter]);

  const addDocument = useCallback((doc: Doc, addedBy: string) => {
    if (addedBy === here.current) setDocuments((docs) => docs && [...docs.filter((d) => d.id !== doc.id), doc]);
  }, []);

  const updateUser = useCallback((person: User) => setUsers([person]), []);

  const signOut = useCallback(async () => {
    try {
      await logOut();
      enter(null);
    } catch (e) {
      setProblem(told(e));
    }
  }, [enter]);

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
      if (id !== userId) become(id);
    },
    [userId, become],
  );

  const user = users.find((u) => u.id === userId) ?? null;
  const value = useMemo(
    () => ({ login, google, invite, onlineAi, signedIn: enter, updateUser, signOut, users, user, documents, addDocument, problem, switchUser, picked, pick }),
    [login, google, invite, onlineAi, enter, updateUser, signOut, users, user, documents, addDocument, problem, switchUser, picked],
  );
  return <Context.Provider value={value}>{children}</Context.Provider>;
}
