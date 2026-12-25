"use client";

import { ArrowUp } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";

type Props = { value: string; busy: boolean; onChange: (v: string) => void; onAsk: () => void };

export function QuestionBox({ value, busy, onChange, onAsk }: Props) {
  const ready = value.trim().length >= 3 && !busy;
  return (
    <form
      className="flex items-end gap-2 rounded-2xl border bg-card p-2 pl-5 shadow-[0_1px_2px_rgb(0_0_0/0.04),0_12px_32px_-16px_rgb(0_0_0/0.18)] transition-shadow focus-within:border-primary/50"
      onSubmit={(e) => {
        e.preventDefault();
        if (ready) onAsk();
      }}
    >
      <Textarea
        aria-label="Your question"
        placeholder="Ask about a contract or a policy"
        rows={1}
        maxLength={1000}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          // Enter asks, Shift+Enter adds a line. Not while choosing a character in an input method
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            if (ready) onAsk();
          }
        }}
        className="max-h-40 min-h-11 resize-none border-0 bg-transparent px-0 py-2.5 text-base shadow-none focus-visible:ring-0 md:text-base dark:bg-transparent"
      />
      <Button type="submit" size="icon" aria-label="Ask" disabled={!ready} className="size-11 rounded-xl">
        <ArrowUp className="size-5" />
      </Button>
    </form>
  );
}
