import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { AuthPage } from "@/components/auth-page";
import { DocumentsPage } from "@/components/documents-page";
import { Gate } from "@/components/gate";
import { SessionProvider } from "@/components/session";
import { SiteHeader } from "@/components/site-header";

const nav = vi.hoisted(() => ({ path: "/", query: "", changed: () => {} }));
vi.mock("next/navigation", async () => {
  const { useSyncExternalStore } = await import("react");
  const subscribe = (f: () => void) => {
    nav.changed = f;
    return () => {};
  };
  const router = {
    replace: (to: string) => {
      nav.path = to;
      nav.changed();
    },
  };
  return {
    usePathname: () => useSyncExternalStore(subscribe, () => nav.path),
    useSearchParams: () => new URLSearchParams(nav.query),
    useRouter: () => router,
  };
});

const ANN = { id: "acct-ann", name: "Ann", email: "ann@example.com", sees: ["public"] };
const BOB = { id: "acct-bob", name: "Bob", email: "bob@example.com", sees: ["public", "board"] };
let me: { login: boolean; google: boolean; user: typeof ANN | null };
let sent: { path: string; body: unknown }[];
let refuse: { status: number; detail: string } | null;

beforeEach(() => {
  me = { login: true, google: false, user: null };
  sent = [];
  refuse = null;
  nav.query = "";
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const path = url.replace("/api", "");
    const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
    if (path === "/auth/me") return json(me);
    if (path === "/users") return json({ users: [{ id: "guest", name: "Guest", sees: ["public"] }] });
    if (path === "/documents") {
      const asked = new Headers(init.headers).get("X-User");
      if (me.login && asked !== me.user?.id) return json({ detail: "Log in to continue." }, 401);
      return json({ documents: [{ id: "x", title: asked === BOB.id ? "board minutes" : "public terms" }] });
    }
    sent.push({ path, body: init.body ? JSON.parse(String(init.body)) : null });
    if (refuse) return json({ detail: refuse.detail }, refuse.status);
    me = { ...me, user: path === "/auth/logout" ? null : ANN };
    return json({ user: me.user });
  });
});

function Page() {
  nav.changed();
  return nav.path === "/login" ? <AuthPage mode="login" /> : nav.path === "/signup" ? <AuthPage mode="signup" /> : <DocumentsPage />;
}
function open(path: string) {
  nav.path = path;
  render(
    <SessionProvider>
      <SiteHeader />
      <Gate>
        <Page />
      </Gate>
    </SessionProvider>,
  );
  return userEvent.setup();
}
async function fillIn(u: ReturnType<typeof userEvent.setup>) {
  await u.type(await screen.findByLabelText("Email"), "ann@example.com");
  await u.type(screen.getByLabelText("Password"), "correct horse");
}

it("sends a visitor to the login page, then shows their documents", async () => {
  const u = open("/documents");
  await fillIn(u);
  expect(screen.queryByRole("navigation")).toBeNull();
  await u.click(screen.getByRole("button", { name: "Log in" }));
  expect(await screen.findByText("Public Terms")).toBeInTheDocument();
  expect(sent).toEqual([{ path: "/auth/login", body: { email: "ann@example.com", password: "correct horse" } }]);
  expect(nav.path).toBe("/");
  expect(screen.getByText("Ann")).toBeInTheDocument();
  expect(screen.queryByLabelText("Acting as")).toBeNull();
});

it("signs up with a name, and says what a new account sees", async () => {
  const u = open("/signup");
  await fillIn(u);
  await u.type(screen.getByLabelText("Name"), "Ann");
  expect(screen.getByText(/New accounts see public documents/)).toBeInTheDocument();
  expect(screen.getByLabelText("Password")).toHaveAttribute("type", "password");
  await u.click(screen.getByRole("button", { name: "Sign up" }));
  await screen.findByText("Public Terms");
  expect(sent[0]).toEqual({ path: "/auth/signup", body: { name: "Ann", email: "ann@example.com", password: "correct horse" } });
});

it("says why a login failed and lets the person try again", async () => {
  refuse = { status: 401, detail: "That email or password is not right." };
  const u = open("/login");
  await fillIn(u);
  await u.click(screen.getByRole("button", { name: "Log in" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("not right");
  expect(screen.getByLabelText("Email")).toHaveValue("ann@example.com");
  expect(screen.getByRole("button", { name: "Log in" })).toBeEnabled();
});

it("offers Google only when it is set up", async () => {
  open("/login");
  await screen.findByLabelText("Email");
  expect(screen.queryByText("Continue with Google")).toBeNull();
});

it("goes to Google with a full page visit", async () => {
  me.google = true;
  open("/login");
  expect(await screen.findByRole("link", { name: "Continue with Google" })).toHaveAttribute("href", "/api/auth/google");
});

it.each([
  ["problem=password", /already has an account with a password/],
  ["problem=invite", /need an invite code/],
  ["problem=%3Cb%3Ehello", null],
  ["problem=constructor", null],
])("explains %s only if it is one of ours", async (query, words) => {
  nav.query = query;
  open("/login");
  await screen.findByLabelText("Email");
  if (words) expect(screen.getByRole("alert")).toHaveTextContent(words);
  else expect(screen.queryByRole("alert")).toBeNull();
});

it("clears everything on log out", async () => {
  me.user = ANN;
  const u = open("/documents");
  await screen.findByText("Public Terms");
  await u.click(screen.getByRole("button", { name: "Log out" }));
  expect(await screen.findByLabelText("Password")).toBeInTheDocument();
  expect(screen.queryByText("Public Terms")).toBeNull();
  expect(screen.queryByText("Ann")).toBeNull();
  expect(sent.map((s) => s.path)).toEqual(["/auth/logout"]);
});

it("follows along when somebody else logs in from another tab", async () => {
  me.user = BOB;
  const first = vi.mocked(fetch);
  let asked = 0;
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    // Ann took over between this page learning who it is and asking for documents
    if (url === "/api/documents" && asked++ === 0) me = { ...me, user: ANN };
    return first(url, init);
  });
  open("/documents");
  expect(await screen.findByText("Public Terms")).toBeInTheDocument();
  expect(screen.getByText("Ann")).toBeInTheDocument();
  expect(screen.queryByText("Bob")).toBeNull();
});

it("goes back to the login page when the session has run out", async () => {
  me.user = ANN;
  const first = vi.mocked(fetch);
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    if (url === "/api/documents") me = { ...me, user: null };
    return first(url, init);
  });
  open("/documents");
  expect(await screen.findByRole("button", { name: "Log in" })).toBeInTheDocument();
});

it("leaves the demo as it was when login is off", async () => {
  me.login = false;
  open("/login");
  expect(await screen.findByLabelText("Acting as")).toBeInTheDocument();
  await waitFor(() => expect(nav.path).toBe("/"));
  expect(screen.queryByText("Log out")).toBeNull();
});

it.each(["/login", "/signup"])("shows one logo on %s, above the form", async (path) => {
  open(path);
  const title = await screen.findByRole("heading", { level: 1 });
  const logo = screen.getByRole("link", { name: "Chunktra home" });
  expect(screen.getByRole("main")).toContainElement(logo);
  expect(logo.compareDocumentPosition(title) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(screen.getByRole("button", { name: /light and dark/ })).toBeInTheDocument();
});

it("asks for an invite code only where one is needed, and sends it", async () => {
  Object.assign(me, { invite: true });
  const u = open("/signup");
  await fillIn(u);
  await u.type(screen.getByLabelText("Name"), "Ann");
  const code = screen.getByLabelText("Invite code");
  expect(code).toBeRequired();
  await u.type(code, "ab12-cd34");
  await u.click(screen.getByRole("button", { name: "Sign up" }));
  await screen.findByText("Public Terms");
  expect(sent[0].body).toMatchObject({ invite: "ab12-cd34" });
});

it("does not ask for a code to log in, or where sign-up is open", async () => {
  Object.assign(me, { invite: true });
  open("/login");
  await screen.findByLabelText("Email");
  expect(screen.queryByLabelText("Invite code")).toBeNull();
});

it("leaves the code out where sign-up is open", async () => {
  open("/signup");
  await screen.findByLabelText("Name");
  expect(screen.queryByLabelText("Invite code")).toBeNull();
});

it("says where questions go when an online AI writes the answers", async () => {
  me = { ...me, online_ai: true } as typeof me;
  open("/signup");
  expect(await screen.findByText(/sent to an online AI service/)).toBeInTheDocument();
});

it("says nothing of the kind when the AI runs on the same computer", async () => {
  open("/signup");
  await screen.findByLabelText("Name");
  expect(screen.queryByText(/online AI service/)).toBeNull();
});
