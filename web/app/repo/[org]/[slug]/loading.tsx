export default function Loading() {
  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <div className="skeleton h-4 w-40" />
        <div className="skeleton h-7 w-[380px]" />
      </div>
      <div className="card p-6 flex gap-8 items-center">
        <div className="skeleton rounded-full size-[132px]" />
        <div className="flex-1 space-y-3">
          <div className="skeleton h-5 w-[280px]" />
          <div className="skeleton h-4 w-[460px]" />
          <div className="skeleton h-4 w-[380px]" />
        </div>
      </div>
      <div className="grid grid-cols-3 gap-3.5">
        {Array.from({ length: 6 }).map((_, i) => (
          <div key={i} className="skeleton h-[124px] rounded-xl" />
        ))}
      </div>
      <div className="space-y-3">
        {Array.from({ length: 3 }).map((_, i) => (
          <div key={i} className="skeleton h-[128px] rounded-xl" />
        ))}
      </div>
    </div>
  );
}
