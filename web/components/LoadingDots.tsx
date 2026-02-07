export function LoadingDots() {
  return (
    <span className="inline-flex items-center gap-1 text-sm text-slate-600">
      <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-accent"></span>
      <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-accent [animation-delay:120ms]"></span>
      <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-accent [animation-delay:240ms]"></span>
    </span>
  );
}
