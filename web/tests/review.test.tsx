import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useSyncExternalStore } from "react";
import { beforeEach, expect, it, vi } from "vitest";
import { AskPage } from "@/components/ask-page";
import { DocumentsPage } from "@/components/documents-page";
import { ReviewPage } from "@/components/review-page";
import { SessionProvider } from "@/components/session";
import { SiteHeader } from "@/components/site-header";

// a stand-in for Next's router: links change the page inside one session
const nav = vi.hoisted(() => {
  let path = "/";
  let changed = () => {};
  return {
    path: () => path,
    go: (to: string) => {
      path = to;
      changed();
    },
    subscribe: (listener: () => void) => {
      changed = listener;
      return () => {};
    },
  };
});
const usePath = () => useSyncExternalStore(nav.subscribe, nav.path);
vi.mock("next/navigation", () => ({ usePathname: () => nav.path() }));
vi.mock("next/link", () => ({
  default: ({ href, onClick, ...rest }: React.ComponentProps<"a"> & { href: string }) => (
    <a
      {...rest}
      href={href}
      onClick={(e) => {
        e.preventDefault();
        onClick?.(e);
        nav.go(href);
      }}
    />
  ),
}));

const PAGES: Record<string, React.ComponentType> = { "/": AskPage, "/review": ReviewPage, "/documents": DocumentsPage };
function App() {
  const Page = PAGES[usePath()];
  return (
    <SessionProvider>
      <SiteHeader />
      <Page />
    </SessionProvider>
  );
}

function openApp(at: string) {
  nav.go(at);
  render(<App />);
}

const PUBLIC = [
  { id: "abc-msa", title: "abc company master services agreement" },
  { id: "nls", title: "NlsPharmaceuticsLtd 20200228 F 1 EX 10.14 12029046 EX 10.14 Development Agreement" },
];
const MINUTES = { id: "minutes", title: "board minutes 2026 q3" };
const quote = "Either party gives ninety (90) days written notice. <img src=x onerror=alert(1)>";
const RUNNING = {
  status: "running", error: null, review_id: "r1", doc_id: "abc-msa", today: "2026-12-24",
  steps: [{ by: "agent", tool: "search_documents", args: { query: "end date", document_id: "abc-msa" } }],
  facts: null, helped: null, assessment: null, drafts: null, saved: null,
};
const WAITING = {
  ...RUNNING,
  status: "waiting",
  facts: {
    term_end: { value: "2027-02-14", quote: "expiring on 14 February 2027", doc_id: "abc-msa", section: "12.1" },
    notice: { value: { n: 90, unit: "day" }, quote, doc_id: "abc-msa", section: "12.3" },
  },
  helped: ["notice"],
  assessment: { findings: [{ level: "problem", text: "The notice deadline has passed.", source: "Policy 5.4" }] },
  drafts: [
    { id: "email", kind: "email", title: "Renewal email", to: "the CFO", body: "Good day" },
    { id: "reminder", kind: "reminder", title: "Decide on renewal", date: "2027-11-09", body: "Give notice" },
  ],
};
const DONE = { ...WAITING, status: "done", saved: ["r1-reminder.ics"] };

let sent: { path: string; user: string | null; body: unknown }[];
let looks: unknown[];
let reviews: unknown[];
let hold: Promise<void> | null;
let refuse: { status: number; detail: string } | null;

beforeEach(() => {
  sent = [];
  looks = [WAITING];
  reviews = [];
  refuse = null;
  hold = null;
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const user = new Headers(init.headers).get("X-User");
    const path = url.replace("/api", "");
    const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
    if (path === "/auth/me") return json({ login: false, google: false, user: null });
    if (path === "/users")
      return json({ users: [{ id: "board", name: "Board member", sees: ["public", "board"] }, { id: "guest", name: "Guest", sees: ["public"] }] });
    if (path === "/documents") await hold;
    if (path === "/documents") return json({ documents: user === "board" ? [...PUBLIC, MINUTES] : PUBLIC });
    if (init.method === "POST") {
      sent.push({ path, user, body: JSON.parse(String(init.body)) });
      if (refuse) return json({ detail: refuse.detail }, refuse.status);
      return path === "/reviews" ? json({ review_id: "r1", status: "running" }, 202) : json(DONE);
    }
    if (path === "/reviews") return json({ reviews: user === "guest" ? reviews : [] });
    return json(looks.length > 1 ? looks.shift() : looks[0]);
  });
});

type U = ReturnType<typeof userEvent.setup>;
async function become(u: U, name: string) {
  await u.click(screen.getByLabelText("Acting as"));
  await u.click(await screen.findByRole("option", { name: new RegExp(name) }));
}
async function reviewAbc() {
  openApp("/documents");
  const u = userEvent.setup();
  await u.click(await screen.findByRole("link", { name: "Review ABC Company Master Services Agreement" }));
  await u.click(await screen.findByRole("button", { name: "Start review" }));
  return u;
}
const draft = (name: string) => within(screen.getByRole("article", { name }));
const confirm = () => screen.getByRole("button", { name: "Confirm decisions" });

it("lists only what the user may see, with readable names", async () => {
  openApp("/documents");
  const u = userEvent.setup();
  expect(await screen.findByText("Nls Pharmaceutics Ltd: Development Agreement")).toBeInTheDocument();
  expect(screen.getByText("2 open to Guest")).toBeInTheDocument();
  expect(screen.queryByText(/Board Minutes/)).toBeNull();
  await become(u, "Board member");
  expect(await screen.findByText("Board Minutes 2026 Q3")).toBeInTheDocument();
  await u.type(screen.getByLabelText("Search documents by name"), "pharma dev");
  expect(within(screen.getByRole("list", { name: "Documents" })).getAllByRole("listitem")).toHaveLength(1);
  await u.clear(screen.getByLabelText("Search documents by name"));
  await u.type(screen.getByLabelText("Search documents by name"), "abc development");
  expect(screen.getByText("No document name matches that.")).toBeInTheDocument();
});

it("clears the last user's documents at once, before the new list arrives", async () => {
  openApp("/documents");
  const u = userEvent.setup();
  await screen.findByText("2 open to Guest");
  await become(u, "Board member");
  await screen.findByText("Board Minutes 2026 Q3");
  let arrive!: () => void;
  hold = new Promise((r) => (arrive = r));
  await become(u, "Guest");
  expect(screen.queryByText("Board Minutes 2026 Q3")).toBeNull();
  arrive();
  expect(await screen.findByText("2 open to Guest")).toBeInTheDocument();
});

it("cannot start a review of a document the last user picked", async () => {
  openApp("/documents");
  const u = userEvent.setup();
  await screen.findByText("2 open to Guest");
  await become(u, "Board member");
  await u.click(await screen.findByRole("link", { name: "Review Board Minutes 2026 Q3" }));
  expect(screen.getByRole("button", { name: "Start review" })).toBeEnabled();
  await become(u, "Guest");
  expect(screen.getByRole("button", { name: "Start review" })).toBeDisabled();
});

it("forgets the picked document when a page is opened from the menu", async () => {
  openApp("/documents");
  const u = userEvent.setup();
  await u.click(await screen.findByRole("link", { name: "Review ABC Company Master Services Agreement" }));
  expect(screen.getByLabelText("Contract")).toHaveValue("ABC Company Master Services Agreement");
  await u.click(screen.getByRole("link", { name: "Ask" }));
  expect(screen.getByLabelText("Your question")).toHaveValue("");
});

it("does not carry a hidden document's name to the next user", async () => {
  openApp("/documents");
  const u = userEvent.setup();
  await screen.findByText("2 open to Guest");
  await become(u, "Board member");
  await u.click(await screen.findByRole("link", { name: "Ask about Board Minutes 2026 Q3" }));
  expect(await screen.findByLabelText("Your question")).toHaveValue("In the Board Minutes 2026 Q3, ");
  await become(u, "Guest");
  await screen.findByText(/2 documents are open to Guest/);
  expect(screen.getByLabelText("Your question")).toHaveValue("");
  await u.click(screen.getByRole("link", { name: "Renewal review" }));
  expect(await screen.findByLabelText("Contract")).toHaveValue("");
});

it("keeps the chosen user while moving between pages", async () => {
  openApp("/");
  const u = userEvent.setup();
  await screen.findByText(/open to Guest/);
  await become(u, "Board member");
  await u.click(screen.getByRole("link", { name: "Documents" }));
  expect(await screen.findByText("3 open to Board member")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Documents" })).toHaveAttribute("aria-current", "page");
});

it("starts a review as the user, and follows it until it waits", async () => {
  looks = [RUNNING, WAITING];
  // only this one: faking animation frames too would leave menus stuck in later tests
  vi.useFakeTimers({ shouldAdvanceTime: true, toFake: ["setTimeout", "clearTimeout"] });
  try {
    await reviewAbc();
    expect(sent).toEqual([{ path: "/reviews", user: "guest", body: { document_id: "abc-msa" } }]);
    expect(await screen.findByText("Searched for “end date” in ABC Company Master Services Agreement")).toBeInTheDocument();
    expect(screen.queryByText("Your decision")).toBeNull();
    await act(() => vi.advanceTimersByTimeAsync(2100));
    expect(await screen.findByText("Your decision")).toBeInTheDocument();
  } finally {
    vi.useRealTimers();
  }
});

it("shows each fact's own quote, as text, and says what was not found", async () => {
  const u = await reviewAbc();
  expect(await screen.findByRole("article", { name: "Evidence for Term ends" })).toHaveTextContent("expiring on 14 February 2027");
  await u.click(screen.getByRole("button", { name: /Notice to stop renewal 90 days/ }));
  const evidence = screen.getByRole("article", { name: "Evidence for Notice to stop renewal" });
  expect(evidence).toHaveTextContent("Section 12.3 · found by the backup checklist");
  expect(evidence).toHaveTextContent("<img src=x onerror=alert(1)>");
  expect(document.querySelector("img[src=x]")).toBeNull();
  expect(screen.getByRole("button", { name: /Price increase limit Not found/ })).toBeDisabled();
});

it("sends nothing until every draft is decided and confirmed", async () => {
  const u = await reviewAbc();
  await screen.findByText("Your decision");
  sent = [];
  expect(screen.getAllByRole("radio").every((r) => !(r as HTMLInputElement).checked)).toBe(true);
  expect(confirm()).toBeDisabled();
  await u.click(draft("Renewal email").getByLabelText("Reject"));
  expect(confirm()).toBeDisabled();
  await u.click(draft("Decide on renewal").getByLabelText("Approve"));
  expect(sent).toEqual([]);
  await u.click(confirm());
  expect(await screen.findByText("Saved. Nothing was sent.")).toBeInTheDocument();
  expect(sent).toEqual([
    { path: "/reviews/r1/decision", user: "guest", body: { decisions: { email: { action: "reject" }, reminder: { action: "approve" } } } },
  ]);
  expect(screen.getByText("r1-reminder.ics")).toBeInTheDocument();
});

it("sends edited text, but never an empty edit or text that was then approved as it was", async () => {
  const u = await reviewAbc();
  await screen.findByText("Your decision");
  sent = [];
  await u.click(draft("Decide on renewal").getByLabelText("Edit"));
  await u.type(screen.getByLabelText("New text for: Decide on renewal"), " now");
  await u.click(draft("Decide on renewal").getByLabelText("Approve"));
  await u.click(draft("Renewal email").getByLabelText("Edit"));
  const box = screen.getByLabelText("New text for: Renewal email");
  await u.clear(box);
  expect(confirm()).toBeDisabled();
  await u.type(box, "Dear CFO");
  await u.click(confirm());
  await waitFor(() => expect(sent).toHaveLength(1));
  expect(sent[0].body).toEqual({ decisions: { email: { action: "edit", body: "Dear CFO" }, reminder: { action: "approve" } } });
});

it("keeps the choices when saving is refused", async () => {
  const u = await reviewAbc();
  await screen.findByText("Your decision");
  await u.click(draft("Renewal email").getByLabelText("Reject"));
  await u.click(draft("Decide on renewal").getByLabelText("Reject"));
  refuse = { status: 409, detail: "This review is not waiting for a decision." };
  await u.click(confirm());
  expect(await screen.findByRole("alert")).toHaveTextContent("not waiting for a decision");
  expect(draft("Renewal email").getByLabelText("Reject")).toBeChecked();
  expect(confirm()).toBeEnabled();
});

it("says when another review is running", async () => {
  refuse = { status: 409, detail: "Another review is running. Try again in a minute or two." };
  await reviewAbc();
  expect(await screen.findByRole("alert")).toHaveTextContent("Another review is running");
});

it("reopens a waiting review, and clears it when the user changes", async () => {
  reviews = [{ review_id: "r1", doc_id: "abc-msa", today: "2026-12-24", status: "waiting" }];
  openApp("/review");
  const u = userEvent.setup();
  await u.click(await screen.findByRole("button", { name: /ABC Company Master Services Agreement 24 December 2026/ }));
  expect(await screen.findByText("The notice deadline has passed.")).toBeInTheDocument();
  await become(u, "Board member");
  await waitFor(() => expect(screen.queryByText("The notice deadline has passed.")).toBeNull());
  expect(screen.queryByText("Waiting for you")).toBeNull();
});

it("shows why a review failed", async () => {
  looks = [{ ...RUNNING, status: "failed", error: "Cannot reach the LLM. Try: ollama serve" }];
  await reviewAbc();
  expect(await screen.findByRole("alert")).toHaveTextContent("ollama serve");
  expect(screen.queryByText("Your decision")).toBeNull();
});
