'use client';

import * as React from 'react';
import Link from 'next/link';
import {
  ArrowRight,
  Building2,
  FolderKanban,
  Plus,
  Search,
  ShieldAlert,
  Users,
} from 'lucide-react';
import { useAuth } from '@/components/auth/AuthContext';
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  EmptyState,
  Input,
  LoadingState,
  Modal,
  PageHeader,
} from '@/components/ui';
import type { OrganizationSummaryDto } from '@/lib/api';

type StatusFilter = 'all' | 'active' | 'suspended';

function statusBadgeVariant(status: string) {
  if (status === 'active') return 'success';
  if (status === 'suspended') return 'warning';
  return 'neutral';
}

export default function ClientsPage() {
  const { memberships, hasAnyRole } = useAuth();
  const isAgencyAdmin = hasAnyRole(['SUPER_ADMIN', 'ADMIN']);
  const clientAdminOrg = memberships.find((m) => m.role === 'CLIENT_ADMIN');

  const [orgs, setOrgs] = React.useState<OrganizationSummaryDto[]>([]);
  const [loading, setLoading] = React.useState(isAgencyAdmin);
  const [error, setError] = React.useState<string | null>(null);
  const [search, setSearch] = React.useState('');
  const [statusFilter, setStatusFilter] = React.useState<StatusFilter>('all');
  const [reloadTick, setReloadTick] = React.useState(0);

  const [createOpen, setCreateOpen] = React.useState(false);
  const [newName, setNewName] = React.useState('');
  const [newSlug, setNewSlug] = React.useState('');
  const [creating, setCreating] = React.useState(false);
  const [createError, setCreateError] = React.useState<string | null>(null);

  React.useEffect(() => {
    if (!isAgencyAdmin) return;
    let cancelled = false;

    async function fetchOrganizations() {
      try {
        const params = new URLSearchParams();
        if (search.trim()) params.set('search', search.trim());
        if (statusFilter !== 'all') params.set('status', statusFilter);
        const qs = params.toString();
        const res = await fetch(
          qs ? `/api/organizations?${qs}` : '/api/organizations',
          { cache: 'no-store' }
        );
        const body = (await res.json().catch(() => null)) as
          | OrganizationSummaryDto[]
          | { detail?: string }
          | null;

        if (cancelled) return;
        if (!res.ok) {
          const detail =
            body && !Array.isArray(body) ? body.detail : 'Unable to load organizations.';
          setError(detail ?? 'Unable to load organizations.');
          return;
        }

        setError(null);
        setOrgs(Array.isArray(body) ? body : []);
      } catch {
        if (!cancelled) {
          setError('Unable to reach the organization service.');
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }

    void fetchOrganizations();
    return () => {
      cancelled = true;
    };
  }, [isAgencyAdmin, search, statusFilter, reloadTick]);

  const handleCreateOrg = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setCreateError(null);
    if (newName.trim().length < 2) {
      setCreateError('Organization name must be at least 2 characters.');
      return;
    }

    setCreating(true);
    try {
      const payload: { name: string; slug?: string } = { name: newName.trim() };
      if (newSlug.trim()) payload.slug = newSlug.trim().toLowerCase();

      const res = await fetch('/api/organizations', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const body = (await res.json().catch(() => null)) as
        | OrganizationSummaryDto
        | { detail?: string }
        | null;

      if (!res.ok) {
        const detail =
          body && 'detail' in body ? body.detail : 'Failed to create organization.';
        setCreateError(detail ?? 'Failed to create organization.');
        return;
      }

      setCreateOpen(false);
      setNewName('');
      setNewSlug('');
      setReloadTick((n) => n + 1);
    } catch {
      setCreateError('Unable to reach the organization service.');
    } finally {
      setCreating(false);
    }
  };

  if (!isAgencyAdmin) {
    return (
      <div className="space-y-8">
        <PageHeader
          eyebrow="Client Directory"
          title="Client Organizations"
          description="Agency-wide client organization directory is restricted to Zyvera Digital administrators."
        />
        <EmptyState
          icon={<ShieldAlert className="h-5 w-5" />}
          title="Agency administrator access required"
          description="Client accounts are isolated to their own organization workspace."
          action={
            clientAdminOrg ? (
              <Link href={`/dashboard/clients/${clientAdminOrg.organization_id}`}>
                <Button
                  variant="primary"
                  rightIcon={<ArrowRight className="h-4 w-4" />}
                >
                  Open My Organization
                </Button>
              </Link>
            ) : (
              <Link href="/dashboard">
                <Button variant="outline">Return to Overview</Button>
              </Link>
            )
          }
        />
      </div>
    );
  }

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Agency Operations"
        title="Client Organizations"
        description="Onboard client organizations, monitor workspace status, and manage membership access."
        actions={
          <Button
            variant="primary"
            leftIcon={<Plus className="h-4 w-4" />}
            onClick={() => {
              setCreateError(null);
              setCreateOpen(true);
            }}
          >
            Create Organization
          </Button>
        }
      />

      {/* Search & Status Filters */}
      <Card className="p-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="w-full sm:max-w-sm">
            <Input
              placeholder="Search organizations by name or slug..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              leftIcon={<Search className="h-4 w-4" />}
              aria-label="Search organizations"
            />
          </div>

          <div className="flex items-center gap-2">
            {(['all', 'active', 'suspended'] as const).map((statusKey) => (
              <Button
                key={statusKey}
                size="sm"
                variant={statusFilter === statusKey ? 'secondary' : 'ghost'}
                onClick={() => setStatusFilter(statusKey)}
              >
                {statusKey.charAt(0).toUpperCase() + statusKey.slice(1)}
              </Button>
            ))}
          </div>
        </div>
      </Card>

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-sm font-medium text-[#B91C1C]"
        >
          {error}
        </div>
      )}

      {loading ? (
        <LoadingState label="Loading client organizations..." />
      ) : orgs.length === 0 ? (
        <EmptyState
          icon={<Building2 className="h-5 w-5" />}
          title="No matching organizations"
          description="Create a new client organization or adjust your search and status filters."
          action={
            <Button
              variant="primary"
              leftIcon={<Plus className="h-4 w-4" />}
              onClick={() => setCreateOpen(true)}
            >
              Create Organization
            </Button>
          }
        />
      ) : (
        <div className="grid grid-cols-1 gap-5 md:grid-cols-2 xl:grid-cols-3">
          {orgs.map((org) => (
            <Card key={org.id} className="flex flex-col justify-between">
              <CardHeader>
                <div className="flex items-start justify-between gap-3">
                  <div className="flex items-center gap-3 min-w-0">
                    <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#EDE6FF] text-[#9670E8]">
                      <Building2 className="h-4 w-4" />
                    </div>
                    <div className="min-w-0">
                      <CardTitle className="truncate">{org.name}</CardTitle>
                      <p className="text-xs text-[#787392] truncate">/{org.slug}</p>
                    </div>
                  </div>
                  <Badge variant={statusBadgeVariant(org.status)} dot>
                    {org.status}
                  </Badge>
                </div>
              </CardHeader>

              <CardContent className="space-y-4">
                <div className="grid grid-cols-2 gap-3 rounded-xl border border-[#E6DFFF] bg-[#FAF9FF] p-3">
                  <div className="flex items-center gap-2">
                    <Users className="h-4 w-4 text-[#9670E8]" />
                    <div>
                      <p className="text-[11px] text-[#787392]">Members</p>
                      <p className="text-sm font-bold text-[#17152C]">
                        {org.member_count}
                      </p>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <FolderKanban className="h-4 w-4 text-[#9670E8]" />
                    <div>
                      <p className="text-[11px] text-[#787392]">Projects</p>
                      <p className="text-sm font-bold text-[#17152C]">
                        {org.project_count}
                      </p>
                    </div>
                  </div>
                </div>

                <Link href={`/dashboard/clients/${org.id}`} className="block">
                  <Button
                    variant="outline"
                    className="w-full"
                    rightIcon={<ArrowRight className="h-4 w-4" />}
                  >
                    Manage Organization
                  </Button>
                </Link>
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="Create Client Organization"
        description="Provision a dedicated tenant workspace before inviting its initial Client Admin."
        footer={
          <>
            <Button variant="ghost" onClick={() => setCreateOpen(false)}>
              Cancel
            </Button>
            <Button
              type="submit"
              form="create-org-form"
              variant="primary"
              loading={creating}
            >
              Create Organization
            </Button>
          </>
        }
      >
        <form id="create-org-form" onSubmit={handleCreateOrg} className="space-y-4">
          <Input
            label="Organization Name"
            placeholder="e.g., Horizon FinTech"
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            required
          />
          <Input
            label="Slug (Optional)"
            placeholder="e.g., horizon-fintech"
            helperText="Lowercase letters, digits, and hyphens. Derived automatically if omitted."
            value={newSlug}
            onChange={(e) => setNewSlug(e.target.value)}
          />
          {createError && (
            <p className="text-xs font-medium text-[#B91C1C]" role="alert">
              {createError}
            </p>
          )}
        </form>
      </Modal>
    </div>
  );
}
