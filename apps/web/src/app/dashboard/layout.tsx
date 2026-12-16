import { redirect } from 'next/navigation';
import { AuthProvider } from '@/components/auth/AuthContext';
import { DashboardShell } from '@/components/layout/DashboardShell';
import { validateServerSession } from '@/lib/auth/session';

export const dynamic = 'force-dynamic';

export default async function DashboardLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  const session = await validateServerSession();

  if (session.status === 'unauthenticated') {
    redirect('/login');
  }
  if (session.status === 'invalid') {
    redirect('/login?reason=session_expired');
  }
  if (session.status === 'unavailable') {
    redirect('/login?reason=api_unavailable');
  }

  return (
    <AuthProvider
      user={session.data.user}
      memberships={session.data.memberships}
    >
      <DashboardShell>{children}</DashboardShell>
    </AuthProvider>
  );
}
