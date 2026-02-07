import clsx from "clsx";

type Tone = "neutral" | "accent" | "muted" | "warning";

type Props = {
  label: string;
  tone?: Tone;
};

export function Badge({ label, tone = "neutral" }: Props) {
  const base = "inline-flex items-center gap-1 rounded-full px-3 py-1 text-xs font-semibold";
  const toneClass = {
    neutral: "bg-haze text-ink border border-fog",
    accent: "bg-accent text-white border border-accent",
    muted: "bg-accentMuted text-accent border border-transparent",
    warning: "bg-amber-100 text-amber-800 border border-amber-200",
  }[tone];

  return <span className={clsx(base, toneClass)}>{label}</span>;
}
