import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import "./globals.css";
import { Nav } from "@/components/Nav";
import { BackToTop } from "@/components/BackToTop";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin", "cyrillic"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: { default: "SourceCraft Repo Health", template: "%s — Repo Health" },
  description:
    "Repo Health помогает оценить состояние репозиториев SourceCraft: Score, подтверждающие факты и рекомендации.",
  icons: { icon: [{ url: "/icon.svg", type: "image/svg+xml" }, { url: "/icon.png", type: "image/png" }] },
};

const API = process.env.NEXT_PUBLIC_API_BASE ?? "";

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ru" className={`${geistSans.variable} ${geistMono.variable} h-full`}>
      <body className="min-h-full flex flex-col text-[14px] leading-[1.55]">
        <Nav />
        <main className="flex-1 mx-auto max-w-[1240px] w-full px-7 py-8">{children}</main>
        <footer className="border-t border-line bg-surface mt-4">
          <div className="mx-auto max-w-[1240px] px-7 py-5 text-muted text-[12.5px] flex gap-5 flex-wrap items-center">
            <span>Repo Health · Оценка репозиториев SourceCraft</span>
            <a className="link" href={`${API}/api/docs`}>
              API
            </a>
            <a className="link" href={`${API}/api/v1/methodology.md`}>
              Описание методики
            </a>
          </div>
        </footer>
        <BackToTop />
      </body>
    </html>
  );
}
