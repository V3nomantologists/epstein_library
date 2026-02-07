import { ReactNode } from "react";
import clsx from "clsx";

type Props = {
  title?: string;
  open: boolean;
  onClose: () => void;
  children: ReactNode;
};

export function Modal({ title, open, onClose, children }: Props) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-40 flex items-start justify-center bg-black/40 px-4 py-10 backdrop-blur-sm">
      <div className="relative w-full max-w-5xl overflow-hidden rounded-2xl border border-slate-200 bg-paper shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-200 bg-ink/5 px-5 py-4">
          <div className={clsx("text-lg font-semibold text-ink", title ? "" : "sr-only")}>{title}</div>
          <button
            onClick={onClose}
            className="rounded-full border border-slate-300 bg-white px-3 py-1 text-xs font-semibold uppercase tracking-[0.2em] text-slate-600 hover:border-ink"
          >
            Close
          </button>
        </div>
        <div className="max-h-[75vh] overflow-y-auto px-5 py-4 scroll-light">{children}</div>
      </div>
    </div>
  );
}
