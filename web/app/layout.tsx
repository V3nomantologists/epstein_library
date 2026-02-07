import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Epstein Library",
  description: "Interactive research UI for the Epstein document corpus",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="bg-haze text-ink antialiased">{children}</body>
    </html>
  );
}
