import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { DocumentsPage } from "@/components/documents-page";
import { SessionProvider, useSession } from "@/components/session";

const ADA = { id: "a", name: "Ada", sees: ["public", "hr", "board"], admin: true };
const BOB = { id: "b", name: "Bob", sees: ["public"], admin: false };
let me: typeof ADA;
let sent: { headers: Record<string, string>; body: unknown }[];
let reply: () => Promise<Response>;
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

beforeEach(() => {
  me = ADA;
  sent = [];
  reply = async () => json({ document: { id: "pay", title: "pay" }, passages: 2 }, 201);
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    if (url === "/api/auth/me") return json({ login: true, google: false, user: me });
    if (url === "/api/documents" && init.method === "POST") {
      sent.push({ headers: init.headers as Record<string, string>, body: init.body });
      return reply();
    }
    return json({ documents: [{ id: "old", title: "old" }] });
  });
});

function Switch() {
  const { signedIn } = useSession();
  return <button onClick={() => signedIn(BOB)}>Become Bob</button>;
}
async function open() {
  render(<SessionProvider><Switch /><DocumentsPage /></SessionProvider>);
  await screen.findByRole("list", { name: "Documents" });
  return userEvent.setup();
}
const file = (name = "pay.txt", size?: number) => {
  const f = new File(["hello"], name);
  if (size) Object.defineProperty(f, "size", { value: size });
  return f;
};
const choose = (f: File) => fireEvent.change(screen.getByLabelText("File"), { target: { files: [f] } });
const add = () => screen.getByRole("button", { name: "Add document" });
const rows = () => screen.getAllByRole("listitem").length;

it("is offered to admins only", async () => {
  me = BOB;
  await open();
  expect(screen.queryByRole("button", { name: "Upload a document" })).toBeNull();
});

it("needs a file and a choice of who can see it, with none made beforehand", async () => {
  const u = await open();
  await u.click(screen.getByRole("button", { name: "Upload a document" }));
  for (const r of screen.getAllByRole("radio")) expect(r).not.toBeChecked();
  expect(add()).toBeDisabled();
  choose(file());
  expect(add()).toBeDisabled();
  await u.click(screen.getByRole("radio", { name: "Only people with HR access" }));
  expect(add()).toBeEnabled();
});

it("sends the file as it is, and lists it when it is ready", async () => {
  const u = await open();
  await u.click(screen.getByRole("button", { name: "Upload a document" }));
  const f = file("Größe pay.txt");
  choose(f);
  await u.click(screen.getByRole("radio", { name: "Only people with HR access" }));
  await u.click(add());
  expect(await screen.findByRole("status")).toHaveTextContent("is ready to search. Only people with HR access can see it.");
  expect(sent).toHaveLength(1);
  expect(sent[0].body).toBe(f);
  expect(sent[0].headers).toEqual({ "X-User": "a", "X-File-Name": "Gr%C3%B6%C3%9Fe%20pay.txt", "X-File-Access": "hr" });
  expect(rows()).toBe(2);
  // the next upload starts with nothing chosen
  await u.click(screen.getByRole("button", { name: "Upload a document" }));
  for (const r of screen.getAllByRole("radio")) expect(r).not.toBeChecked();
  expect(add()).toBeDisabled();
});

it("shows why a file was refused, and keeps the form", async () => {
  reply = async () => json({ detail: "There is already a document with this name." }, 409);
  const u = await open();
  await u.click(screen.getByRole("button", { name: "Upload a document" }));
  choose(file());
  await u.click(screen.getByRole("radio", { name: "Everyone" }));
  await u.click(add());
  expect(await screen.findByRole("alert")).toHaveTextContent("already a document");
  expect(add()).toBeEnabled();
  expect(rows()).toBe(1);
});

it.each([[file("run.exe"), "Use a PDF"], [file("big.pdf", 26 * 1024 * 1024), "larger than 25 MB"]])(
  "refuses %o before sending it",
  async (f, why) => {
    const u = await open();
    await u.click(screen.getByRole("button", { name: "Upload a document" }));
    await u.click(screen.getByRole("radio", { name: "Everyone" }));
    choose(f);
    expect(screen.getByRole("alert")).toHaveTextContent(why);
    expect(add()).toBeDisabled();
  },
);

it("does not show a late upload to the next person", async () => {
  let finish: (r: Response) => void = () => {};
  reply = () => new Promise((r) => (finish = r));
  const u = await open();
  await u.click(screen.getByRole("button", { name: "Upload a document" }));
  choose(file());
  await u.click(screen.getByRole("radio", { name: "Only people with Board access" }));
  await u.click(add());
  expect(screen.getByRole("button", { name: "Adding…" })).toBeDisabled();
  await u.click(screen.getByRole("button", { name: "Become Bob" }));
  await screen.findByText(/open to Bob/);
  await waitFor(() => expect(rows()).toBe(1));
  await act(async () => finish(json({ document: { id: "pay", title: "pay" }, passages: 2 }, 201)));
  expect(screen.queryByText("pay")).toBeNull();
  expect(rows()).toBe(1);
});
