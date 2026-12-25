import type { Metadata } from "next";
import "@fontsource-variable/instrument-sans";
import "@fontsource-variable/newsreader/opsz.css";
import "./globals.css";
import { Providers } from "@/components/providers";

export const metadata: Metadata = {
  title: "Chunktra",
  description: "Ask your contracts. Every answer shows the clause it came from.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    // the theme is set before the first paint, so the server's markup differs on purpose
    <html lang="en" suppressHydrationWarning>
      <body className="min-h-dvh antialiased">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
