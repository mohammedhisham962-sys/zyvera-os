import { Loader2 } from 'lucide-react';
import { cn } from '@/lib/cn';

export interface LoadingStateProps {
  label?: string;
  variant?: 'panel' | 'inline' | 'skeleton';
  className?: string;
}

export function LoadingState({
  label = 'Loading workspace...',
  variant = 'panel',
  className,
}: LoadingStateProps) {
  if (variant === 'inline') {
    return (
      <div
        className={cn(
          'inline-flex items-center gap-2 text-sm text-[#4C4866]',
          className
        )}
        role="status"
        aria-live="polite"
      >
        <Loader2 className="h-4 w-4 animate-spin text-[#9670E8]" aria-hidden="true" />
        <span>{label}</span>
      </div>
    );
  }

  if (variant === 'skeleton') {
    return (
      <div
        className={cn('space-y-3', className)}
        role="status"
        aria-label={label}
      >
        <div className="h-5 w-48 rounded-lg bg-[#EDE6FF] animate-pulse" />
        <div className="h-24 w-full rounded-2xl border border-[#E6DFFF] bg-white p-5">
          <div className="h-4 w-1/3 rounded bg-[#EDE6FF]/80 animate-pulse" />
          <div className="mt-3 h-3 w-2/3 rounded bg-[#F4F1FF] animate-pulse" />
        </div>
      </div>
    );
  }

  return (
    <div
      className={cn(
        'flex flex-col items-center justify-center rounded-2xl border border-[#E6DFFF] bg-white px-6 py-14 text-center zyvera-card-shadow',
        className
      )}
      role="status"
      aria-live="polite"
    >
      <div className="mb-3 flex h-11 w-11 items-center justify-center rounded-xl bg-[#EDE6FF] text-[#9670E8]">
        <Loader2 className="h-5 w-5 animate-spin" aria-hidden="true" />
      </div>
      <p className="text-sm font-medium text-[#17152C]">{label}</p>
      <p className="mt-1 text-xs text-[#787392]">Preparing Zyvera OS workspace view</p>
    </div>
  );
}
