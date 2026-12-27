/** Everything the page asks of the Python API. All rules and permissions live there. */

import type { Preferences } from "@/lib/preferences";

export type User = { id: string; name: string; sees: string[]; email?: string; admin?: boolean; has_password?: boolean };
export type Person = { id: string; name: string; email: string; role: string; has_password: boolean };
export type UsageDay = { day: string; questions: number; reviews: number };
export type Me = { login: boolean; google: boolean; invite?: boolean; online_ai?: boolean; user: User | null };
export type Doc = { id: string; title: string };
export type Source = {
  n: number;
  chunk_id: string;
  title: string;
  page: number;
  section: string;
  text: string;
};
export type Answer = {
  question: string;
  answer: string | null;
  sources: Source[];
  grounded: boolean;
  cached?: boolean;
};

export type Step = { by: "agent" | "checklist"; tool: string; args: Record<string, unknown> | string };
export type FactValue = string | number | boolean | { n: number; unit: string };
export type Fact = { value: FactValue; quote: string; doc_id: string; section: string };
export type Finding = { level: "problem" | "check" | "missing" | "ok"; text: string; source: string };
export type Draft = { id: string; kind: string; title: string; body: string; to?: string; date?: string };
export type Decision = { action: "approve" | "edit" | "reject"; body?: string };
export type ReviewSummary = {
  review_id: string;
  doc_id: string;
  today: string;
  status: "running" | "waiting" | "done" | "failed";
};
/** Everything after the summary is null until the agent gets that far. */
export type Review = ReviewSummary & {
  error: string | null;
  steps: Step[] | null;
  facts: Record<string, Fact> | null;
  helped: string[] | null;
  assessment: { findings: Finding[] } | null;
  drafts: Draft[] | null;
  saved: string[] | null;
};

export class ApiError extends Error {
  /** Passages that were found before the failure, if any. */
  constructor(message: string, readonly sources: Source[] = []) {
    super(message);
  }
}

/** What to tell the person when a call failed. */
export const told = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong. Try again.");

/** Called when the API says this is no longer the person who is logged in. */
let whoChanged = () => {};
export function onWhoChanged(listener: () => void) {
  whoChanged = listener;
  return () => {
    whoChanged = () => {};
  };
}

const OFF = "The API is not running. Start it with: make api";

type Init = Omit<RequestInit, "headers"> & { headers?: Record<string, string> };

async function call<T>(path: string, init: Init = {}, user?: string): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      ...init,
      cache: "no-store",
      headers: {
        ...(typeof init.body === "string" ? { "Content-Type": "application/json" } : {}),
        ...(user ? { "X-User": user } : {}),
        ...init.headers,
      },
    });
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    throw new ApiError(OFF);
  }
  const body = await response.json().catch(() => null);
  if (response.ok && body) return body as T;
  // Without the API behind it, the web server answers with something that is not JSON.
  if (!body) throw new ApiError(OFF);
  if (response.status === 401 && path !== "/auth/login") whoChanged();
  const detail = typeof body.detail === "string" ? body.detail : "That could not be used.";
  throw new ApiError(detail, body.sources ?? []);
}

export const getMe = () => call<Me>("/auth/me");

export const signUp = (name: string, email: string, password: string, invite = "") =>
  call<{ user: User }>("/auth/signup", { method: "POST", body: JSON.stringify({ name, email, password, ...(invite ? { invite } : {}) }) }).then((r) => r.user);

export const logIn = (email: string, password: string) =>
  call<{ user: User }>("/auth/login", { method: "POST", body: JSON.stringify({ email, password }) }).then((r) => r.user);

export const logOut = () => call<{ user: null }>("/auth/logout", { method: "POST" });

export const rename = (name: string, user: string) =>
  call<{ user: User }>("/auth/name", { method: "POST", body: JSON.stringify({ name }) }, user).then((r) => r.user);

export const changePassword = (current: string, next: string, user: string) =>
  call<{ user: User }>("/auth/password", { method: "POST", body: JSON.stringify({ current, new: next }) }, user);

export const getPeople = (user: string, signal?: AbortSignal) =>
  call<{ people: Person[]; roles: User[] }>("/auth/people", { signal }, user);

export const changeRole = (id: string, role: string, user: string) =>
  call<{ person: Person }>(`/auth/people/${encodeURIComponent(id)}/role`, { method: "POST", body: JSON.stringify({ role }) }, user).then(
    (r) => r.person,
  );

export const resetPassword = (id: string, user: string) =>
  call<{ password: string }>(`/auth/people/${encodeURIComponent(id)}/password`, { method: "POST" }, user).then((r) => r.password);

export const getUsage = (user: string, signal?: AbortSignal) =>
  call<{ days: UsageDay[] }>("/usage", { signal }, user).then((r) => r.days);

export const getUsers = () => call<{ users: User[] }>("/users").then((r) => r.users);

export const getDocuments = (user: string, signal?: AbortSignal) =>
  call<{ documents: Doc[] }>("/documents", { signal }, user).then((r) => r.documents);

/** The body is the file itself. Its name goes in a header, because addresses are logged. */
export const uploadDocument = (file: File, access: string, user: string) =>
  call<{ document: Doc; passages: number }>(
    "/documents",
    { method: "POST", body: file, headers: { "X-File-Name": encodeURIComponent(file.name), "X-File-Access": access } },
    user,
  );

export const ask = (question: string, user: string, { sources, rerank }: Preferences, signal?: AbortSignal) =>
  call<Answer>(
    "/ask",
    { method: "POST", body: JSON.stringify({ question, use_rerank: rerank, ...(sources ? { top_k: sources } : {}) }), signal },
    user,
  );

export const getReviews = (user: string) =>
  call<{ reviews: ReviewSummary[] }>("/reviews", {}, user).then((r) => r.reviews);

export const getReview = (id: string, user: string, signal?: AbortSignal) =>
  call<Review>(`/reviews/${encodeURIComponent(id)}`, { signal }, user);

export const startReview = (documentId: string, user: string) =>
  call<{ review_id: string }>("/reviews", { method: "POST", body: JSON.stringify({ document_id: documentId }) }, user);

export const decide = (id: string, decisions: Record<string, Decision>, user: string) =>
  call<Review>(
    `/reviews/${encodeURIComponent(id)}/decision`,
    { method: "POST", body: JSON.stringify({ decisions }) },
    user,
  );
