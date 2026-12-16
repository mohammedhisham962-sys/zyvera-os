import * as React from 'react';
import { cn } from '@/lib/cn';

export interface EmptyStateProps {
  icon: React.ReactNode;
  title: string;
  description: string;
  action?: React.ReactNode;
  className?: string;
}

export function EmptyState({
  icon,
  title,
  description,
  action,
  className,
}: EmptyStateProps) {
  return (
    <div
      className={cn(
        'flex flex-col items-center justify-center rounded-2xl border border-dashed border-[#C7AEFF]/80 bg-white/90 px-6 py-14 text-center zyvera-card-shadow',
        className
      )}
    >
      <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-2xl bg-[#EDE6FF] text-[#9670E8] border border-[#C7AEFF]/50">
        {icon}
      </div>
      <h3 className="font-[family-name:var(--font-manrope)] text-base font-bold text-[#17152C]">
        {title}
      </h3>
      <p className="mt-1.5 max-w-md text-sm text-[#4C4866] leading-relaxed">
        {description}
      </p>
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}
