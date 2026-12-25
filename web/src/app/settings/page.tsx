import type { Metadata } from "next";
import { Suspense } from "react";
import { SettingsPage } from "@/components/settings-page";

export const metadata: Metadata = { title: "Settings · Chunktra" };

export default function Page() {
  return (
    <Suspense>
      <SettingsPage />
    </Suspense>
  );
}
