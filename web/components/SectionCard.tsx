import { ReactNode } from "react";
import clsx from "clsx";

type Props = {
  title?: string;
  kicker?: string;
  actions?: ReactNode;
  children: ReactNode;
  padded?: boolean;
  variant?: "panel" | "paper";
};

export function SectionCard({ title, kicker, actions, children, padded = true, variant = "panel" }: Props) {
  const base = variant === "paper" ? "dossier-card" : "bg-white shadow-card";
  return (
    <div className={clsx("rounded-2xl border border-fog", base)}>
      {(title || actions || kicker) && (
        <div className={clsx("flex items-start justify-between gap-3", padded ? "px-5 pt-4" : "px-4 pt-3") }>
          <div>
            {kicker && <div className="text-xs uppercase tracking-[0.2em] text-slate-500">{kicker}</div>}
            {title && <h3 className="text-lg font-semibold text-ink">{title}</h3>}
          </div>
          {actions && <div className="text-sm text-slate-500">{actions}</div>}
        </div>
      )}
      <div className={padded ? "px-5 pb-5" : "px-4 pb-4"}>{children}</div>
    </div>
  );
}
