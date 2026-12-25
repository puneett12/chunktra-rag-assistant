/** Everything the page asks of the Python API. All rules and permissions live there. */

export type User = { id: string; name: string; sees: string[] };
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

const OFF = "The API is not running. Start it with: make api";

async function call<T>(path: string, init: RequestInit = {}, user?: string): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      ...init,
      cache: "no-store",
      headers: {
        ...(init.body ? { "Content-Type": "application/json" } : {}),
        ...(user ? { "X-User": user } : {}),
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
  const detail = typeof body.detail === "string" ? body.detail : "That could not be used.";
  throw new ApiError(detail, body.sources ?? []);
}

export const getUsers = () => call<{ users: User[] }>("/users").then((r) => r.users);

export const getDocuments = (user: string, signal?: AbortSignal) =>
  call<{ documents: Doc[] }>("/documents", { signal }, user).then((r) => r.documents);

export const ask = (question: string, user: string, signal?: AbortSignal) =>
  call<Answer>("/ask", { method: "POST", body: JSON.stringify({ question }), signal }, user);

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
