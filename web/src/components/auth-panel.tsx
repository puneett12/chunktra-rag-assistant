"use client";

import { motion } from "motion/react";
import { cn } from "@/lib/utils";

/** Questions on sheets behind the answer. All of it is from the synthetic sample documents. */
const SHEETS = [
  { text: "How much can Halcyon fees rise?", look: "left-0 top-6 w-[58%] pr-[17%] bg-[#a7c7ab]", tilt: -7 },
  { text: "Can we assign the ABC agreement?", look: "right-0 top-0 w-[56%] bg-[#ece4cd]", tilt: 5 },
];

/** The green half of the login and sign up pages. */
export function AuthPanel() {
  return (
    <aside className="hidden flex-col items-center justify-center overflow-hidden bg-[#1d4738] px-8 py-16 text-[#faf9f6] md:flex dark:bg-[#18392d]">
      <p className="max-w-md text-center font-heading text-4xl leading-tight tracking-tight text-balance">
        Every answer, with the clause behind it
      </p>
      <p className="mt-4 max-w-sm text-center text-[#d3dfd6] text-balance">
        Ask your contracts in plain words, and check the exact sentence for yourself.
      </p>
      <div aria-hidden className="relative mt-14 w-full max-w-md text-[#1b1a17]">
        {SHEETS.map(({ text, look, tilt }, i) => (
          <motion.p
            key={text}
            initial={{ opacity: 0, y: 48, rotate: 0 }}
            animate={{ opacity: 1, y: 0, rotate: tilt }}
            transition={{ duration: 0.7, delay: 0.1 + i * 0.1 }}
            className={cn("absolute h-44 rounded-2xl px-5 py-4 text-sm lg:text-[0.95rem] leading-snug", look)}
          >
            {text}
          </motion.p>
        ))}
        <motion.div
          initial={{ opacity: 0, y: 32 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.7, delay: 0.3 }}
          className="relative mx-4 mt-32 lg:mt-24 rounded-2xl bg-[#faf9f6] p-6"
        >
          <p className="text-sm text-[#69655b]">How much notice stops the ABC Company agreement from renewing?</p>
          <p className="mt-2 font-heading text-2xl leading-snug">
            Ninety days, in writing, before the term ends{" "}
            <span className="inline-flex size-6 -translate-y-0.5 items-center justify-center rounded-full bg-[#1d4738] font-sans text-xs font-medium text-[#faf9f6]">
              1
            </span>
          </p>
          <div className="mt-5 border-t border-[#e3e0d8] pt-4 text-sm leading-relaxed">
            <p className="text-[#69655b]">12.3 Renewal and Notice</p>
            <p className="mt-1">
              This Agreement shall automatically renew for successive one-year terms{" "}
              <mark className="rounded-sm bg-[#cfe3d5] box-decoration-clone px-0.5 text-inherit">
                unless either party gives ninety (90) days written notice
              </mark>{" "}
              prior to the end of the then-current term.
            </p>
          </div>
        </motion.div>
      </div>
    </aside>
  );
}
