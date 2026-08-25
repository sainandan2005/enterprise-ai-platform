import type { HTMLAttributes, ReactNode } from "react";

/**
 * DESIGN.md badge-secondary + semantic status chips. Small rounded-full pills
 * set in caption typography; semantic variants reuse the error/warning/link
 * soft scales — no new accent colors.
 */

export type BadgeTone =
  | "default"
  | "info"
  | "success"
  | "warning"
  | "error"
  | "violet"
  | "cyan";

export interface BadgeProps extends HTMLAttributes<HTMLSpanElement> {
  tone?: BadgeTone;
  children: ReactNode;
}

const TONE_CLASSES: Record<BadgeTone, string> = {
  default: "bg-canvas-soft text-body",
  info: "bg-link-bg-soft text-link-deep",
  success: "bg-link-bg-soft text-link-deep",
  warning: "bg-warning-soft text-warning-deep",
  error: "bg-error-soft text-error-deep",
  violet: "bg-violet-soft text-violet-deep",
  cyan: "bg-cyan-soft text-cyan-deep",
};

export function Badge({ tone = "default", className = "", children, ...rest }: BadgeProps) {
  return (
    <span
      className={[
        "inline-flex items-center gap-1 rounded-full px-2 py-0.5",
        "text-xs leading-4",
        TONE_CLASSES[tone],
        className,
      ].join(" ")}
      {...rest}
    >
      {children}
    </span>
  );
}

/** Map loose backend status strings onto badge tones. */
export function statusTone(status?: string): BadgeTone {
  const value = (status ?? "").toLowerCase();
  if (["healthy", "indexed", "completed", "success", "ok", "active", "ready"].includes(value))
    return "success";
  if (["processing", "reindexing", "pending", "running", "degraded"].includes(value))
    return "warning";
  if (["failed", "unhealthy", "error", "inactive", "down"].includes(value))
    return "error";
  return "default";
}
