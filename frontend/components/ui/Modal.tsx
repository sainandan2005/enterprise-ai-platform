"use client";

import { useEffect, type ReactNode } from "react";

/**
 * DESIGN.md ex-modal-card: canvas surface, rounded-lg, Level 5 modal shadow.
 * Renders nothing when closed; traps nothing fancy — the dashboard dialogs are
 * simple confirmation + metadata surfaces.
 */

export interface ModalProps {
  open: boolean;
  onClose: () => void;
  title?: string;
  children: ReactNode;
  footer?: ReactNode;
  wide?: boolean;
}

export function Modal({ open, onClose, title, children, footer, wide = false }: ModalProps) {
  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-ink/40 p-4"
      role="dialog"
      aria-modal="true"
      onClick={onClose}
    >
      <div
        className={[
          "card-modal max-h-[85vh] w-full overflow-y-auto p-8",
          wide ? "max-w-3xl" : "max-w-lg",
        ].join(" ")}
        onClick={(event) => event.stopPropagation()}
      >
        {title && <h2 className="display-md mb-4">{title}</h2>}
        <div className="flex flex-col gap-3">{children}</div>
        {footer && (
          <div className="mt-6 flex justify-end gap-3 border-t border-hairline pt-4">
            {footer}
          </div>
        )}
      </div>
    </div>
  );
}
