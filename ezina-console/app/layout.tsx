import type { Metadata } from "next";
import { Inter, Libre_Franklin } from "next/font/google";
import "./globals.css";

// Self-hosted at build time by next/font: no runtime request to Google.
const inter = Inter({ subsets: ["latin"], variable: "--font-inter", display: "swap" });
const franklin = Libre_Franklin({ subsets: ["latin"], weight: ["600", "700"], variable: "--font-franklin", display: "swap" });

export const metadata: Metadata = {
  title: { default: "Ezina Console", template: "%s · Ezina" },
  description: "Ezina buyer onboarding, administration and operations.",
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${inter.variable} ${franklin.variable}`}>
      <body className="min-h-dvh antialiased">{children}</body>
    </html>
  );
}
