'use client';

import * as React from 'react';
import type { MembershipDto, UserDto } from '@/lib/api';

export interface AuthContextValue {
  user: UserDto;
  memberships: MembershipDto[];
  primaryRole: string | null;
  effectiveRoles: string[];
  hasAnyRole: (roles: string[]) => boolean;
}

const AuthContext = React.createContext<AuthContextValue | null>(null);

export function AuthProvider({
  user,
  memberships,
  children,
}: {
  user: UserDto;
  memberships: MembershipDto[];
  children: React.ReactNode;
}) {
  const value = React.useMemo<AuthContextValue>(() => {
    const roleSet = new Set<string>(memberships.map((m) => String(m.role)));
    if (user.platform_role) {
      roleSet.add(String(user.platform_role));
    }
    const effectiveRoles = Array.from(roleSet);
    return {
      user,
      memberships,
      primaryRole: (user.platform_role ?? memberships[0]?.role ?? null) as string | null,
      effectiveRoles,
      hasAnyRole: (roles: string[]) => roles.some((r) => roleSet.has(r)),
    };
  }, [user, memberships]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = React.useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth must be used inside an authenticated AuthProvider.');
  }
  return ctx;
}
