"use client";

import { Upload } from "lucide-react";
import { useState } from "react";
import { useSession } from "@/components/session";
import { Button } from "@/components/ui/button";
import { told, uploadDocument, type User } from "@/lib/api";
import { niceTitle } from "@/lib/text";

const TYPES = [".pdf", ".docx", ".html", ".htm", ".txt", ".md"];
const MAX_MB = 25;

/** "hr" -> "HR", "board" -> "Board" */
const nice = (tag: string) => (tag.length <= 2 ? tag.toUpperCase() : tag[0].toUpperCase() + tag.slice(1));
const audience = (tag: string) => (tag === "public" ? "Everyone" : `Only people with ${nice(tag)} access`);
const sentence = (tag: string) => (tag === "public" ? "Everyone can see it." : `${audience(tag)} can see it.`);

function refusal(file: File) {
  if (!TYPES.some((t) => file.name.toLowerCase().endsWith(t))) return "Use a PDF, Word (.docx), HTML, .txt or .md file.";
  if (file.size > MAX_MB * 1024 * 1024) return `The file is larger than ${MAX_MB} MB.`;
  return null;
}

/** Admins only; the API checks that again. */
export function UploadDocument({ user }: { user: User }) {
  const { addDocument } = useSession();
  const [open, setOpen] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [access, setAccess] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ text: string; bad?: boolean } | null>(null);

  function close() {
    setOpen(false);
    setFile(null);
    setAccess(null);
  }

  async function send(event: React.FormEvent) {
    event.preventDefault();
    if (!file || !access || busy) return;
    setBusy(true);
    setNote(null);
    try {
      const { document } = await uploadDocument(file, access, user.id);
      addDocument(document, user.id);
      setNote({ text: `${niceTitle(document.title)} is ready to search. ${sentence(access)}` });
      close();
    } catch (e) {
      setNote({ text: told(e), bad: true });
    }
    setBusy(false);
  }

  return (
    <section aria-label="Upload" className="mt-6">
      {!open && (
        <Button className="h-10 px-4" onClick={() => { setNote(null); setOpen(true); }}>
          <Upload aria-hidden /> Upload a document
        </Button>
      )}
      {open && (
        <form onSubmit={send} className="max-w-xl rounded-xl border bg-card p-6">
          <label htmlFor="upload-file" className="block font-medium">File</label>
          <p id="upload-help" className="mt-1 text-sm text-muted-foreground">
            PDF, Word, HTML or text, up to {MAX_MB} MB. Scanned pages cannot be read yet.
          </p>
          <input
            id="upload-file"
            type="file"
            accept={TYPES.join(",")}
            aria-describedby="upload-help"
            disabled={busy}
            onChange={(e) => {
              const chosen = e.target.files?.[0] ?? null;
              const problem = chosen && refusal(chosen);
              setFile(problem ? null : chosen);
              setNote(problem ? { text: problem, bad: true } : null);
            }}
            className="mt-3 block w-full text-sm file:mr-4 file:h-9 file:cursor-pointer file:rounded-full file:border file:border-solid file:border-border file:bg-background file:px-4 file:text-sm file:text-foreground"
          />
          <fieldset className="mt-6" disabled={busy}>
            <legend className="font-medium">Who can see it?</legend>
            {user.sees.map((tag) => (
              <label key={tag} className="mt-2.5 flex items-center gap-3">
                <input
                  type="radio"
                  name="access"
                  value={tag}
                  checked={access === tag}
                  onChange={() => setAccess(tag)}
                  className="size-4 accent-primary"
                />
                {audience(tag)}
              </label>
            ))}
          </fieldset>
          <div className="mt-6 flex gap-2">
            <Button type="submit" className="h-10 px-4" disabled={!file || !access || busy}>
              {busy ? "Adding…" : "Add document"}
            </Button>
            <Button type="button" variant="ghost" className="h-10 px-4" disabled={busy} onClick={() => { setNote(null); close(); }}>
              Cancel
            </Button>
          </div>
          {busy && <p role="status" className="mt-3 text-sm text-muted-foreground">Reading the document. A long one can take a minute.</p>}
        </form>
      )}
      {note && (
        <p role={note.bad ? "alert" : "status"} className={note.bad ? "mt-3 text-sm text-destructive" : "mt-3 text-sm text-muted-foreground"}>
          {note.text}
        </p>
      )}
    </section>
  );
}
