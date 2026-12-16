import * as React from 'react';
import { cn } from '@/lib/cn';

export interface PageHeaderProps {
  eyebrow?: string;
  title: string;
  description?: string;
  actions?: React.ReactNode;
  className?: string;
}

export function PageHeader({
  eyebrow,
  title,
  description,
  actions,
  className,
}: PageHeaderProps) {
  return (
    <div
      className={cn(
        'flex flex-col gap-4 pb-6 border-b border-[#E6DFFF] sm:flex-row sm:items-end sm:justify-between',
        className
      )}
    >
      <div className="space-y-1.5">
        {eyebrow && (
          <p className="text-xs font-semibold uppercase tracking-[0.16em] text-[#9670E8]">
            {eyebrow}
          </p>
        )}
        <h1 className="font-[family-name:var(--font-manrope)] text-2xl sm:text-3xl font-bold tracking-tight text-[#17152C]">
          {title}
        </h1>
        {description && (
          <p className="max-w-2xl text-sm text-[#4C4866] leading-relaxed">
            {description}
          </p>
        )}
      </div>

      {actions && (
        <div className="flex flex-wrap items-center gap-2.5 shrink-0">
          {actions}
        </div>
      )}
    </div>
  );
}
