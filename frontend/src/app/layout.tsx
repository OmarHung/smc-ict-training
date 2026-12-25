import type { Metadata, Viewport } from "next";
import { JetBrains_Mono, Public_Sans } from "next/font/google";

import { AppShell } from "@/components/AppShell";

import { Providers } from "./providers";

import "./globals.css";

// 介面文字用 Public Sans；所有數字與識別碼用 JetBrains Mono（見 globals.css 的 figure）。
const publicSans = Public_Sans({
  variable: "--font-public-sans",
  subsets: ["latin"],
  display: "swap",
});

const jetbrainsMono = JetBrains_Mono({
  variable: "--font-jetbrains-mono",
  subsets: ["latin"],
  display: "swap",
});

export const metadata: Metadata = {
  title: {
    default: "SMC / ICT AI Trading Research Platform",
    template: "%s · SMC / ICT Research",
  },
  description: "SMC / ICT 量化交易研究平台：資料、訓練、回測與 Paper Trading。不包含實盤下單。",
  robots: { index: false, follow: false },
};

export const viewport: Viewport = {
  colorScheme: "dark",
  themeColor: "#171719",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html className={`${publicSans.variable} ${jetbrainsMono.variable} antialiased`} lang="zh-Hant-TW">
      <body>
        <Providers>
          <AppShell>{children}</AppShell>
        </Providers>
      </body>
    </html>
  );
}
