"use client";

import { useSession } from "@/components/session";

/** People should know where their words go before they type them. */
export function OnlineAiNote() {
  const { onlineAi } = useSession();
  if (!onlineAi) return null;
  return (
    <p className="mt-5 text-center text-sm text-balance text-muted-foreground">
      Your questions, and the passages found for them, are sent to an online AI service that writes the answers. Please do not
      type anything private.
    </p>
  );
}
