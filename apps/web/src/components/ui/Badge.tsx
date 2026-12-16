import * as React from 'react';
import { cn } from '@/lib/cn';

export type BadgeVariant =
  | 'default'
  | 'lavender'
  | 'violet'
  | 'neutral'
  | 'success'
  | 'warning'
  | 'danger';

export interface BadgeProps extends React.HTMLAttributes<HTMLSpanElement> {
  variant?: BadgeVariant;
  dot?: boolean;
}

const BADGE_CLASSES: Record<BadgeVariant, string> = {
  default: 'bg-[#EDE6FF] text-[#17152C] border-[#C7AEFF]/70',
  lavender: 'bg-[#FAF9FF] text-[#5B41A8] border-[#C7AEFF]',
  violet: 'bg-[#9670E8]/12 text-[#6B44C9] border-[#9670E8]/35',
  neutral: 'bg-[#F4F3F8] text-[#4C4866] border-[#E2DFEE]',
  success: 'bg-[#ECFDF5] text-[#047857] border-[#A7F3D0]',
  warning: 'bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]',
  danger: 'bg-[#FEF2F2] text-[#B91C1C] border-[#FECACA]',
};

const DOT_CLASSES: Record<BadgeVariant, string> = {
  default: 'bg-[#9670E8]',
  lavender: 'bg-[#9670E8]',
  violet: 'bg-[#9670E8]',
  neutral: 'bg-[#787392]',
  success: 'bg-[#10B981]',
  warning: 'bg-[#F59E0B]',
  danger: 'bg-[#EF4444]',
};

export function Badge({
  className,
  variant = 'default',
  dot = false,
  children,
  ...props
}: BadgeProps) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium tracking-tight',
        BADGE_CLASSES[variant],
        className
      )}
      {...props}
    >
      {dot && (
        <span
          className={cn('h-1.5 w-1.5 rounded-full', DOT_CLASSES[variant])}
          aria-hidden="true"
        />
      )}
      {children}
    </span>
  );
}
