export default function Loading() {
  return (
    <div className="space-y-5">
      <div className="space-y-2">
        <div className="skeleton h-7 w-[460px]" />
        <div className="skeleton h-4 w-[680px]" />
      </div>
      <div className="skeleton h-[104px] w-full rounded-xl" />
      <div className="card overflow-hidden">
        {Array.from({ length: 8 }).map((_, i) => (
          <div key={i} className="flex items-center gap-4 px-4 py-3.5 border-b border-line last:border-b-0">
            <div className="skeleton h-4 w-8" />
            <div className="skeleton h-4 flex-1 max-w-[280px]" />
            <div className="skeleton h-5 w-12" />
            <div className="skeleton h-5 w-[280px]" />
            <div className="skeleton h-4 w-16" />
          </div>
        ))}
      </div>
    </div>
  );
}
