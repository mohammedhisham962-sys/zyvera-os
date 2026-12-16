'use client';

import * as React from 'react';
import { cn } from '@/lib/cn';

export interface InputProps extends React.InputHTMLAttributes<HTMLInputElement> {
  label?: string;
  helperText?: string;
  error?: string;
  leftIcon?: React.ReactNode;
}

export const Input = React.forwardRef<HTMLInputElement, InputProps>(
  ({ className, label, helperText, error, leftIcon, id, ...props }, ref) => {
    const generatedId = React.useId();
    const inputId = id ?? generatedId;

    return (
      <div className="w-full space-y-1.5">
        {label && (
          <label
            htmlFor={inputId}
            className="block text-xs font-semibold uppercase tracking-[0.06em] text-[#4C4866]"
          >
            {label}
          </label>
        )}
        <div className="relative flex items-center">
          {leftIcon && (
            <span className="pointer-events-none absolute left-3.5 text-[#787392]">
              {leftIcon}
            </span>
          )}
          <input
            ref={ref}
            id={inputId}
            aria-invalid={Boolean(error)}
            className={cn(
              'h-10 w-full rounded-xl border bg-white px-3.5 text-sm text-[#17152C] placeholder:text-[#787392]/75 transition-colors duration-150',
              'border-[#E6DFFF] hover:border-[#C7AEFF] focus:border-[#9670E8] focus:outline-none focus:ring-2 focus:ring-[#C7AEFF]/40',
              error && 'border-[#FCA5A5] focus:border-[#DC2626] focus:ring-[#FCA5A5]/40',
              leftIcon && 'pl-10',
              className
            )}
            {...props}
          />
        </div>
        {error ? (
          <p className="text-xs font-medium text-[#B91C1C]" role="alert">
            {error}
          </p>
        ) : helperText ? (
          <p className="text-xs text-[#787392]">{helperText}</p>
        ) : null}
      </div>
    );
  }
);

Input.displayName = 'Input';
