'use client';

import * as React from 'react';
import { Sidebar } from './Sidebar';
import { TopNav } from './TopNav';

export function DashboardShell({ children }: { children: React.ReactNode }) {
  const [mobileOpen, setMobileOpen] = React.useState(false);

  return (
    <div className="min-h-screen bg-[#FAF9FF] text-[#17152C]">
      <Sidebar
        mobileOpen={mobileOpen}
        onCloseMobile={() => setMobileOpen(false)}
      />
      <div className="lg:pl-64 flex min-h-screen flex-col">
        <TopNav onOpenMobileMenu={() => setMobileOpen(true)} />
        <main className="flex-1 px-4 py-7 sm:px-6 lg:px-10 max-w-7xl w-full mx-auto">
          {children}
        </main>
      </div>
    </div>
  );
}
