import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { AskPage } from "@/components/ask-page";
import { SessionProvider } from "@/components/session";
import { SiteHeader } from "@/components/site-header";

vi.mock("next/navigation", () => ({ usePathname: () => "/" }));

const USERS = [
  { id: "hr", name: "HR manager", sees: ["public", "hr"] },
  { id: "guest", name: "Guest", sees: ["public"] },
];
const source = (n: number, text: string) => ({ n, chunk_id: `c${n}`, title: `doc ${n}`, page: n, section: "", text });
const GOOD = {
  answer: "The retention payment is 9,750 USD for engineers [2].",
  grounded: true,
  sources: [
    source(1, "Something else entirely."),
    source(2, "The retention payment for engineers is 9,750 USD. <img src=x onerror=alert(1)>\n\n<img src=y onerror=alert(2)>"),
  ],
};

type Reply = { status?: number; body: unknown } | Promise<{ status?: number; body: unknown }>;
let reply: Reply;
let asked: { user: string | null; question: string; signal: AbortSignal }[];

beforeEach(() => {
  asked = [];
  reply = { body: GOOD };
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const user = new Headers(init.headers).get("X-User");
    const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
    if (url === "/api/auth/me") return json({ login: false, google: false, user: null });
    if (url === "/api/users") return json({ users: USERS });
    if (url === "/api/documents") return json({ documents: Array.from({ length: user === "hr" ? 3 : 2 }, (_, i) => ({ id: `d${i}`, title: `d ${i}` })) });
    asked.push({ user, question: JSON.parse(String(init.body)).question, signal: init.signal! });
    const r = await reply;
    return typeof r.body === "string" ? new Response(r.body, { status: r.status }) : json(r.body, r.status);
  });
});

async function open() {
  render(
    <SessionProvider>
      <SiteHeader />
      <AskPage />
    </SessionProvider>,
  );
  await screen.findByText(/2 documents are open to Guest/);
  return userEvent.setup();
}
async function askIt(u: ReturnType<typeof userEvent.setup>, q = "How much is it?") {
  await u.clear(screen.getByLabelText("Your question"));
  await u.type(screen.getByLabelText("Your question"), `${q}{Enter}`);
}
async function become(u: ReturnType<typeof userEvent.setup>, name: string) {
  await u.click(screen.getByLabelText("Acting as"));
  await u.click(await screen.findByRole("option", { name: new RegExp(name) }));
}

it("starts as the guest and asks as the guest", async () => {
  const u = await open();
  await askIt(u);
  await screen.findByText(/9,750 USD for engineers/);
  expect(asked.map(({ user, question }) => ({ user, question }))).toEqual([{ user: "guest", question: "How much is it?" }]);
});

it("opens the cited passage, not simply the first, and marks the sentence", async () => {
  const u = await open();
  await askIt(u);
  const passage = await screen.findByRole("article", { name: "Source 2" });
  expect(passage.querySelector("mark")).toHaveTextContent("The retention payment for engineers is 9,750 USD.");
  await u.click(within(screen.getByRole("list", { name: "Sources" })).getByRole("button", { name: /Doc 1/ }));
  await screen.findByRole("article", { name: "Source 1" });
});

it("shows document text as text, never as a page element", async () => {
  const u = await open();
  await askIt(u);
  await screen.findByRole("article", { name: "Source 2" });
  expect(document.querySelector("img")).toBeNull();
  expect(screen.getByText(/<img src=x/)).toBeInTheDocument();
  expect(screen.getByText(/<img src=y/)).toBeInTheDocument();
});

it("asks as the chosen user, and clears the last person's answer", async () => {
  const u = await open();
  await become(u, "HR manager");
  await screen.findByText(/3 documents are open to HR manager/);
  await askIt(u);
  await screen.findByText(/9,750 USD for engineers/);
  expect(asked[0].user).toBe("hr");
  await become(u, "Guest");
  await waitFor(() => expect(screen.queryByText(/9,750/)).toBeNull());
});

it("drops an answer that arrives after switching user", async () => {
  const u = await open();
  await become(u, "HR manager");
  let arrive!: (r: { body: unknown }) => void;
  reply = new Promise((r) => (arrive = r));
  await askIt(u);
  await screen.findByText(/Searching 3 documents/);
  await become(u, "Guest");
  expect(asked[0].signal.aborted).toBe(true);
  arrive({ body: GOOD });
  await screen.findByText(/2 documents are open to Guest/);
  await new Promise((r) => setTimeout(r, 50));
  expect(screen.queryByText(/9,750/)).toBeNull();
});

it("says no answer was found without hinting at hidden documents", async () => {
  reply = { body: { answer: "The provided documents do not contain enough information to answer this.", grounded: false, sources: [] } };
  const u = await open();
  await askIt(u);
  expect(await screen.findByText("No answer found in the documents available to you.")).toBeInTheDocument();
});

it("shows the reason for a failure and the passages found before it", async () => {
  reply = { status: 503, body: { detail: "Cannot reach the LLM. Try: ollama serve", sources: GOOD.sources } };
  const u = await open();
  await askIt(u);
  expect(await screen.findByRole("alert")).toHaveTextContent("Try: ollama serve");
  expect(screen.getByRole("article", { name: "Source 1" })).toBeInTheDocument();
});

it("says how to start the API when it is not running", async () => {
  reply = { status: 500, body: "Internal Server Error" };
  const u = await open();
  await askIt(u);
  expect(await screen.findByRole("alert")).toHaveTextContent("make api");
});

it("does not send an empty question, and Shift+Enter only adds a line", async () => {
  const u = await open();
  await askIt(u, "  ");
  await u.type(screen.getByLabelText("Your question"), "first{Shift>}{Enter}{/Shift}second");
  expect(asked).toEqual([]);
  expect(screen.getByLabelText("Your question")).toHaveValue("  first\nsecond");
});
