import type { Metadata } from "next";
import { Suspense } from "react";
import { AuthPage } from "@/components/auth-page";

export const metadata: Metadata = { title: "Sign up · Chunktra" };

export default function Page() {
  return (
    <Suspense>
      <AuthPage mode="signup" />
    </Suspense>
  );
}
