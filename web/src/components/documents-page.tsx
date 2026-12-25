"use client";

import Link from "next/link";
import { useState } from "react";
import { useSession } from "@/components/session";
import { buttonVariants } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { UploadDocument } from "@/components/upload-document";
import { filed, niceTitle } from "@/lib/text";

export function DocumentsPage() {
  const { user, documents, problem } = useSession();
  // a new user starts with a clean search box
  return (
    <main className="mx-auto w-full max-w-6xl flex-1 px-6 pt-4 pb-20">
      <h1 className="font-heading text-4xl tracking-tight">Documents</h1>
      {problem && <p role="alert" className="mt-6 text-sm text-destructive">{problem}</p>}
      <DocumentList key={user?.id} name={user?.name} documents={documents} waiting={!problem} />
    </main>
  );
}

type Props = { name?: string; documents: ReturnType<typeof useSession>["documents"]; waiting: boolean };

function DocumentList({ name, documents, waiting }: Props) {
  const { pick, user } = useSession();
  const [search, setSearch] = useState("");
  if (!documents) return waiting ? <Skeleton className="mt-8 h-40 w-full" /> : null;
  const words = search.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = documents
    .map((doc) => ({ doc, title: niceTitle(doc.title), date: filed(doc.title) }))
    .filter(({ doc, title }) => words.every((w) => `${title} ${doc.title}`.toLowerCase().includes(w)))
    .sort((a, b) => a.title.localeCompare(b.title));
  return (
    <>
      <p className="mt-2 text-muted-foreground">
        {documents.length} open to {name}
      </p>
      {user?.admin && <UploadDocument user={user} />}
      <Input
        type="search"
        aria-label="Search documents by name"
        placeholder="Search by name"
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        className="mt-8 h-12 max-w-xl rounded-xl bg-card px-4 text-base md:text-base"
      />
      <ul aria-label="Documents" className="mt-8 border-t">
        {shown.map(({ doc, title, date }) => (
          <li key={doc.id} className="flex flex-wrap items-center gap-x-6 gap-y-2 border-b py-3.5">
            <span className="min-w-0 flex-1 basis-64">
              <span className="block [overflow-wrap:anywhere]">{title}</span>
              {date && <span className="block text-sm text-muted-foreground">Filed {date}</span>}
            </span>
            <span className="flex gap-2">
              <Link
                href="/"
                aria-label={`Ask about ${title}`}
                onClick={() => pick(doc)}
                className={buttonVariants({ variant: "ghost" })}
              >
                Ask
              </Link>
              <Link
                href="/review"
                aria-label={`Review ${title}`}
                onClick={() => pick(doc)}
                className={buttonVariants({ variant: "outline" })}
              >
                Review
              </Link>
            </span>
          </li>
        ))}
      </ul>
      {!shown.length && <p className="mt-8 text-muted-foreground">No document name matches that.</p>}
    </>
  );
}
