import {
  forwardRef,
  type InputHTMLAttributes,
  type TextareaHTMLAttributes,
  type SelectHTMLAttributes,
} from "react";

/**
 * DESIGN.md form-input primitives: hairline border, rounded-sm (6px), body-sm.
 */

interface BaseProps {
  label?: string;
  error?: string;
  hint?: string;
}

export interface InputProps
  extends InputHTMLAttributes<HTMLInputElement>,
    BaseProps {
  inputSize?: "sm" | "md" | "lg";
}

const SIZE_CLASSES = {
  sm: "h-8 text-sm",
  md: "h-10 text-sm",
  lg: "h-12 text-base",
};

export const Input = forwardRef<HTMLInputElement, InputProps>(
  function Input(
    { label, error, hint, inputSize = "md", className = "", id, ...rest },
    ref,
  ) {
    const inputId = id ?? rest.name;
    return (
      <div className="flex flex-col gap-1">
        {label && (
          <label
            htmlFor={inputId}
            className="text-sm leading-5 tracking-body-sm font-medium text-ink"
          >
            {label}
          </label>
        )}
        <input
          ref={ref}
          id={inputId}
          className={[
            "w-full rounded-sm border bg-canvas px-3 text-ink placeholder:text-mute",
            "focus:outline-none focus:ring-2 focus:ring-link/30",
            error ? "border-error" : "border-hairline",
            SIZE_CLASSES[inputSize],
            className,
          ].join(" ")}
          {...rest}
        />
        {error ? (
          <p className="text-xs leading-4 text-error">{error}</p>
        ) : hint ? (
          <p className="text-xs leading-4 text-mute">{hint}</p>
        ) : null}
      </div>
    );
  },
);

export interface TextareaProps
  extends TextareaHTMLAttributes<HTMLTextAreaElement>,
    BaseProps {}

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaProps>(
  function Textarea({ label, error, hint, className = "", id, ...rest }, ref) {
    const inputId = id ?? rest.name;
    return (
      <div className="flex flex-col gap-1">
        {label && (
          <label
            htmlFor={inputId}
            className="text-sm leading-5 tracking-body-sm font-medium text-ink"
          >
            {label}
          </label>
        )}
        <textarea
          ref={ref}
          id={inputId}
          className={[
            "w-full rounded-sm border bg-canvas px-3 py-2 text-sm leading-5 text-ink placeholder:text-mute",
            "focus:outline-none focus:ring-2 focus:ring-link/30",
            error ? "border-error" : "border-hairline",
            className,
          ].join(" ")}
          {...rest}
        />
        {error ? (
          <p className="text-xs leading-4 text-error">{error}</p>
        ) : hint ? (
          <p className="text-xs leading-4 text-mute">{hint}</p>
        ) : null}
      </div>
    );
  },
);

export interface SelectProps
  extends SelectHTMLAttributes<HTMLSelectElement>,
    BaseProps {}

export const Select = forwardRef<HTMLSelectElement, SelectProps>(
  function Select(
    { label, error, hint, className = "", id, children, ...rest },
    ref,
  ) {
    const inputId = id ?? rest.name;
    return (
      <div className="flex flex-col gap-1">
        {label && (
          <label
            htmlFor={inputId}
            className="text-sm leading-5 tracking-body-sm font-medium text-ink"
          >
            {label}
          </label>
        )}
        <select
          ref={ref}
          id={inputId}
          className={[
            "h-10 w-full rounded-sm border bg-canvas px-3 text-sm leading-5 text-ink",
            "focus:outline-none focus:ring-2 focus:ring-link/30",
            error ? "border-error" : "border-hairline",
            className,
          ].join(" ")}
          {...rest}
        >
          {children}
        </select>
        {error ? (
          <p className="text-xs leading-4 text-error">{error}</p>
        ) : hint ? (
          <p className="text-xs leading-4 text-mute">{hint}</p>
        ) : null}
      </div>
    );
  },
);
