'use client';

import * as React from 'react';
import { X } from 'lucide-react';
import { cn } from '@/lib/cn';

export interface ModalProps {
  open: boolean;
  onClose: () => void;
  title: string;
  description?: string;
  children: React.ReactNode;
  footer?: React.ReactNode;
  className?: string;
}

export function Modal({
  open,
  onClose,
  title,
  description,
  children,
  footer,
  className,
}: ModalProps) {
  React.useEffect(() => {
    if (!open) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="zyvera-modal-title"
    >
      <div
        className="fixed inset-0 bg-[#17152C]/30 backdrop-blur-[2px]"
        onClick={onClose}
        aria-hidden="true"
      />
      <div
        className={cn(
          'relative z-10 flex max-h-[90vh] w-full max-w-lg flex-col rounded-2xl border border-[#C7AEFF]/60 bg-white shadow-[0_20px_50px_-12px_rgba(23,21,44,0.18)]',
          className
        )}
      >
        <div className="flex shrink-0 items-start justify-between gap-4 border-b border-[#E6DFFF] px-6 py-4">
          <div>
            <h2
              id="zyvera-modal-title"
              className="font-[family-name:var(--font-manrope)] text-base font-bold text-[#17152C]"
            >
              {title}
            </h2>
            {description && (
              <p className="mt-0.5 text-sm text-[#4C4866]">{description}</p>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close modal"
            className="rounded-lg p-1.5 text-[#787392] hover:bg-[#EDE6FF] hover:text-[#17152C] transition-colors cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto px-6 py-5">{children}</div>

        {footer && (
          <div className="flex shrink-0 items-center justify-end gap-2.5 border-t border-[#E6DFFF] bg-[#FAF9FF]/70 px-6 py-4 rounded-b-2xl">
            {footer}
          </div>
        )}
      </div>
    </div>
  );
}
