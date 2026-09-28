import Link from "next/link";

export default function NotFound() {
  return (
    <div className="card p-10 text-center space-y-3">
      <h1 className="text-[19px] font-semibold">Репозиторий не найден в индексе</h1>
      <p className="text-muted max-w-[520px] mx-auto">
        Сервис анализирует открытые репозитории SourceCraft. Если проект появился недавно, он попадёт в индекс после
        ближайшего обхода каталога.
      </p>
      <Link href="/" className="link inline-block">
        ← К рейтингу
      </Link>
    </div>
  );
}
