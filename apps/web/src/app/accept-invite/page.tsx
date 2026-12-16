'use client';

import * as React from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { ArrowRight, Lock, User } from 'lucide-react';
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

function AcceptInviteContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const token = searchParams.get('token') ?? '';

  const [fullName, setFullName] = React.useState('');
  const [password, setPassword] = React.useState('');
  const [error, setError] = React.useState<string | null>(null);
  const [loading, setLoading] = React.useState(false);

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);

    if (!token.trim()) {
      setError('Invitation token is missing from the link.');
      return;
    }
    if (fullName.trim().length < 2) {
      setError('Please enter your full name.');
      return;
    }
    if (password.length < 10) {
      setError('Password must be at least 10 characters.');
      return;
    }

    setLoading(true);
    try {
      const res = await fetch('/api/auth/accept-invite', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          token: token.trim(),
          full_name: fullName.trim(),
          password,
        }),
      });
      const body = (await res.json().catch(() => null)) as { detail?: string } | null;
      if (!res.ok) {
        setError(body?.detail ?? 'Unable to complete invitation setup.');
        return;
      }
      router.push('/dashboard');
      router.refresh();
    } catch {
      setError('Unable to reach the onboarding endpoint.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <Card className="p-2">
      <CardHeader className="space-y-2">
        <Badge variant="lavender" className="w-fit">
          Organization Onboarding
        </Badge>
        <CardTitle className="text-2xl">Complete your account setup</CardTitle>
        <CardDescription>
          Set your name and password to join your assigned organization in Zyvera OS.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={handleSubmit} className="space-y-4" noValidate>
          <Input
            label="Full Name"
            placeholder="Jordan Patel"
            value={fullName}
            onChange={(e) => setFullName(e.target.value)}
            leftIcon={<User className="h-4 w-4" />}
            required
          />
          <Input
            label="Password"
            type="password"
            placeholder="Minimum 10 characters"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            leftIcon={<Lock className="h-4 w-4" />}
            required
          />
          {error && (
            <div
              role="alert"
              className="rounded-xl border border-[#FECACA] bg-[#FEF2F2] px-3.5 py-2.5 text-xs font-medium text-[#B91C1C]"
            >
              {error}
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
            Activate Account
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}

export default function AcceptInvitePage() {
  return (
    <div className="min-h-screen bg-soft-aurora bg-architectural-grid flex flex-col justify-between px-4 py-8 sm:px-6">
      <div className="mx-auto flex w-full max-w-md items-center justify-between">
        <BrandLogo href="/" productLabel="ZYVERA OS" />
        <Link href="/login" className="text-xs font-medium text-[#4C4866] hover:text-[#17152C]">
          Sign in instead
        </Link>
      </div>

      <main className="mx-auto my-8 w-full max-w-md">
        <React.Suspense fallback={<LoadingState label="Preparing invitation..." />}>
          <AcceptInviteContent />
        </React.Suspense>
      </main>

      <footer className="text-center text-xs text-[#787392]">
        Single-use hashed invitation verification
      </footer>
    </div>
  );
}
