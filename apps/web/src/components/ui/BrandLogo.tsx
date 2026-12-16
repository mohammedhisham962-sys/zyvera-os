import Link from 'next/link';
import Image from 'next/image';
import { cn } from '@/lib/cn';

interface BrandLogoProps {
  href?: string;
  productLabel?: string;
  compact?: boolean;
  className?: string;
}

export function BrandLogo({
  href = '/',
  productLabel = 'ZYVERA OS',
  compact = false,
  className,
}: BrandLogoProps) {
  return (
    <Link
      href={href}
      className={cn(
        'inline-flex items-center gap-3 group focus:outline-none',
        className
      )}
      aria-label="Zyvera Digital — Zyvera OS"
    >
      <div className="relative h-9 w-9 shrink-0 rounded-xl bg-[#EDE6FF]/80 border border-[#C7AEFF]/60 p-1.5 flex items-center justify-center transition-transform duration-200 group-hover:scale-[1.03]">
        <Image
          src="/brand/zyvera-icon-tight.png"
          alt="Zyvera Digital Emblem"
          width={28}
          height={28}
          className="h-full w-full object-contain"
          priority
        />
      </div>

      {!compact && (
        <div className="flex flex-col leading-none">
          <div className="flex items-center gap-1.5">
            <span className="font-[family-name:var(--font-manrope)] text-base font-extrabold tracking-tight text-[#17152C]">
              ZYVERA
            </span>
            <span className="font-[family-name:var(--font-manrope)] text-base font-semibold tracking-[0.1em] text-[#9670E8]">
              DIGITAL
            </span>
          </div>
          <span className="mt-0.5 text-[10px] font-semibold uppercase tracking-[0.18em] text-[#787392]">
            {productLabel}
          </span>
        </div>
      )}
    </Link>
  );
}
