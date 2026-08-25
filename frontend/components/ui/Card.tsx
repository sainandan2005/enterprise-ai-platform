import type { HTMLAttributes, ReactNode } from "react";

/**
 * DESIGN.md card chrome: stacked shadow + inset hairline.
 * `level` maps onto the elevation ladder (2 = default card, 4 = float stack,
 * 5 = modal). `soft` renders the canvas-soft tinted variant.
 */

export interface CardProps extends HTMLAttributes<HTMLDivElement> {
  level?: 0 | 1 | 2 | 3 | 4 | 5;
  soft?: boolean;
  padded?: boolean;
  children: ReactNode;
}

const LEVEL_CLASSES = {
  0: "shadow-none",
  1: "shadow-level-1",
  2: "shadow-level-2",
  3: "shadow-level-3",
  4: "shadow-level-4",
  5: "shadow-level-5",
} as const;

export function Card({
  level = 2,
  soft = false,
  padded = true,
  className = "",
  children,
  ...rest
}: CardProps) {
  return (
    <div
      className={[
        "rounded-md",
        soft ? "bg-canvas-soft" : "bg-canvas",
        LEVEL_CLASSES[level],
        padded ? "p-6" : "",
        className,
      ].join(" ")}
      {...rest}
    >
      {children}
    </div>
  );
}

export function CardHeader({
  title,
  description,
  action,
}: {
  title: string;
  description?: string;
  action?: ReactNode;
}) {
  return (
    <div className="mb-4 flex items-start justify-between gap-4">
      <div className="flex flex-col gap-1">
        <h2 className="display-sm">{title}</h2>
        {description && (
          <p className="text-sm leading-5 tracking-body-sm text-body">
            {description}
          </p>
        )}
      </div>
      {action}
    </div>
  );
}
