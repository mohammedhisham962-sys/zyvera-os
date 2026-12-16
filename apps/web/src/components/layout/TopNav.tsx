'use client';

import * as React from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { Bell, Building2, Check, LogOut, Menu, Shield, UserCircle2 } from 'lucide-react';
import { useAuth } from '@/components/auth/AuthContext';
import { Badge } from '@/components/ui/Badge';
import { Dropdown } from '@/components/ui/Dropdown';
import type { NotificationDto } from '@/lib/api';

interface TopNavProps {
  onOpenMobileMenu: () => void;
}

export function TopNav({ onOpenMobileMenu }: TopNavProps) {
  const router = useRouter();
  const { user, primaryRole } = useAuth();
  const [signingOut, setSigningOut] = React.useState(false);
  const [notifOpen, setNotifOpen] = React.useState(false);
  const [notifications, setNotifications] = React.useState<NotificationDto[]>([]);
  const [notifReloadTick, setNotifReloadTick] = React.useState(0);
  const popoverRef = React.useRef<HTMLDivElement>(null);

  React.useEffect(() => {
    let cancelled = false;
    async function fetchNotifications() {
      try {
        const res = await fetch('/api/notifications?limit=15', { cache: 'no-store' });
        if (!res.ok || cancelled) return;
        const body = (await res.json().catch(() => null)) as NotificationDto[] | null;
        if (!cancelled && Array.isArray(body)) {
          setNotifications(body);
        }
      } catch {
        // ignore transient poll failures
      }
    }
    void fetchNotifications();
    return () => {
      cancelled = true;
    };
  }, [notifReloadTick]);

  React.useEffect(() => {
    const onOutside = (ev: MouseEvent) => {
      if (popoverRef.current && !popoverRef.current.contains(ev.target as Node)) {
        setNotifOpen(false);
      }
    };
    document.addEventListener('mousedown', onOutside);
    return () => document.removeEventListener('mousedown', onOutside);
  }, []);

  const unreadCount = notifications.filter((n) => !n.is_read).length;

  const markRead = async (id: string) => {
    await fetch(`/api/notifications/${encodeURIComponent(id)}/read`, { method: 'POST' });
    setNotifications((prev) => prev.map((n) => (n.id === id ? { ...n, is_read: true } : n)));
  };

  const markAllRead = async () => {
    await fetch('/api/notifications/read-all', { method: 'POST' });
    setNotifications((prev) => prev.map((n) => ({ ...n, is_read: true })));
  };

  const handleLogout = async () => {
    if (signingOut) return;
    setSigningOut(true);
    try {
      await fetch('/api/auth/logout', { method: 'POST' });
    } finally {
      setSigningOut(false);
      router.push('/login');
      router.refresh();
    }
  };

  return (
    <header className="sticky top-0 z-30 flex h-16 items-center justify-between border-b border-[#E6DFFF] bg-white/90 px-4 sm:px-6 lg:px-8 backdrop-blur-md">
      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={onOpenMobileMenu}
          aria-label="Open navigation menu"
          className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-[#E6DFFF] bg-white text-[#17152C] hover:bg-[#EDE6FF]/60 lg:hidden cursor-pointer"
        >
          <Menu className="h-4 w-4" />
        </button>

        <div className="flex items-center gap-2.5">
          <div className="hidden sm:flex h-8 w-8 items-center justify-center rounded-lg bg-[#EDE6FF] text-[#9670E8]">
            <Building2 className="h-4 w-4" />
          </div>
          <div className="flex items-center gap-2">
            <span className="text-sm font-semibold text-[#17152C]">
              Organization Workspace
            </span>
            {primaryRole && (
              <Badge variant="lavender" dot>
                {primaryRole}
              </Badge>
            )}
          </div>
        </div>
      </div>

      <div className="flex items-center gap-3">
        <div className="relative" ref={popoverRef}>
          <button
            type="button"
            onClick={() => {
              setNotifOpen((prev) => !prev);
              setNotifReloadTick((n) => n + 1);
            }}
            aria-label="Notifications"
            className="relative inline-flex h-9 w-9 items-center justify-center rounded-xl border border-[#E6DFFF] bg-white text-[#4C4866] hover:bg-[#FAF9FF] hover:text-[#17152C] cursor-pointer"
          >
            <Bell className="h-4 w-4" />
            {unreadCount > 0 && (
              <span className="absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-[#9670E8] px-1 text-[10px] font-bold text-white">
                {unreadCount}
              </span>
            )}
          </button>

          {notifOpen && (
            <div className="absolute right-0 mt-2 w-80 rounded-2xl border border-[#C7AEFF]/70 bg-white shadow-xl z-40">
              <div className="flex items-center justify-between border-b border-[#E6DFFF] px-4 py-3">
                <span className="text-xs font-semibold text-[#17152C]">
                  Notifications ({unreadCount} unread)
                </span>
                {unreadCount > 0 && (
                  <button
                    type="button"
                    onClick={() => void markAllRead()}
                    className="inline-flex items-center gap-1 text-[11px] font-medium text-[#9670E8] hover:underline cursor-pointer"
                  >
                    <Check className="h-3 w-3" />
                    Mark all read
                  </button>
                )}
              </div>
              <div className="max-h-80 overflow-y-auto divide-y divide-[#F1ECFF]">
                {notifications.length === 0 ? (
                  <p className="px-4 py-6 text-center text-xs text-[#787392]">
                    No notifications recorded yet.
                  </p>
                ) : (
                  notifications.map((item) => (
                    <div
                      key={item.id}
                      className={`px-4 py-3 text-xs ${item.is_read ? 'bg-white' : 'bg-[#FAF9FF]'}`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <p className="font-semibold text-[#17152C]">{item.title}</p>
                        {!item.is_read && (
                          <button
                            type="button"
                            onClick={() => void markRead(item.id)}
                            className="text-[10px] text-[#9670E8] hover:underline shrink-0 cursor-pointer"
                          >
                            Mark read
                          </button>
                        )}
                      </div>
                      <p className="mt-1 text-[#4C4866] leading-relaxed">{item.message}</p>
                      {item.ticket_id && (
                        <Link
                          href={`/dashboard/tickets/${item.ticket_id}`}
                          onClick={() => setNotifOpen(false)}
                          className="mt-1.5 inline-block text-[11px] font-medium text-[#9670E8] hover:underline"
                        >
                          View ticket →
                        </Link>
                      )}
                    </div>
                  ))
                )}
              </div>
            </div>
          )}
        </div>

        <Dropdown
          triggerLabel={user.full_name}
          triggerIcon={<UserCircle2 className="h-4 w-4 text-[#9670E8]" />}
          items={[
            {
              id: 'settings',
              label: 'Workspace Settings',
              icon: <Shield className="h-4 w-4" />,
              onSelect: () => router.push('/dashboard/settings'),
            },
            {
              id: 'site',
              label: 'Zyvera Digital Home',
              icon: <Building2 className="h-4 w-4" />,
              onSelect: () => router.push('/'),
            },
            {
              id: 'logout',
              label: signingOut ? 'Signing Out...' : 'Sign Out',
              icon: <LogOut className="h-4 w-4" />,
              danger: true,
              disabled: signingOut,
              onSelect: handleLogout,
            },
          ]}
        />
      </div>
    </header>
  );
}
