import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ThemeProvider } from "next-themes";
import { beforeEach, expect, it, vi } from "vitest";
import { SessionProvider } from "@/components/session";
import { SettingsPage } from "@/components/settings-page";
import { SiteHeader } from "@/components/site-header";
import { ask } from "@/lib/api";
import { readPreferences } from "@/lib/preferences";

let section = "";
vi.mock("next/navigation", () => ({
  usePathname: () => "/settings",
  useSearchParams: () => new URLSearchParams(section && `section=${section}`),
}));

const ANN = { id: "a", name: "Ann", email: "ann@example.com", sees: ["public"], admin: false, has_password: true };
const PEOPLE = [
  { id: "a", name: "Ann", email: "ann@example.com", role: "admin", has_password: true },
  { id: "b", name: "Bob", email: "bob@example.com", role: "guest", has_password: true },
  { id: "g", name: "Gus", email: "gus@example.com", role: "guest", has_password: false },
];
const ROLES = [
  { id: "guest", name: "Guest", sees: ["public"] },
  { id: "admin", name: "Admin", sees: ["public", "hr"] },
];
const DAYS = Array.from({ length: 30 }, (_, i) => ({
  day: new Date(Date.UTC(2026, 10, 26 + i)).toISOString().slice(0, 10),
  questions: i === 29 ? 5 : i === 3 ? 1 : 0,
  reviews: i === 29 ? 1 : 0,
}));

let me: { login: boolean; google: boolean; user: typeof ANN | null };
let sent: { path: string; body: unknown }[];
let refuse: { status: number; detail: string } | null;

beforeEach(() => {
  localStorage.clear();
  section = "";
  sent = [];
  refuse = null;
  me = { login: true, google: false, user: ANN };
  vi.stubGlobal("matchMedia", () => ({ matches: false, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {} }));
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const path = url.replace("/api", "");
    const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
    if (path === "/auth/me") return json(me);
    if (path === "/users") return json({ users: ROLES });
    if (path === "/documents") return json({ documents: [] });
    if (path === "/usage") return json({ days: DAYS });
    if (path === "/auth/people") return refuse ? json({ detail: refuse.detail }, refuse.status) : json({ people: PEOPLE, roles: ROLES });
    const body = init.body ? JSON.parse(String(init.body)) : null;
    sent.push({ path, body });
    if (refuse) return json({ detail: refuse.detail }, refuse.status);
    if (path.endsWith("/role")) return json({ person: { ...PEOPLE[1], role: body.role } });
    if (path.startsWith("/auth/people/")) return json({ password: "Xy-new-password" });
    if (path === "/auth/name") return json({ user: { ...ANN, name: body.name } });
    return json({ user: ANN });
  });
});

async function open(at = "") {
  section = at;
  render(
    <ThemeProvider attribute="class">
      <SessionProvider>
        <SiteHeader />
        <SettingsPage />
      </SessionProvider>
    </ThemeProvider>,
  );
  await screen.findByRole("navigation", { name: "Settings" });
  return userEvent.setup();
}
const sections = () => within(screen.getByRole("navigation", { name: "Settings" })).getAllByRole("link").map((l) => l.textContent);
const heading = (name: string) => screen.queryByRole("heading", { level: 2, name });

it("shows People to admins only, even by its address", async () => {
  await open("people");
  expect(sections()).toEqual(["Profile", "Preferences", "Usage", "Plans", "Billing"]);
  expect(heading("Profile")).toBeInTheDocument();
  expect(screen.queryByText("bob@example.com")).toBeNull();
});

it("has no profile in the demo, where nobody has an account", async () => {
  me = { login: false, google: false, user: null };
  await open();
  expect(sections()).toEqual(["Preferences", "Usage", "Plans", "Billing"]);
});

it("saves a new name and shows it in the header", async () => {
  const u = await open();
  await u.clear(screen.getByLabelText("Name"));
  await u.type(screen.getByLabelText("Name"), "Ann Lee");
  await u.click(screen.getByRole("button", { name: "Save name" }));
  expect(await screen.findByText("Name saved.")).toBeInTheDocument();
  expect(within(screen.getByRole("banner")).getByText("Ann Lee")).toBeInTheDocument();
  expect(sent).toEqual([{ path: "/auth/name", body: { name: "Ann Lee" } }]);
});

it("changes the password, then empties the boxes", async () => {
  const u = await open();
  await u.type(screen.getByLabelText("Current password"), "the old one");
  await u.type(screen.getByLabelText("New password"), "the new one");
  await u.click(screen.getByRole("button", { name: "Change password" }));
  expect(await screen.findByText(/Password changed/)).toBeInTheDocument();
  expect(sent).toEqual([{ path: "/auth/password", body: { current: "the old one", new: "the new one" } }]);
  expect(screen.getByLabelText("New password")).toHaveValue("");
});

it("says why the password was not changed", async () => {
  refuse = { status: 422, detail: "Your current password is not right." };
  const u = await open();
  await u.type(screen.getByLabelText("Current password"), "wrong wrong");
  await u.type(screen.getByLabelText("New password"), "the new one");
  await u.click(screen.getByRole("button", { name: "Change password" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("not right");
  expect(screen.queryByText(/Password changed/)).toBeNull();
});

it("offers no password form to people who use Google", async () => {
  me.user = { ...ANN, has_password: false };
  await open();
  expect(screen.queryByLabelText("New password")).toBeNull();
  expect(screen.getByText(/You log in with Google/)).toBeInTheDocument();
});

it("lets an admin change somebody's access, but not their own", async () => {
  me.user = { ...ANN, admin: true };
  const u = await open("people");
  await u.click(await screen.findByLabelText("Access for bob@example.com"));
  expect(sent).toEqual([]);
  await u.click(await screen.findByRole("option", { name: /Admin/ }));
  expect(await screen.findByText("Bob now has Admin access.")).toBeInTheDocument();
  expect(screen.getByLabelText("Access for bob@example.com")).toHaveTextContent("Admin");
  expect(sent).toEqual([{ path: "/auth/people/b/role", body: { role: "admin" } }]);
  expect(screen.queryByLabelText("Access for ann@example.com")).toBeNull();
  expect(screen.getByText("You · Admin")).toBeInTheDocument();
});

it("shows the old access again when a change is refused", async () => {
  me.user = { ...ANN, admin: true };
  const u = await open("people");
  await u.click(await screen.findByLabelText("Access for bob@example.com"));
  refuse = { status: 403, detail: "Only an admin can do this." };
  await u.click(await screen.findByRole("option", { name: /Admin/ }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Only an admin");
  expect(screen.getByLabelText("Access for bob@example.com")).toHaveTextContent("Guest");
});

it("asks before resetting a password, and shows the new one", async () => {
  me.user = { ...ANN, admin: true };
  const u = await open("people");
  await u.click(await screen.findByRole("button", { name: "Reset password for bob@example.com" }));
  expect(sent).toEqual([]);
  await u.click(screen.getByRole("button", { name: "Cancel" }));
  await u.click(screen.getByRole("button", { name: "Reset password for bob@example.com" }));
  await u.click(screen.getByRole("button", { name: "Reset it" }));
  expect(await screen.findByText("Xy-new-password")).toBeInTheDocument();
  expect(sent).toEqual([{ path: "/auth/people/b/password", body: null }]);
  expect(screen.queryByRole("button", { name: "Reset password for gus@example.com" })).toBeNull();
});

it("adds up usage and draws each day to scale", async () => {
  const u = await open("usage");
  const chart = await screen.findByRole("list", { name: "Questions per day" });
  expect(screen.getByText("Questions asked").nextSibling ?? screen.getByText("Questions asked").previousSibling).toHaveTextContent("6");
  const days = within(chart).getAllByRole("listitem");
  expect(days).toHaveLength(30);
  // the most is 5, so the top of the chart is 6
  expect(parseFloat((days[29].firstChild as HTMLElement).style.height)).toBeCloseTo((5 / 6) * 100);
  expect((days[3].firstChild as HTMLElement).style.height).toMatch(/^16\.6/);
  await u.hover(days[29]);
  expect(screen.getByText("25 December 2026: 5 questions, 1 review")).toBeInTheDocument();
  expect(within(screen.getByRole("table", { hidden: true })).getAllByRole("row", { hidden: true })).toHaveLength(3);
});

it("remembers preferences and uses them for the next question", async () => {
  const u = await open("preferences");
  await u.click(screen.getByRole("switch", { name: "Reranker" }));
  const { fireEvent } = await import("@testing-library/react");
  fireEvent.change(screen.getByRole("slider"), { target: { value: "8" } });
  await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("8"));
  await ask("q", "a", readPreferences());
  expect(sent).toEqual([{ path: "/ask", body: { question: "q", use_rerank: false, top_k: 8 } }]);
  await u.click(screen.getByRole("radio", { name: "Dark" }));
  expect(document.documentElement).toHaveClass("dark");
});

it.each(["{broken", "null", '{"sources": 500}', '{"sources": "3", "rerank": "no"}'])("ignores damaged preferences: %s", (saved) => {
  localStorage.setItem("chunktra.preferences", saved);
  expect(readPreferences()).toEqual({ sources: null, rerank: true });
});

it.each(["plans", "billing"])("says that %s is only a sample and takes nothing", async (at) => {
  await open(at);
  expect(screen.getByRole("note")).toHaveTextContent(/^Sample only\./);
  const page = within(screen.getByRole("region"));
  expect(page.queryAllByRole("button")).toHaveLength(0);
  expect(page.queryAllByRole("textbox")).toHaveLength(0);
});
