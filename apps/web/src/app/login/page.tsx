'use client';

import * as React from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { ArrowRight, Lock, Mail } from 'lucide-react';
import {
  Badge,
  BrandLogo,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
  LoadingState,
} from '@/components/ui';

const REASON_MESSAGES: Record<string, string> = {
  session_expired: 'Your session has expired or is no longer valid. Please sign in again.',
  api_unavailable: 'Unable to verify your session because the backend API service is unavailable.',
};

function LoginFormContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const reasonKey = searchParams.get('reason') ?? '';
  const bannerError = REASON_MESSAGES[reasonKey] ?? null;

  const [email, setEmail] = React.useState('');
  const [password, setPassword] = React.useState('');
  const [error, setError] = React.useState<string | null>(null);
  const [loading, setLoading] = React.useState(false);

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);

    const normalizedEmail = email.trim().toLowerCase();
    if (!normalizedEmail || !normalizedEmail.includes('@')) {
      setError('Please enter a valid work email address.');
      return;
    }
    if (!password) {
      setError('Please enter your password.');
      return;
    }

    setLoading(true);
    try {
      const response = await fetch('/api/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: normalizedEmail, password }),
      });

      const body = (await response.json().catch(() => null)) as { detail?: string } | null;
      if (!response.ok) {
        setError(body?.detail ?? 'Authentication failed. Please check your credentials.');
        return;
      }

      router.push('/dashboard');
      router.refresh();
    } catch {
      setError('Unable to reach the authentication endpoint. Please try again.');
    } finally {
      setLoading(false);
    }
  };

  const displayError = error ?? bannerError;

  return (
    <Card className="p-2">
      <CardHeader className="space-y-2">
        <Badge variant="lavender" className="w-fit">
          Client &amp; Agency Portal
        </Badge>
        <CardTitle className="text-2xl">Sign in to Zyvera OS</CardTitle>
        <CardDescription>
          Access your organization&apos;s projects, engineering tickets, and approval gates.
        </CardDescription>
      </CardHeader>

      <CardContent>
        <form onSubmit={handleSubmit} className="space-y-4" noValidate>
          <Input
            label="Work Email"
            type="email"
            autoComplete="email"
            placeholder="name@company.com"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            leftIcon={<Mail className="h-4 w-4" />}
            required
          />

          <Input
            label="Password"
            type="password"
            autoComplete="current-password"
            placeholder="Enter your password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            leftIcon={<Lock className="h-4 w-4" />}
            required
          />

          {displayError && (
            <div
              role="alert"
              className="rounded-xl border border-[#FECACA] bg-[#FEF2F2] px-3.5 py-2.5 text-xs font-medium text-[#B91C1C]"
            >
              {displayError}
            </div>
          )}

          <Button
            type="submit"
            variant="primary"
            size="lg"
            loading={loading}
            className="w-full"
            rightIcon={<ArrowRight className="h-4 w-4" />}
          >
            Sign In
          </Button>
        </form>

        <div className="mt-6 border-t border-[#E6DFFF] pt-4 text-center text-xs text-[#4C4866]">
          New client organization?{' '}
          <Link
            href="/register"
            className="font-semibold text-[#9670E8] hover:text-[#8158DC]"
          >
            Create a workspace
          </Link>
        </div>
      </CardContent>
    </Card>
  );
}

export default function LoginPage() {
  return (
    <div className="min-h-screen bg-soft-aurora bg-architectural-grid flex flex-col justify-between px-4 py-8 sm:px-6">
      <div className="mx-auto flex w-full max-w-md items-center justify-between">
        <BrandLogo href="/" productLabel="ZYVERA OS" />
        <Link href="/" className="text-xs font-medium text-[#4C4866] hover:text-[#17152C]">
          Back to home
        </Link>
      </div>

      <main className="mx-auto my-10 w-full max-w-md">
        <React.Suspense fallback={<LoadingState label="Preparing sign-in..." />}>
          <LoginFormContent />
        </React.Suspense>
      </main>

      <footer className="text-center text-xs text-[#787392]">
        Protected by HttpOnly cookie sessions, RBAC &amp; audit logging
      </footer>
    </div>
  );
}
