import type { Metadata } from "next";
import { DocumentsPage } from "@/components/documents-page";

export const metadata: Metadata = { title: "Documents · Chunktra" };

export default function Page() {
  return <DocumentsPage />;
}
