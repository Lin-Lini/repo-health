"use client";

import Link from "next/link";
import Image from "next/image";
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
    <header className="bg-surface/95 backdrop-blur-md border-b border-line sticky top-0 z-30">
      <div className="mx-auto max-w-[1240px] px-4 md:px-7 min-h-[62px] py-2 sm:py-0 flex flex-wrap sm:flex-nowrap items-center gap-x-3 gap-y-2 md:gap-x-7 min-w-0">
        <Link href="/" className="font-semibold text-[16px] tracking-tight flex items-center gap-2.5 shrink-0 focus-ring rounded-md" aria-label="Repo Health — на главную">
          <Image src="/icon.svg" alt="" width={30} height={30} className="rounded-[8px]" />
          <span className="whitespace-nowrap">Repo <span className="text-accent">Health</span></span>
        </Link>
        <nav aria-label="Главное меню" className="order-last sm:order-none grid grid-cols-4 sm:flex items-stretch sm:items-center gap-1 min-w-0 w-full sm:w-auto sm:overflow-x-auto">
          {NAV.map((n) => (
            <Link
              key={n.href}
              href={n.href}
              aria-current={isActive(n.href) ? "page" : undefined}
              className={`px-1 sm:px-2.5 py-1.5 rounded-lg text-[11.5px] sm:text-[13.5px] leading-tight text-center sm:text-left min-h-[38px] flex items-center justify-center sm:justify-start transition-colors focus-ring ${
                isActive(n.href) ? "bg-accent-soft text-accent font-medium" : "text-muted hover:text-ink hover:bg-surface-2"
              }`}
            >
              {n.label}
            </Link>
          ))}
        </nav>
        <div className="ml-auto hidden lg:flex items-center gap-2 shrink-0">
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
