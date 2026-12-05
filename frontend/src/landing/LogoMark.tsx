import type { CSSProperties } from "react";
import { LABEL_RATIO, logoUrl, type Label } from "./labels";

/** One FLO label logo, recoloured by theme: the transparent artwork is a mask filled with currentColor. */
export function LogoMark({ label, className = "", style, decorative = false }: { label: Label; className?: string; style?: CSSProperties; decorative?: boolean }) {
  const url = `url(${logoUrl(label.slug)})`;
  return (
    <span
      role={decorative ? undefined : "img"}
      aria-label={decorative ? undefined : `FLO ${label.name}`}
      aria-hidden={decorative || undefined}
      className={`logo-mark ${className}`}
      style={{ aspectRatio: String(LABEL_RATIO), WebkitMaskImage: url, maskImage: url, ...style }}
    />
  );
}
