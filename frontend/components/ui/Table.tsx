import type { ReactNode, TableHTMLAttributes } from "react";

/**
 * DESIGN.md ex-data-table-cell chrome: caption-mono uppercase header on
 * canvas-soft, body-sm rows separated by hairlines.
 */

export function Table({
  children,
  className = "",
  ...rest
}: TableHTMLAttributes<HTMLTableElement>) {
  return (
    <div className="w-full overflow-x-auto">
      <table
        className={`data-table w-full border-collapse ${className}`}
        {...rest}
      >
        {children}
      </table>
    </div>
  );
}

export function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description?: string;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 rounded-lg bg-canvas-soft px-6 py-12 text-center shadow-level-1">
      <p className="text-base leading-6 text-ink">{title}</p>
      {description && (
        <p className="max-w-md text-sm leading-5 tracking-body-sm text-mute">
          {description}
        </p>
      )}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}

export function ErrorBanner({
  message,
  onRetry,
}: {
  message: string;
  onRetry?: () => void;
}) {
  return (
    <div className="flex items-center justify-between gap-4 rounded-md bg-error-soft px-4 py-3 shadow-level-1">
      <p className="text-sm leading-5 tracking-body-sm text-error-deep">
        {message}
      </p>
      {onRetry && (
        <button
          onClick={onRetry}
          className="text-sm leading-5 font-medium tracking-body-sm text-error-deep underline"
        >
          Retry
        </button>
      )}
    </div>
  );
}

export function Spinner({ label }: { label?: string }) {
  return (
    <div className="flex items-center justify-center gap-3 py-12">
      <span
        aria-hidden
        className="h-4 w-4 animate-spin rounded-full border-2 border-hairline-strong border-t-transparent"
      />
      {label && (
        <span className="text-sm leading-5 tracking-body-sm text-mute">
          {label}
        </span>
      )}
    </div>
  );
}
