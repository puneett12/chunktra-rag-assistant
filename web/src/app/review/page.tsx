import type { Metadata } from "next";
import { ReviewPage } from "@/components/review-page";

export const metadata: Metadata = { title: "Renewal review · Chunktra" };

export default function Page() {
  return <ReviewPage />;
}
