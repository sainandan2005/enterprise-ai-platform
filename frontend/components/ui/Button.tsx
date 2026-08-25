import { forwardRef, type ButtonHTMLAttributes } from "react";

/**
 * DESIGN.md button primitives.
 *
 * - `primary` / `secondary` map to button-primary / button-secondary
 *   (pill shape, button-lg typography, marketing scale).
 * - `primary-sm` / `secondary-sm` map to button-primary-sm /
 *   button-secondary-sm (pill shape, button-md typography, nav scale).
 * - `ghost` maps to tab-ghost; `danger` reuses the semantic error scale.
 */

export type ButtonVariant =
  | "primary"
  | "secondary"
  | "primary-sm"
  | "secondary-sm"
  | "ghost"
  | "danger";

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  loading?: boolean;
  fullWidth?: boolean;
}

const VARIANT_CLASSES: Record<ButtonVariant, string> = {
  primary:
    "bg-primary text-on-primary text-base leading-6 font-medium rounded-pill px-3 h-12 hover:bg-ink/90 disabled:bg-hairline-strong",
  secondary:
    "bg-canvas text-ink text-base leading-6 font-medium rounded-pill px-3 h-12 shadow-level-1 hover:bg-canvas-soft disabled:text-mute",
  "primary-sm":
    "bg-primary text-on-primary text-sm leading-5 font-medium rounded-pill px-2 h-8 hover:bg-ink/90 disabled:bg-hairline-strong",
  "secondary-sm":
    "bg-canvas text-ink text-sm leading-5 font-medium rounded-pill px-2 h-8 shadow-level-1 hover:bg-canvas-soft disabled:text-mute",
  ghost:
    "bg-canvas text-ink text-sm leading-5 rounded-pill-sm px-4 h-8 hover:bg-canvas-soft-2 disabled:text-mute",
  danger:
    "bg-error text-on-primary text-sm leading-5 font-medium rounded-pill px-2 h-8 hover:bg-error-deep disabled:bg-error-soft disabled:text-error-deep",
};

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(
  function Button(
    {
      variant = "primary-sm",
      loading = false,
      fullWidth = false,
      className = "",
      disabled,
      children,
      ...rest
    },
    ref,
  ) {
    return (
      <button
        ref={ref}
        disabled={disabled || loading}
        className={[
          "inline-flex items-center justify-center gap-2 transition-colors",
          "disabled:cursor-not-allowed tracking-body-sm",
          VARIANT_CLASSES[variant],
          fullWidth ? "w-full" : "",
          className,
        ].join(" ")}
        {...rest}
      >
        {loading && (
          <span
            aria-hidden
            className="h-3 w-3 animate-spin rounded-full border border-current border-t-transparent"
          />
        )}
        {children}
      </button>
    );
  },
);
