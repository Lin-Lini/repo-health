import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import "./globals.css";
import { Nav } from "@/components/Nav";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin", "cyrillic"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: { default: "SourceCraft Repo Health", template: "%s — Repo Health" },
  description:
    "Оценка здоровья открытых репозиториев SourceCraft: Repo Health Score 0–100, объяснение оценки и приоритизированные рекомендации.",
  icons: { icon: [{ url: "/icon.svg", type: "image/svg+xml" }, { url: "/icon.png", type: "image/png" }] },
};

const API = process.env.NEXT_PUBLIC_API_BASE ?? "http://localhost:8000";

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ru" className={`${geistSans.variable} ${geistMono.variable} h-full`}>
      <body className="min-h-full flex flex-col text-[14px] leading-[1.55]">
        <Nav />
        <main className="flex-1 mx-auto max-w-[1240px] w-full px-7 py-8">{children}</main>
        <footer className="border-t border-line bg-surface mt-4">
          <div className="mx-auto max-w-[1240px] px-7 py-5 text-muted text-[12.5px] flex gap-5 flex-wrap items-center">
            <span>Сервис оценки здоровья открытых репозиториев SourceCraft</span>
            <a className="link" href={`${API}/api/docs`}>
              Публичный API
            </a>
            <a className="link" href={`${API}/api/v1/methodology.md`}>
              Методика в Markdown
            </a>
          </div>
        </footer>
      </body>
    </html>
  );
}
