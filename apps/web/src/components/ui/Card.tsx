import * as React from 'react';
import { cn } from '@/lib/cn';

interface CardProps extends React.HTMLAttributes<HTMLDivElement> {
  tone?: 'default' | 'aurora' | 'subtle';
}

export function Card({ className, tone = 'default', ...props }: CardProps) {
  return (
    <div
      className={cn(
        'rounded-2xl border transition-colors duration-150 zyvera-card-shadow',
        tone === 'default' && 'bg-white border-[#E6DFFF]',
        tone === 'subtle' && 'bg-[#FAF9FF] border-[#E6DFFF]',
        tone === 'aurora' &&
          'bg-gradient-to-br from-white via-[#FAF9FF] to-[#EDE6FF]/75 border-[#C7AEFF]/60',
        className
      )}
      {...props}
    />
  );
}

export function CardHeader({
  className,
  ...props
}: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn('px-6 pt-6 pb-3', className)} {...props} />;
}

export function CardTitle({
  className,
  ...props
}: React.HTMLAttributes<HTMLHeadingElement>) {
  return (
    <h3
      className={cn(
        'font-[family-name:var(--font-manrope)] text-base font-bold tracking-tight text-[#17152C]',
        className
      )}
      {...props}
    />
  );
}

export function CardDescription({
  className,
  ...props
}: React.HTMLAttributes<HTMLParagraphElement>) {
  return (
    <p
      className={cn('mt-1 text-sm text-[#4C4866] leading-relaxed', className)}
      {...props}
    />
  );
}

export function CardContent({
  className,
  ...props
}: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn('px-6 pb-6', className)} {...props} />;
}

export function CardFooter({
  className,
  ...props
}: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn(
        'px-6 py-4 border-t border-[#E6DFFF] bg-[#FAF9FF]/60 rounded-b-2xl flex items-center justify-between gap-3',
        className
      )}
      {...props}
    />
  );
}
