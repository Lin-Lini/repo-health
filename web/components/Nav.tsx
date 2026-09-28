"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const NAV = [
  { href: "/", label: "Рейтинг" },
  { href: "/compare", label: "Сравнение" },
  { href: "/methodology", label: "Методика" },
  { href: "/cabinet", label: "Мои репозитории" },
];

export function Nav() {
  const pathname = usePathname();
  const isActive = (href: string) => (href === "/" ? pathname === "/" || pathname.startsWith("/repo") : pathname.startsWith(href));
  return (
    <header className="bg-surface/85 backdrop-blur-md border-b border-line sticky top-0 z-30">
      <div className="mx-auto max-w-[1240px] px-4 md:px-7 h-[54px] flex items-center gap-3 md:gap-7 min-w-0">
        <Link href="/" className="font-semibold text-[15px] tracking-tight flex items-center gap-2 shrink-0">
          <span className="inline-flex items-center justify-center size-[24px] rounded-[7px] bg-ink text-white text-[12px] font-bold">
            RH
          </span>
          <span className="hidden sm:inline">Repo</span>
          <span className="text-accent">Health</span>
        </Link>
        <nav className="flex items-center gap-1 min-w-0 overflow-x-auto">
          {NAV.map((n) => (
            <Link
              key={n.href}
              href={n.href}
              className={`px-2.5 py-1.5 rounded-lg text-[13.5px] transition-colors ${
                isActive(n.href) ? "bg-accent-soft text-accent font-medium" : "text-muted hover:text-ink hover:bg-surface-2"
              }`}
            >
              {n.label}
            </Link>
          ))}
        </nav>
        <div className="ml-auto hidden md:flex items-center gap-2 shrink-0">
          <a
            href="https://sourcecraft.dev/find/repositories"
            className="text-[13px] text-muted hover:text-ink transition-colors"
            target="_blank"
            rel="noreferrer"
          >
            Каталог SourceCraft ↗
          </a>
          <Link href="/cabinet" className="btn btn-primary !py-1.5">
            Проверить свой репозиторий
          </Link>
        </div>
      </div>
    </header>
  );
}
