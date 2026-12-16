'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import {
  Bot,
  Building2,
  FolderKanban,
  LayoutDashboard,
  Settings,
  ShieldCheck,
  SquareKanban,
  Ticket,
  Workflow,
  X,
} from 'lucide-react';
import { useAuth } from '@/components/auth/AuthContext';
import { BrandLogo } from '@/components/ui/BrandLogo';
import { cn } from '@/lib/cn';

export interface SidebarNavItem {
  label: string;
  href: string;
  icon: React.ComponentType<{ className?: string }>;
  roles?: string[];
}

const AGENCY_STAFF_ROLES = [
  'SUPER_ADMIN',
  'ADMIN',
  'PROJECT_MANAGER',
  'DEVELOPER',
  'QA_ENGINEER',
  'SECURITY_ENGINEER',
];

export const SIDEBAR_NAV_ITEMS: SidebarNavItem[] = [
  { label: 'Overview', href: '/dashboard', icon: LayoutDashboard },
  {
    label: 'Clients',
    href: '/dashboard/clients',
    icon: Building2,
    roles: ['SUPER_ADMIN', 'ADMIN', 'CLIENT_ADMIN'],
  },
  { label: 'Projects', href: '/dashboard/projects', icon: FolderKanban },
  { label: 'Tickets', href: '/dashboard/tickets', icon: Ticket },
  { label: 'Ticket Board', href: '/dashboard/tickets/board', icon: SquareKanban },
  {
    label: 'AI Pipeline',
    href: '/dashboard/orchestration',
    icon: Workflow,
  },
  {
    label: 'AI Workforce',
    href: '/dashboard/agents',
    icon: Bot,
    roles: AGENCY_STAFF_ROLES,
  },
  { label: 'Approvals', href: '/dashboard/approvals', icon: ShieldCheck },
  { label: 'Settings', href: '/dashboard/settings', icon: Settings },
];

interface SidebarProps {
  mobileOpen: boolean;
  onCloseMobile: () => void;
}

export function Sidebar({ mobileOpen, onCloseMobile }: SidebarProps) {
  const pathname = usePathname();
  const { hasAnyRole } = useAuth();

  const visibleItems = SIDEBAR_NAV_ITEMS.filter(
    (item) => !item.roles || hasAnyRole(item.roles)
  );

  const renderLinks = () => (
    <nav className="flex-1 space-y-1 px-3 py-4 overflow-y-auto" aria-label="Zyvera OS Navigation">
      <p className="px-3 pb-2 text-[10px] font-semibold uppercase tracking-[0.18em] text-[#787392]">
        Engineering Workspace
      </p>
      {visibleItems.map((item) => {
        const Icon = item.icon;
        const isBoardRoute = pathname.startsWith('/dashboard/tickets/board');
        const isActive =
          item.href === '/dashboard'
            ? pathname === '/dashboard'
            : item.href === '/dashboard/tickets'
              ? !isBoardRoute &&
                (pathname === item.href || pathname.startsWith(`${item.href}/`))
              : pathname === item.href || pathname.startsWith(`${item.href}/`);

        return (
          <Link
            key={item.href}
            href={item.href}
            onClick={onCloseMobile}
            className={cn(
              'flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition-all duration-150',
              isActive
                ? 'bg-[#EDE6FF] text-[#17152C] border border-[#C7AEFF]/70 shadow-[0_1px_3px_rgba(150,112,232,0.12)]'
                : 'text-[#4C4866] border border-transparent hover:bg-[#FAF9FF] hover:text-[#17152C]'
            )}
          >
            <Icon
              className={cn(
                'h-4 w-4 shrink-0',
                isActive ? 'text-[#9670E8]' : 'text-[#787392]'
              )}
            />
            <span>{item.label}</span>
          </Link>
        );
      })}
    </nav>
  );

  return (
    <>
      <aside className="hidden lg:flex lg:w-64 lg:flex-col lg:fixed lg:inset-y-0 border-r border-[#E6DFFF] bg-white">
        <div className="flex h-16 items-center border-b border-[#E6DFFF] px-5">
          <BrandLogo href="/" productLabel="ZYVERA OS" />
        </div>
        {renderLinks()}
        <div className="border-t border-[#E6DFFF] p-4">
          <div className="rounded-xl border border-[#E6DFFF] bg-[#FAF9FF] p-3">
            <p className="text-xs font-semibold text-[#17152C]">Zyvera OS Runtime</p>
            <p className="mt-0.5 text-[11px] text-[#787392]">
              RLS-isolated multi-tenant engineering control plane.
            </p>
          </div>
        </div>
      </aside>

      {mobileOpen && (
        <div className="fixed inset-0 z-50 lg:hidden">
          <div
            className="fixed inset-0 bg-[#17152C]/30 backdrop-blur-[2px]"
            onClick={onCloseMobile}
            aria-hidden="true"
          />
          <aside className="relative z-10 flex h-full w-72 flex-col border-r border-[#C7AEFF]/60 bg-white shadow-xl">
            <div className="flex h-16 items-center justify-between border-b border-[#E6DFFF] px-5">
              <BrandLogo href="/" productLabel="ZYVERA OS" />
              <button
                type="button"
                onClick={onCloseMobile}
                aria-label="Close navigation menu"
                className="rounded-lg p-1.5 text-[#787392] hover:bg-[#EDE6FF] hover:text-[#17152C] cursor-pointer"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            {renderLinks()}
          </aside>
        </div>
      )}
    </>
  );
}
