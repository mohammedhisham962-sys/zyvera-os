'use client';

import * as React from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { ArrowRight, Building2, Lock, Mail, User } from 'lucide-react';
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
} from '@/components/ui';

export default function RegisterPage() {
  const router = useRouter();
  const [organizationName, setOrganizationName] = React.useState('');
  const [fullName, setFullName] = React.useState('');
  const [email, setEmail] = React.useState('');
  const [password, setPassword] = React.useState('');
  const [error, setError] = React.useState<string | null>(null);
  const [loading, setLoading] = React.useState(false);

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);

    const trimmedOrg = organizationName.trim();
    const trimmedName = fullName.trim();
    const normalizedEmail = email.trim().toLowerCase();

    if (trimmedOrg.length < 2) {
      setError('Organization name must be at least 2 characters.');
      return;
    }
    if (trimmedName.length < 2) {
      setError('Full name must be at least 2 characters.');
      return;
    }
    if (!normalizedEmail || !normalizedEmail.includes('@')) {
      setError('Please enter a valid work email address.');
      return;
    }
    if (password.length < 10 || new TextEncoder().encode(password).length > 72) {
      setError('Password must be between 10 and 72 bytes.');
      return;
    }

    setLoading(true);
    try {
      const response = await fetch('/api/auth/register', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          organization_name: trimmedOrg,
          full_name: trimmedName,
          email: normalizedEmail,
          password,
        }),
      });

      const body = (await response.json().catch(() => null)) as { detail?: string } | null;
      if (!response.ok) {
        setError(body?.detail ?? 'Registration failed. Please verify your details.');
        return;
      }

      router.push('/dashboard');
      router.refresh();
    } catch {
      setError('Unable to reach the registration endpoint. Please try again.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-soft-aurora bg-architectural-grid flex flex-col justify-between px-4 py-8 sm:px-6">
      <div className="mx-auto flex w-full max-w-md items-center justify-between">
        <BrandLogo href="/" productLabel="ZYVERA OS" />
        <Link href="/" className="text-xs font-medium text-[#4C4866] hover:text-[#17152C]">
          Back to home
        </Link>
      </div>

      <main className="mx-auto my-8 w-full max-w-md">
        <Card className="p-2">
          <CardHeader className="space-y-2">
            <Badge variant="lavender" className="w-fit">
              Client Onboarding
            </Badge>
            <CardTitle className="text-2xl">Create your organization</CardTitle>
            <CardDescription>
              Provision an isolated client workspace in Zyvera OS for your software projects.
            </CardDescription>
          </CardHeader>

          <CardContent>
            <form onSubmit={handleSubmit} className="space-y-4" noValidate>
              <Input
                label="Organization Name"
                type="text"
                placeholder="Acme Systems Ltd."
                value={organizationName}
                onChange={(e) => setOrganizationName(e.target.value)}
                leftIcon={<Building2 className="h-4 w-4" />}
                required
              />

              <Input
                label="Full Name"
                type="text"
                autoComplete="name"
                placeholder="Jordan Patel"
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                leftIcon={<User className="h-4 w-4" />}
                required
              />

              <Input
                label="Work Email"
                type="email"
                autoComplete="email"
                placeholder="jordan@company.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                leftIcon={<Mail className="h-4 w-4" />}
                required
              />

              <Input
                label="Password"
                type="password"
                autoComplete="new-password"
                placeholder="Minimum 10 characters"
                helperText="Hashed securely with bcrypt; never stored in plaintext."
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
                Create Workspace
              </Button>
            </form>

            <div className="mt-6 border-t border-[#E6DFFF] pt-4 text-center text-xs text-[#4C4866]">
              Already registered?{' '}
              <Link
                href="/login"
                className="font-semibold text-[#9670E8] hover:text-[#8158DC]"
              >
                Sign in
              </Link>
            </div>
          </CardContent>
        </Card>
      </main>

      <footer className="text-center text-xs text-[#787392]">
        Multi-tenant organization isolation enforced by PostgreSQL &amp; FastAPI
      </footer>
    </div>
  );
}
