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

export class ApiError extends Error {
  /** Passages that were found before the failure, if any. */
  constructor(message: string, readonly sources: Source[] = []) {
    super(message);
  }
}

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
  const detail = typeof body.detail === "string" ? body.detail : "That question could not be used.";
  throw new ApiError(detail, body.sources ?? []);
}

export const getUsers = () => call<{ users: User[] }>("/users").then((r) => r.users);

export const getDocuments = (user: string, signal?: AbortSignal) =>
  call<{ documents: Doc[] }>("/documents", { signal }, user).then((r) => r.documents);

export const ask = (question: string, user: string, signal?: AbortSignal) =>
  call<Answer>("/ask", { method: "POST", body: JSON.stringify({ question }), signal }, user);
