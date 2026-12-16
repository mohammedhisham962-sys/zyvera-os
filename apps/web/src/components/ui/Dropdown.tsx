'use client';

import * as React from 'react';
import { ChevronDown } from 'lucide-react';
import { cn } from '@/lib/cn';

export interface DropdownItem {
  id: string;
  label: string;
  icon?: React.ReactNode;
  onSelect?: () => void;
  danger?: boolean;
  disabled?: boolean;
}

export interface DropdownProps {
  triggerLabel: string;
  items: DropdownItem[];
  align?: 'left' | 'right';
  triggerIcon?: React.ReactNode;
  className?: string;
}

export function Dropdown({
  triggerLabel,
  items,
  align = 'right',
  triggerIcon,
  className,
}: DropdownProps) {
  const [open, setOpen] = React.useState(false);
  const containerRef = React.useRef<HTMLDivElement>(null);

  React.useEffect(() => {
    const handleOutside = (event: MouseEvent) => {
      if (
        containerRef.current &&
        !containerRef.current.contains(event.target as Node)
      ) {
        setOpen(false);
      }
    };
    const handleEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', handleOutside);
    window.addEventListener('keydown', handleEscape);
    return () => {
      document.removeEventListener('mousedown', handleOutside);
      window.removeEventListener('keydown', handleEscape);
    };
  }, []);

  return (
    <div ref={containerRef} className={cn('relative inline-block', className)}>
      <button
        type="button"
        aria-expanded={open}
        aria-haspopup="menu"
        onClick={() => setOpen((prev) => !prev)}
        className="inline-flex h-9 items-center gap-2 rounded-xl border border-[#E6DFFF] bg-white px-3 text-sm font-medium text-[#17152C] hover:border-[#C7AEFF] hover:bg-[#FAF9FF] transition-colors cursor-pointer"
      >
        {triggerIcon}
        <span>{triggerLabel}</span>
        <ChevronDown
          className={cn(
            'h-3.5 w-3.5 text-[#787392] transition-transform duration-150',
            open && 'rotate-180'
          )}
        />
      </button>

      {open && (
        <div
          role="menu"
          className={cn(
            'absolute z-40 mt-2 w-52 rounded-xl border border-[#C7AEFF]/60 bg-white p-1.5 shadow-[0_12px_32px_-8px_rgba(23,21,44,0.14)]',
            align === 'right' ? 'right-0' : 'left-0'
          )}
        >
          {items.map((item) => (
            <button
              key={item.id}
              type="button"
              role="menuitem"
              disabled={item.disabled}
              onClick={() => {
                setOpen(false);
                item.onSelect?.();
              }}
              className={cn(
                'flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-sm transition-colors cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed',
                item.danger
                  ? 'text-[#B91C1C] hover:bg-[#FEF2F2]'
                  : 'text-[#17152C] hover:bg-[#EDE6FF]/70'
              )}
            >
              {item.icon && (
                <span className="text-[#787392] shrink-0">{item.icon}</span>
              )}
              <span>{item.label}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
