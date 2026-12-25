import type { Metadata } from "next";
import "@fontsource-variable/instrument-sans";
import "@fontsource-variable/newsreader/opsz.css";
import "./globals.css";
import { Gate } from "@/components/gate";
import { Providers } from "@/components/providers";
import { SessionProvider } from "@/components/session";
import { SiteHeader } from "@/components/site-header";

export const metadata: Metadata = {
  title: "Chunktra",
  description: "Ask your contracts. Every answer shows the clause it came from.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    // the theme is set before the first paint, so the server's markup differs on purpose
    <html lang="en" suppressHydrationWarning>
      <body className="min-h-dvh antialiased">
        <Providers>
          <SessionProvider>
            <div className="flex min-h-dvh flex-col">
              <SiteHeader />
              <Gate>{children}</Gate>
            </div>
          </SessionProvider>
        </Providers>
      </body>
    </html>
  );
}
