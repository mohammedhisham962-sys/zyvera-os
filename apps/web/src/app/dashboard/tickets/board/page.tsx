'use client';

import * as React from 'react';
import Link from 'next/link';
import {
  Calendar,
  MessageSquare,
  Paperclip,
  Plus,
  Search,
  SquareKanban,
  UserCheck,
} from 'lucide-react';
import { useAuth } from '@/components/auth/AuthContext';
import {
  Badge,
  Button,
  Card,
  EmptyState,
  Input,
  LoadingState,
  PageHeader,
} from '@/components/ui';
import type {
  ProjectDto,
  TicketDto,
  TicketPriority,
  TicketStatus,
  TicketType,
} from '@/lib/api';

const BOARD_STATUSES: TicketStatus[] = [
  'SUBMITTED',
  'TRIAGE',
  'AWAITING_CLARIFICATION',
  'PLANNED',
  'APPROVED_FOR_DEVELOPMENT',
  'IN_PROGRESS',
  'CODE_REVIEW',
  'TESTING',
  'SECURITY_REVIEW',
  'CLIENT_REVIEW',
  'AWAITING_DEPLOYMENT_APPROVAL',
  'READY_TO_DEPLOY',
  'DEPLOYED',
  'COMPLETED',
  'REJECTED',
  'BLOCKED',
  'CANCELLED',
];

const TICKET_PRIORITIES: TicketPriority[] = ['LOW', 'MEDIUM', 'HIGH', 'CRITICAL'];
const TICKET_TYPES: TicketType[] = ['FEATURE', 'BUG', 'MAINTENANCE'];

const COLUMN_META: Record<
  TicketStatus,
  { label: string; accent: string; dot: string }
> = {
  SUBMITTED: { label: 'Submitted', accent: 'border-t-[#C7AEFF]', dot: 'bg-[#9670E8]' },
  TRIAGE: { label: 'Triage', accent: 'border-t-[#A78BFA]', dot: 'bg-[#A78BFA]' },
  AWAITING_CLARIFICATION: {
    label: 'Awaiting Clarification',
    accent: 'border-t-[#F59E0B]',
    dot: 'bg-[#F59E0B]',
  },
  PLANNED: { label: 'Planned', accent: 'border-t-[#818CF8]', dot: 'bg-[#818CF8]' },
  APPROVED_FOR_DEVELOPMENT: {
    label: 'Approved for Dev',
    accent: 'border-t-[#9670E8]',
    dot: 'bg-[#9670E8]',
  },
  IN_PROGRESS: {
    label: 'In Progress',
    accent: 'border-t-[#7C3AED]',
    dot: 'bg-[#7C3AED]',
  },
  CODE_REVIEW: {
    label: 'Code Review',
    accent: 'border-t-[#6366F1]',
    dot: 'bg-[#6366F1]',
  },
  TESTING: { label: 'Testing', accent: 'border-t-[#0EA5E9]', dot: 'bg-[#0EA5E9]' },
  SECURITY_REVIEW: {
    label: 'Security Review',
    accent: 'border-t-[#8B5CF6]',
    dot: 'bg-[#8B5CF6]',
  },
  CLIENT_REVIEW: {
    label: 'Client Review',
    accent: 'border-t-[#F59E0B]',
    dot: 'bg-[#F59E0B]',
  },
  AWAITING_DEPLOYMENT_APPROVAL: {
    label: 'Deploy Approval',
    accent: 'border-t-[#D97706]',
    dot: 'bg-[#D97706]',
  },
  READY_TO_DEPLOY: {
    label: 'Ready to Deploy',
    accent: 'border-t-[#10B981]',
    dot: 'bg-[#10B981]',
  },
  DEPLOYED: {
    label: 'Deployed',
    accent: 'border-t-[#0D9488]',
    dot: 'bg-[#0D9488]',
  },
  COMPLETED: {
    label: 'Completed',
    accent: 'border-t-[#059669]',
    dot: 'bg-[#059669]',
  },
  REJECTED: { label: 'Rejected', accent: 'border-t-[#DC2626]', dot: 'bg-[#DC2626]' },
  BLOCKED: { label: 'Blocked', accent: 'border-t-[#EF4444]', dot: 'bg-[#EF4444]' },
  CANCELLED: { label: 'Cancelled', accent: 'border-t-[#9CA3AF]', dot: 'bg-[#9CA3AF]' },
};

function priorityVariant(priority: string) {
  if (priority === 'CRITICAL') return 'danger';
  if (priority === 'HIGH') return 'warning';
  if (priority === 'MEDIUM') return 'lavender';
  return 'neutral';
}

function statusVariant(status: string) {
  if (
    status === 'COMPLETED' ||
    status === 'READY_TO_DEPLOY' ||
    status === 'DEPLOYED'
  ) {
    return 'success';
  }
  if (status === 'BLOCKED' || status === 'CANCELLED' || status === 'REJECTED') {
    return 'danger';
  }
  if (
    status === 'AWAITING_CLARIFICATION' ||
    status === 'CLIENT_REVIEW' ||
    status === 'AWAITING_DEPLOYMENT_APPROVAL'
  ) {
    return 'warning';
  }
  if (
    status === 'APPROVED_FOR_DEVELOPMENT' ||
    status === 'IN_PROGRESS' ||
    status === 'TESTING' ||
    status === 'CODE_REVIEW' ||
    status === 'SECURITY_REVIEW'
  ) {
    return 'violet';
  }
  return 'lavender';
}

export default function TicketBoardPage() {
  const { hasAnyRole } = useAuth();
  const canCreateTicket = hasAnyRole([
    'SUPER_ADMIN',
    'ADMIN',
    'PROJECT_MANAGER',
    'CLIENT_ADMIN',
    'CLIENT_MEMBER',
  ]);

  const [tickets, setTickets] = React.useState<TicketDto[]>([]);
  const [projects, setProjects] = React.useState<ProjectDto[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  const [search, setSearch] = React.useState('');
  const [projectFilter, setProjectFilter] = React.useState('');
  const [priorityFilter, setPriorityFilter] = React.useState('');
  const [typeFilter, setTypeFilter] = React.useState('');
  const [reloadTick, setReloadTick] = React.useState(0);

  React.useEffect(() => {
    let cancelled = false;
    async function loadProjects() {
      try {
        const res = await fetch('/api/projects', { cache: 'no-store' });
        if (!res.ok || cancelled) return;
        const data = (await res.json()) as ProjectDto[];
        if (!cancelled && Array.isArray(data)) setProjects(data);
      } catch {
        // Filtering by project is optional when this request fails.
      }
    }
    void loadProjects();
    return () => {
      cancelled = true;
    };
  }, []);

  React.useEffect(() => {
    let cancelled = false;
    async function fetchTickets() {
      try {
        setLoading(true);
        const params = new URLSearchParams();
        if (search.trim()) params.set('search', search.trim());
        if (projectFilter) params.set('project_id', projectFilter);
        if (priorityFilter) params.set('priority', priorityFilter);
        if (typeFilter) params.set('ticket_type', typeFilter);
        const qs = params.toString();

        const res = await fetch(qs ? `/api/tickets?${qs}` : '/api/tickets', {
          cache: 'no-store',
        });
        const body = (await res.json().catch(() => null)) as
          | TicketDto[]
          | { detail?: string }
          | null;

        if (cancelled) return;
        if (!res.ok) {
          const detail =
            body && !Array.isArray(body) ? body.detail : 'Unable to load board.';
          setError(detail ?? 'Unable to load board.');
          return;
        }
        setError(null);
        setTickets(Array.isArray(body) ? body : []);
      } catch {
        if (!cancelled) setError('Unable to reach the ticket service.');
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    void fetchTickets();
    return () => {
      cancelled = true;
    };
  }, [search, projectFilter, priorityFilter, typeFilter, reloadTick]);

  const grouped = React.useMemo(() => {
    const groups = new Map<string, TicketDto[]>();
    for (const status of BOARD_STATUSES) groups.set(status, []);
    for (const ticket of tickets) {
      const bucket = groups.get(ticket.status);
      if (bucket) bucket.push(ticket);
    }
    for (const bucket of groups.values()) {
      bucket.sort(
        (a, b) =>
          new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime()
      );
    }
    return groups;
  }, [tickets]);

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Engineering Intake"
        title="Ticket Board"
        description="Visualize every workflow status across authorized projects. Transitions are performed from the ticket detail view with backend enforcement."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="outline"
              leftIcon={<SquareKanban className="h-4 w-4" />}
              onClick={() => setReloadTick((value) => value + 1)}
            >
              Refresh
            </Button>
            <Link href="/dashboard/tickets">
              <Button variant="outline">List View</Button>
            </Link>
            {canCreateTicket && (
              <Link href="/dashboard/tickets">
                <Button
                  variant="primary"
                  leftIcon={<Plus className="h-4 w-4" />}
                >
                  Create Ticket
                </Button>
              </Link>
            )}
          </div>
        }
      />

      <Card className="p-4">
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-4">
          <Input
            placeholder="Search number, title, or details..."
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            leftIcon={<Search className="h-4 w-4" />}
            aria-label="Search tickets"
          />
          <select
            aria-label="Filter by project"
            value={projectFilter}
            onChange={(event) => setProjectFilter(event.target.value)}
            className="h-10 w-full rounded-xl border border-[#E6DFFF] bg-white px-3 text-sm text-[#17152C] focus:border-[#9670E8] focus:outline-none"
          >
            <option value="">All Authorized Projects</option>
            {projects.map((project) => (
              <option key={project.id} value={project.id}>
                [{project.project_key}] {project.name}
              </option>
            ))}
          </select>
          <select
            aria-label="Filter by priority"
            value={priorityFilter}
            onChange={(event) => setPriorityFilter(event.target.value)}
            className="h-10 w-full rounded-xl border border-[#E6DFFF] bg-white px-3 text-sm text-[#17152C] focus:border-[#9670E8] focus:outline-none"
          >
            <option value="">All Priorities</option>
            {TICKET_PRIORITIES.map((priority) => (
              <option key={priority} value={priority}>
                {priority}
              </option>
            ))}
          </select>
          <select
            aria-label="Filter by ticket type"
            value={typeFilter}
            onChange={(event) => setTypeFilter(event.target.value)}
            className="h-10 w-full rounded-xl border border-[#E6DFFF] bg-white px-3 text-sm text-[#17152C] focus:border-[#9670E8] focus:outline-none"
          >
            <option value="">All Types</option>
            {TICKET_TYPES.map((type) => (
              <option key={type} value={type}>
                {type}
              </option>
            ))}
          </select>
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
        <LoadingState label="Loading ticket board..." />
      ) : tickets.length === 0 ? (
        <EmptyState
          icon={<SquareKanban className="h-5 w-5" />}
          title="No tickets on the board"
          description="Create a ticket or clear your filters to populate the workflow board."
          action={
            canCreateTicket ? (
              <Link href="/dashboard/tickets">
                <Button
                  variant="primary"
                  leftIcon={<Plus className="h-4 w-4" />}
                >
                  Create Ticket
                </Button>
              </Link>
            ) : undefined
          }
        />
      ) : (
        <div className="-mx-1 overflow-x-auto pb-3">
          <div className="flex min-w-max gap-4 px-1">
            {BOARD_STATUSES.map((status) => {
              const meta = COLUMN_META[status];
              const columnTickets = grouped.get(status) ?? [];
              return (
                <section
                  key={status}
                  aria-label={`${meta.label} tickets`}
                  className={`w-[286px] shrink-0 rounded-2xl border border-[#E6DFFF] border-t-[3px] bg-[#FAF9FF] ${meta.accent}`}
                >
                  <div className="flex items-center justify-between gap-2 px-4 py-3">
                    <div className="flex items-center gap-2">
                      <span
                        className={`h-2 w-2 rounded-full ${meta.dot}`}
                        aria-hidden="true"
                      />
                      <h2 className="text-xs font-bold uppercase tracking-[0.08em] text-[#4C4866]">
                        {meta.label}
                      </h2>
                    </div>
                    <span className="rounded-full border border-[#E6DFFF] bg-white px-2 py-0.5 text-[11px] font-semibold text-[#787392]">
                      {columnTickets.length}
                    </span>
                  </div>

                  <div className="space-y-2 px-2 pb-3">
                    {columnTickets.length === 0 ? (
                      <div className="rounded-xl border border-dashed border-[#E6DFFF] bg-white/60 px-3 py-6 text-center text-xs text-[#787392]">
                        No tickets
                      </div>
                    ) : (
                      columnTickets.map((ticket) => (
                        <Link
                          key={ticket.id}
                          href={`/dashboard/tickets/${ticket.id}`}
                          className="block rounded-xl border border-[#E6DFFF] bg-white p-3 transition-all hover:border-[#C7AEFF] hover:shadow-[0_4px_14px_rgba(150,112,232,0.12)]"
                        >
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="font-mono text-[10px] font-bold text-[#9670E8]">
                              {ticket.ticket_number}
                            </span>
                            <Badge variant={priorityVariant(ticket.priority)}>
                              {ticket.priority}
                            </Badge>
                            <Badge variant={statusVariant(ticket.status)}>
                              {ticket.ticket_type}
                            </Badge>
                          </div>
                          <p className="mt-2 line-clamp-2 font-[family-name:var(--font-manrope)] text-sm font-bold text-[#17152C]">
                            {ticket.title}
                          </p>
                          <div className="mt-2 space-y-1 text-[11px] text-[#787392]">
                            <p className="truncate">
                              {ticket.project_name ?? ticket.project_id}
                              {ticket.organization_name
                                ? ` • ${ticket.organization_name}`
                                : ''}
                            </p>
                            <div className="flex flex-wrap items-center gap-3">
                              <span className="inline-flex items-center gap-1">
                                <UserCheck className="h-3 w-3" />
                                {ticket.assignee_name ?? 'Unassigned'}
                              </span>
                              <span className="inline-flex items-center gap-1">
                                <MessageSquare className="h-3 w-3" />
                                {ticket.comment_count}
                              </span>
                              <span className="inline-flex items-center gap-1">
                                <Paperclip className="h-3 w-3" />
                                {ticket.attachment_count}
                              </span>
                            </div>
                            {ticket.due_date && (
                              <span className="inline-flex items-center gap-1">
                                <Calendar className="h-3 w-3" />
                                Due{' '}
                                {new Date(ticket.due_date).toLocaleDateString()}
                              </span>
                            )}
                            {ticket.status === 'BLOCKED' && ticket.blocked_reason && (
                              <p className="line-clamp-2 rounded-lg bg-[#FFF7ED] px-2 py-1 text-[#92400E]">
                                {ticket.blocked_reason}
                              </p>
                            )}
                          </div>
                        </Link>
                      ))
                    )}
                  </div>
                </section>
              );
            })}
          </div>
        </div>
      )}

      <div className="text-xs text-[#787392]">
        The board is a read-only projection of the canonical workflow. Status
        changes must be made from a ticket detail page and are validated by the
        backend workflow engine.
      </div>
    </div>
  );
}
