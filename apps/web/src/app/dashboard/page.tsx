'use client';

import * as React from 'react';
import Link from 'next/link';
import {
  Activity,
  ArrowRight,
  Bot,
  Building2,
  FolderKanban,
  ShieldCheck,
  Ticket,
} from 'lucide-react';
import { useAuth } from '@/components/auth/AuthContext';
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  EmptyState,
  LoadingState,
  PageHeader,
} from '@/components/ui';
import type { OverviewMetricsDto, TicketDto } from '@/lib/api';

export default function DashboardOverviewPage() {
  const { user, memberships, primaryRole } = useAuth();
  const [metrics, setMetrics] = React.useState<OverviewMetricsDto | null>(null);
  const [recentTickets, setRecentTickets] = React.useState<TicketDto[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const [mRes, tRes] = await Promise.all([
          fetch('/api/monitoring/overview', { cache: 'no-store' }),
          fetch('/api/tickets', { cache: 'no-store' }),
        ]);
        const mBody = (await mRes.json().catch(() => null)) as OverviewMetricsDto | { detail?: string } | null;
        const tBody = (await tRes.json().catch(() => null)) as TicketDto[] | null;
        if (cancelled) return;
        if (!mRes.ok || !mBody || 'detail' in mBody) {
          setError((mBody && 'detail' in mBody && mBody.detail) || 'Unable to load workspace metrics.');
          return;
        }
        setMetrics(mBody as OverviewMetricsDto);
        setRecentTickets(Array.isArray(tBody) ? tBody.slice(0, 5) : []);
      } catch {
        if (!cancelled) setError('Unable to reach backend monitoring service.');
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, []);

  const statCards = metrics
    ? [
        {
          label: 'Organizations',
          value: metrics.organizations_count,
          href: '/dashboard/clients',
          icon: Building2,
          hint: 'Tenant-isolated workspaces',
        },
        {
          label: 'Projects',
          value: metrics.projects_count,
          href: '/dashboard/projects',
          icon: FolderKanban,
          hint: 'Connected repositories & stacks',
        },
        {
          label: 'Active Tickets',
          value: metrics.tickets_active,
          href: '/dashboard/tickets',
          icon: Ticket,
          hint: `${metrics.tickets_total} total submitted`,
        },
        {
          label: 'Pending Approvals',
          value: metrics.pending_approvals,
          href: '/dashboard/approvals',
          icon: ShieldCheck,
          hint: 'Client & release sign-offs',
        },
      ]
    : [];

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Authenticated Workspace"
        title={`Welcome, ${user.full_name}`}
        description={`Signed in as ${user.email}${primaryRole ? ` (${primaryRole})` : ''}. Active memberships: ${memberships.length}.`}
        actions={
          <div className="flex flex-wrap items-center gap-2.5">
            {metrics && (
              <Badge variant={metrics.database_status === 'ok' ? 'success' : 'warning'} dot>
                DB: {metrics.database_status}
              </Badge>
            )}
            <Link href="/dashboard/tickets">
              <Button variant="primary" rightIcon={<ArrowRight className="h-4 w-4" />}>
                Open Tickets
              </Button>
            </Link>
          </div>
        }
      />

      {loading ? (
        <LoadingState label="Loading live PostgreSQL workspace telemetry..." />
      ) : error ? (
        <Card>
          <CardContent className="py-6 text-sm text-[#B91C1C]">{error}</CardContent>
        </Card>
      ) : (
        <>
          <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 xl:grid-cols-4">
            {statCards.map((stat) => {
              const Icon = stat.icon;
              return (
                <Card key={stat.label}>
                  <CardHeader>
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-semibold uppercase tracking-wider text-[#787392]">
                        {stat.label}
                      </span>
                      <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-[#EDE6FF] text-[#9670E8]">
                        <Icon className="h-4 w-4" />
                      </div>
                    </div>
                    <CardTitle className="pt-2 text-3xl font-extrabold">{stat.value}</CardTitle>
                    <CardDescription>{stat.hint}</CardDescription>
                  </CardHeader>
                  <CardContent>
                    <Link
                      href={stat.href}
                      className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#9670E8] hover:text-[#8158DC]"
                    >
                      <span>Open module</span>
                      <ArrowRight className="h-3.5 w-3.5" />
                    </Link>
                  </CardContent>
                </Card>
              );
            })}
          </div>

          {metrics && (
            <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
              <Card>
                <CardHeader>
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2.5">
                      <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-[#EDE6FF] text-[#9670E8]">
                        <Activity className="h-4 w-4" />
                      </div>
                      <CardTitle>Orchestration Telemetry</CardTitle>
                    </div>
                    <Badge
                      variant={
                        metrics.orchestrator_engine_mode === 'langgraph_native'
                          ? 'success'
                          : 'lavender'
                      }
                    >
                      {metrics.orchestrator_engine_mode}
                    </Badge>
                  </div>
                  <CardDescription>
                    Active runs: {metrics.active_orchestrations} · Failed runs: {metrics.failed_orchestrations}
                  </CardDescription>
                </CardHeader>
                <CardContent className="space-y-3 text-xs text-[#4C4866]">
                  {metrics.orchestrator_note && (
                    <p className="rounded-xl border border-[#FDE68A] bg-[#FFFBEB] px-3 py-2 text-[#B45309]">
                      Runtime note: {metrics.orchestrator_note}
                    </p>
                  )}
                  <div className="flex flex-wrap gap-3">
                    <Link href="/dashboard/agents">
                      <Button variant="outline" size="sm" leftIcon={<Bot className="h-3.5 w-3.5" />}>
                        8 AI Agents
                      </Button>
                    </Link>
                    <Link href="/dashboard/orchestration">
                      <Button variant="outline" size="sm" leftIcon={<Activity className="h-3.5 w-3.5" />}>
                        Workflow Runs
                      </Button>
                    </Link>
                  </div>
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle>Recent Tickets</CardTitle>
                  <CardDescription>Latest authorized requests in your organizations.</CardDescription>
                </CardHeader>
                <CardContent>
                  {recentTickets.length === 0 ? (
                    <EmptyState
                      icon={<Ticket className="h-5 w-5" />}
                      title="No tickets submitted yet"
                      description="Create a project and submit your first feature request or bug report."
                      action={
                        <Link href="/dashboard/tickets">
                          <Button variant="primary" size="sm">
                            Go to Tickets
                          </Button>
                        </Link>
                      }
                    />
                  ) : (
                    <div className="divide-y divide-[#F1ECFF]">
                      {recentTickets.map((ticket) => (
                        <Link
                          key={ticket.id}
                          href={`/dashboard/tickets/${ticket.id}`}
                          className="flex items-center justify-between py-2.5 hover:bg-[#FAF9FF] px-2 -mx-2 rounded-lg transition-colors"
                        >
                          <div className="min-w-0">
                            <p className="text-xs font-semibold text-[#9670E8]">
                              {ticket.ticket_number}
                            </p>
                            <p className="truncate text-sm font-medium text-[#17152C]">
                              {ticket.title}
                            </p>
                          </div>
                          <Badge variant="lavender">{ticket.status.replaceAll('_', ' ')}</Badge>
                        </Link>
                      ))}
                    </div>
                  )}
                </CardContent>
              </Card>
            </div>
          )}
        </>
      )}
    </div>
  );
}
