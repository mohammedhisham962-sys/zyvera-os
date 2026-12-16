'use client';

import { EditTicketModal } from '@/components/tickets/EditTicketModal';
import { TicketOrchestrationPanel } from '@/components/tickets/TicketOrchestrationPanel';

import * as React from 'react';
import Link from 'next/link';
import {
  ArrowRightLeft,
  Calendar,
  CircleAlert,
  Clock,
  HelpCircle,
  Lock,
  MessageSquare,
  Paperclip,
  Send,
  ShieldAlert,
  UserCheck,
} from 'lucide-react';
import { useAuth } from '@/components/auth/AuthContext';
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
  EmptyState,
  Input,
  LoadingState,
  PageHeader,
} from '@/components/ui';
import type {
  MembershipDto,
  TicketActivityDto,
  TicketCommentDto,
  TicketDetailDto,
  TicketPriority,
} from '@/lib/api';

const TICKET_PRIORITIES: TicketPriority[] = ['LOW', 'MEDIUM', 'HIGH', 'CRITICAL'];

const STAFF_ROLES = [
  'SUPER_ADMIN',
  'ADMIN',
  'PROJECT_MANAGER',
  'DEVELOPER',
  'QA_ENGINEER',
  'SECURITY_ENGINEER',
];

const CLIENT_ROLES = ['CLIENT_ADMIN', 'CLIENT_MEMBER'];
const MANAGER_ROLES = ['SUPER_ADMIN', 'ADMIN', 'PROJECT_MANAGER'];

const REASON_TRANSITIONS = new Set([
  'TRIAGE>AWAITING_CLARIFICATION',
  'AWAITING_CLARIFICATION>TRIAGE',
]);

const TEXTAREA_CLASS =
  'w-full rounded-xl border border-[#E6DFFF] bg-white px-3.5 py-2.5 text-sm text-[#17152C] placeholder:text-[#787392]/75 focus:border-[#9670E8] focus:outline-none focus:ring-2 focus:ring-[#C7AEFF]/40';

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

function priorityVariant(priority: string) {
  if (priority === 'CRITICAL') return 'danger';
  if (priority === 'HIGH') return 'warning';
  if (priority === 'MEDIUM') return 'lavender';
  return 'neutral';
}

function statusLabel(status: string | null | undefined) {
  if (!status) return '—';
  return status.replaceAll('_', ' ');
}

function roleForOrganization(
  memberships: MembershipDto[],
  organizationId: string
): string | null {
  return (
    memberships.find((membership) => membership.organization_id === organizationId)
      ?.role ?? null
  );
}

function requiresReason(source: string, target: string) {
  return (
    target === 'BLOCKED' ||
    target === 'CANCELLED' ||
    source === 'BLOCKED' ||
    REASON_TRANSITIONS.has(`${source}>${target}`)
  );
}

function renderActivityIcon(kind: string) {
  const iconClass = 'h-3.5 w-3.5';
  if (kind === 'status_transition') return <ArrowRightLeft className={iconClass} />;
  if (kind === 'clarification_request') return <HelpCircle className={iconClass} />;
  if (kind === 'clarification_response') return <MessageSquare className={iconClass} />;
  if (kind === 'internal_note') return <Lock className={iconClass} />;
  if (kind === 'attachment') return <Paperclip className={iconClass} />;
  return <MessageSquare className={iconClass} />;
}

function ActivityEvent({ event }: Readonly<{ event: TicketActivityDto }>) {
  const isTransition = event.kind === 'status_transition';
  const isInternal = event.kind === 'internal_note';

  let title = 'Comment';
  if (isTransition) {
    title = `${statusLabel(event.from_status)} to ${statusLabel(event.to_status)}`;
  } else if (event.kind === 'clarification_request') {
    title = 'Clarification requested';
  } else if (event.kind === 'clarification_response') {
    title = 'Client clarification response';
  } else if (event.kind === 'internal_note') {
    title = 'Internal note';
  } else if (event.kind === 'attachment') {
    title = 'Attachment added';
  }

  return (
    <div className="flex gap-3 p-4">
      <div
        className={`flex-shrink-0 h-8 w-8 rounded-full flex items-center justify-center ${
          isInternal
            ? 'bg-[#FFF7ED] text-[#B45309]'
            : isTransition
              ? 'bg-[#EDE6FF] text-[#9670E8]'
              : 'bg-[#F4F3F8] text-[#4C4866]'
        }`}
      >
        {renderActivityIcon(event.kind)}
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2 text-xs text-[#787392]">
          <span className="font-semibold text-[#17152C]">{title}</span>
          {isInternal && <Badge variant="warning">Staff only</Badge>}
          <span>•</span>
          <span className="inline-flex items-center gap-1">
            <Clock className="h-3 w-3" />
            {new Date(event.created_at).toLocaleString()}
          </span>
        </div>
        <p className="mt-1 text-xs text-[#787392]">
          {event.actor_name ?? 'Zyvera Team'}
        </p>
        {event.body && (
          <p className="mt-2 whitespace-pre-wrap text-sm leading-relaxed text-[#17152C]">
            {event.body}
          </p>
        )}
        {event.reason && (
          <p className="mt-2 rounded-lg border border-[#E6DFFF] bg-[#FAF9FF] px-3 py-2 text-xs text-[#4C4866]">
            <span className="font-semibold">Reason:</span> {event.reason}
          </p>
        )}
        {event.kind === 'attachment' && (
          <p className="mt-2 text-sm text-[#17152C]">
            {event.filename}
            {event.size_bytes != null
              ? ` • ${(event.size_bytes / 1024).toFixed(1)} KB`
              : ''}
          </p>
        )}
      </div>
    </div>
  );
}

export default function TicketDetailPage({
  params,
}: Readonly<{
  params: Promise<{ id: string }>;
}>) {
  const { user, memberships } = useAuth();

  const [ticketId, setTicketId] = React.useState<string | null>(null);
  const [ticket, setTicket] = React.useState<TicketDetailDto | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);
  const [actionError, setActionError] = React.useState<string | null>(null);

  const [activity, setActivity] = React.useState<TicketActivityDto[]>([]);
  const [notes, setNotes] = React.useState<TicketCommentDto[]>([]);
  const [timelineLoading, setTimelineLoading] = React.useState(false);
  const [timelineTick, setTimelineTick] = React.useState(0);

  const [statusTarget, setStatusTarget] = React.useState('');
  const [statusReason, setStatusReason] = React.useState('');
  const [statusSaving, setStatusSaving] = React.useState(false);

  const [commentBody, setCommentBody] = React.useState('');
  const [commentSaving, setCommentSaving] = React.useState(false);

  const [question, setQuestion] = React.useState('');
  const [questionSaving, setQuestionSaving] = React.useState(false);
  const [responseBody, setResponseBody] = React.useState('');
  const [responseSaving, setResponseSaving] = React.useState(false);

  const [noteBody, setNoteBody] = React.useState('');
  const [noteSaving, setNoteSaving] = React.useState(false);

  const [priorityUpdating, setPriorityUpdating] = React.useState(false);
  const [newPriority, setNewPriority] = React.useState<TicketPriority>('MEDIUM');
  const [assignUpdating, setAssignUpdating] = React.useState(false);
  const [newAssigneeId, setNewAssigneeId] = React.useState<string | null>(null);
  const [editOpen, setEditOpen] = React.useState(false);
  const [ticketReloadTick, setTicketReloadTick] = React.useState(0);

  React.useEffect(() => {
    let cancelled = false;
    params.then(({ id }) => {
      if (cancelled) return;
      setTicketId(id);
    });
    return () => {
      cancelled = true;
    };
  }, [params]);

  React.useEffect(() => {
    if (!ticketId) return;
    let cancelled = false;
    async function fetchTicket() {
      const id = ticketId;
      if (!id) return;
      try {
        setLoading(true);
        const res = await fetch(`/api/tickets/${encodeURIComponent(id)}`, {
          cache: 'no-store',
        });
        const body = (await res.json().catch(() => null)) as
          | TicketDetailDto
          | { detail?: string }
          | null;
        if (cancelled) return;
        if (!res.ok) {
          setError(
            (body && !Array.isArray(body) && 'detail' in body
              ? body.detail
              : null) ?? 'Unable to load ticket.'
          );
          return;
        }
        setError(null);
        setTicket(body as TicketDetailDto);
      } catch {
        if (!cancelled) setError('Unable to reach the ticket service.');
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    void fetchTicket();
    return () => {
      cancelled = true;
    };
  }, [ticketId, ticketReloadTick]);

  const role = ticket
    ? (user.platform_role ?? roleForOrganization(memberships, ticket.organization_id))
    : user.platform_role ?? null;
  const isStaff = role ? STAFF_ROLES.includes(role) : false;
  const isClient = role ? CLIENT_ROLES.includes(role) : false;
  const canManage = role ? MANAGER_ROLES.includes(role) : false;

  React.useEffect(() => {
    if (!ticket) return;
    let cancelled = false;
    const organizationId = ticket.organization_id;
    const id = ticket.id;

    async function loadTimeline() {
      try {
        setTimelineLoading(true);
        const activityPromise = fetch(
          `/api/tickets/${encodeURIComponent(id)}/activity?org_id=${encodeURIComponent(organizationId)}`,
          { cache: 'no-store' }
        );
        const notesPromise = isStaff
          ? fetch(
              `/api/tickets/${encodeURIComponent(id)}/notes?org_id=${encodeURIComponent(organizationId)}`,
              { cache: 'no-store' }
            )
          : Promise.resolve(null);

        const [activityRes, notesRes] = await Promise.all([
          activityPromise,
          notesPromise,
        ]);
        if (cancelled) return;

        if (activityRes.ok) {
          const data = (await activityRes.json()) as TicketActivityDto[];
          if (!cancelled && Array.isArray(data)) setActivity(data);
        }

        if (notesRes?.ok) {
          const data = (await notesRes.json()) as TicketCommentDto[];
          if (!cancelled && Array.isArray(data)) setNotes(data);
        } else if (!isStaff) {
          if (!cancelled) setNotes([]);
        }
      } catch {
        // Keep the previously loaded timeline on network failures.
      } finally {
        if (!cancelled) setTimelineLoading(false);
      }
    }

    void loadTimeline();
    return () => {
      cancelled = true;
    };
  }, [ticket, isStaff, timelineTick]);

  async function refreshTicket() {
    if (!ticketId) return;
    const res = await fetch(`/api/tickets/${encodeURIComponent(ticketId)}`, {
      cache: 'no-store',
    });
    const body = (await res.json().catch(() => null)) as TicketDetailDto | null;
    if (res.ok && body) {
      setTicket(body);
      setTimelineTick((value) => value + 1);
    }
  }

  const handleStatusChange = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!ticket || !statusTarget) return;
    setActionError(null);

    const reason = statusReason.trim();
    if (requiresReason(ticket.status, statusTarget) && !reason) {
      setActionError(
        `A reason is required to move this ticket from ${statusLabel(
          ticket.status
        )} to ${statusLabel(statusTarget)}.`
      );
      return;
    }

    setStatusSaving(true);
    try {
      const res = await fetch(
        `/api/tickets/${encodeURIComponent(ticket.id)}/status?org_id=${encodeURIComponent(
          ticket.organization_id
        )}`,
        {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            status: statusTarget,
            expected_version: ticket.version,
            ...(reason ? { reason } : {}),
          }),
        }
      );
      const body = (await res.json().catch(() => null)) as
        | TicketDetailDto
        | { detail?: string }
        | null;
      if (!res.ok) {
        setActionError(
          (body && !Array.isArray(body) && 'detail' in body ? body.detail : null) ??
            'Failed to update status.'
        );
        if (res.status === 409) await refreshTicket();
        return;
      }
      setTicket(body as TicketDetailDto);
      setStatusTarget('');
      setStatusReason('');
      setTimelineTick((value) => value + 1);
    } catch {
      setActionError('Unable to reach the ticket service.');
    } finally {
      setStatusSaving(false);
    }
  };

  const handleAddComment = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!ticket || !commentBody.trim()) return;
    setActionError(null);
    setCommentSaving(true);
    try {
      const res = await fetch(
        `/api/tickets/${encodeURIComponent(ticket.id)}/comments?org_id=${encodeURIComponent(
          ticket.organization_id
        )}`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ body: commentBody.trim() }),
        }
      );
      const body = (await res.json().catch(() => null)) as { detail?: string };
      if (!res.ok) {
        setActionError(body?.detail ?? 'Failed to add comment.');
        return;
      }
      setCommentBody('');
      await refreshTicket();
    } catch {
      setActionError('Unable to reach the ticket service.');
    } finally {
      setCommentSaving(false);
    }
  };

  const handleRequestClarification = async (
    event: React.FormEvent<HTMLFormElement>
  ) => {
    event.preventDefault();
    if (!ticket || !question.trim()) return;
    setActionError(null);
    setQuestionSaving(true);
    try {
      const res = await fetch(
        `/api/tickets/${encodeURIComponent(ticket.id)}/clarifications?org_id=${encodeURIComponent(
          ticket.organization_id
        )}`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            question: question.trim(),
            expected_version: ticket.version,
          }),
        }
      );
      const body = (await res.json().catch(() => null)) as
        | TicketDetailDto
        | { detail?: string }
        | null;
      if (!res.ok) {
        setActionError(
          (body && !Array.isArray(body) && 'detail' in body ? body.detail : null) ??
            'Failed to request clarification.'
        );
        return;
      }
      setTicket(body as TicketDetailDto);
      setQuestion('');
      setTimelineTick((value) => value + 1);
    } catch {
      setActionError('Unable to reach the ticket service.');
    } finally {
      setQuestionSaving(false);
    }
  };

  const latestClarification = React.useMemo(() => {
    for (let index = activity.length - 1; index >= 0; index -= 1) {
      if (activity[index].kind === 'clarification_request') {
        return activity[index];
      }
    }
    return null;
  }, [activity]);

  const handleRespondToClarification = async (
    event: React.FormEvent<HTMLFormElement>
  ) => {
    event.preventDefault();
    if (!ticket || !responseBody.trim()) return;
    setActionError(null);
    setResponseSaving(true);
    try {
      const res = await fetch(
        `/api/tickets/${encodeURIComponent(
          ticket.id
        )}/clarifications/respond?org_id=${encodeURIComponent(
          ticket.organization_id
        )}`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            response: responseBody.trim(),
            expected_version: ticket.version,
            ...(latestClarification
              ? { clarification_id: latestClarification.id }
              : {}),
          }),
        }
      );
      const body = (await res.json().catch(() => null)) as
        | TicketDetailDto
        | { detail?: string }
        | null;
      if (!res.ok) {
        setActionError(
          (body && !Array.isArray(body) && 'detail' in body ? body.detail : null) ??
            'Failed to respond to clarification.'
        );
        return;
      }
      setTicket(body as TicketDetailDto);
      setResponseBody('');
      setTimelineTick((value) => value + 1);
    } catch {
      setActionError('Unable to reach the ticket service.');
    } finally {
      setResponseSaving(false);
    }
  };

  const handleAddNote = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!ticket || !noteBody.trim()) return;
    setActionError(null);
    setNoteSaving(true);
    try {
      const res = await fetch(
        `/api/tickets/${encodeURIComponent(ticket.id)}/notes?org_id=${encodeURIComponent(
          ticket.organization_id
        )}`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ body: noteBody.trim() }),
        }
      );
      const body = (await res.json().catch(() => null)) as
        | TicketCommentDto
        | { detail?: string }
        | null;
      if (!res.ok) {
        setActionError(
          (body && !Array.isArray(body) && 'detail' in body ? body.detail : null) ??
            'Failed to add internal note.'
        );
        return;
      }
      setNoteBody('');
      setNotes((current) => [...current, body as TicketCommentDto]);
      setTimelineTick((value) => value + 1);
    } catch {
      setActionError('Unable to reach the ticket service.');
    } finally {
      setNoteSaving(false);
    }
  };

  const handlePriorityChange = async () => {
    if (!ticket) return;
    setActionError(null);
    setPriorityUpdating(true);
    try {
      const res = await fetch(
        `/api/tickets/${encodeURIComponent(ticket.id)}/priority?org_id=${encodeURIComponent(
          ticket.organization_id
        )}`,
        {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ priority: newPriority }),
        }
      );
      const body = (await res.json().catch(() => null)) as
        | TicketDetailDto
        | { detail?: string }
        | null;
      if (!res.ok) {
        setActionError(
          (body && !Array.isArray(body) && 'detail' in body ? body.detail : null) ??
            'Failed to update priority.'
        );
        return;
      }
      setTicket(body as TicketDetailDto);
      setTimelineTick((value) => value + 1);
    } catch {
      setActionError('Unable to reach the ticket service.');
    } finally {
      setPriorityUpdating(false);
    }
  };

  const handleAssign = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!ticket) return;
    setActionError(null);
    setAssignUpdating(true);
    try {
      const res = await fetch(
        `/api/tickets/${encodeURIComponent(ticket.id)}/assign?org_id=${encodeURIComponent(
          ticket.organization_id
        )}`,
        {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ assignee_id: newAssigneeId || null }),
        }
      );
      const body = (await res.json().catch(() => null)) as
        | TicketDetailDto
        | { detail?: string }
        | null;
      if (!res.ok) {
        setActionError(
          (body && !Array.isArray(body) && 'detail' in body ? body.detail : null) ??
            'Failed to assign ticket.'
        );
        return;
      }
      setTicket(body as TicketDetailDto);
      setNewAssigneeId(null);
      setTimelineTick((value) => value + 1);
    } catch {
      setActionError('Unable to reach the ticket service.');
    } finally {
      setAssignUpdating(false);
    }
  };

  if (loading) return <LoadingState label="Loading ticket..." />;
  if (error || !ticket) {
    return (
      <div className="space-y-8">
        <PageHeader
          eyebrow="Engineering Intake"
          title="Ticket"
          description="View and manage a single ticket's lifecycle."
        />
        {error && (
          <div
            role="alert"
            className="rounded-xl border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-sm font-medium text-[#B91C1C]"
          >
            {error}
          </div>
        )}
        <Button onClick={() => window.location.reload()}>Retry</Button>
      </div>
    );
  }

  const allowedTransitions = ticket.allowed_transitions.filter((status) => {
    if (isStaff && ticket.status === 'TRIAGE' && status === 'AWAITING_CLARIFICATION') {
      return false;
    }
    if (
      isClient &&
      ticket.status === 'AWAITING_CLARIFICATION' &&
      status === 'TRIAGE'
    ) {
      return false;
    }
    return true;
  });
  const canEditStatus = allowedTransitions.length > 0;
  const canSetPriority = canManage;
  const canAssign = canManage;
  const showClarificationRequest = isStaff && ticket.status === 'TRIAGE';
  const showClarificationResponse =
    isClient && ticket.status === 'AWAITING_CLARIFICATION';

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Engineering Intake"
        title={`Ticket ${ticket.ticket_number}`}
        description="Track the centralized workflow, client conversation, internal notes, and activity history."
        actions={
          <>
            {(canManage || isStaff) && (
              <Button variant="outline" onClick={() => setEditOpen(true)}>
                Edit Ticket
              </Button>
            )}
            <Link href="/dashboard/tickets/board">
              <Button variant="outline">Board</Button>
            </Link>
            <Link href="/dashboard/tickets">
              <Button variant="outline">Back to Tickets</Button>
            </Link>
          </>
        }
      />

      {actionError && (
        <div
          role="alert"
          className="rounded-xl border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-sm font-medium text-[#B91C1C]"
        >
          {actionError}
        </div>
      )}

      {ticket.status === 'BLOCKED' && (
        <div
          role="status"
          className="flex flex-col gap-3 rounded-xl border border-[#FDE68A] bg-[#FFFBEB] px-4 py-3 sm:flex-row sm:items-start"
        >
          <CircleAlert className="mt-0.5 h-5 w-5 shrink-0 text-[#B45309]" />
          <div className="space-y-1">
            <p className="text-sm font-semibold text-[#92400E]">
              This ticket is blocked
              {ticket.blocked_from_status
                ? ` from ${statusLabel(ticket.blocked_from_status)}`
                : ''}
              .
            </p>
            <p className="text-sm text-[#78350F]">
              {ticket.blocked_reason ?? 'No blocked reason was recorded.'}
            </p>
            {ticket.blocked_from_status && (
              <p className="text-xs text-[#92400E]">
                Unblocking restores the ticket to{' '}
                {statusLabel(ticket.blocked_from_status)} and requires a reason.
              </p>
            )}
          </div>
        </div>
      )}

      <Card>
        <CardHeader className="flex flex-col gap-4 pb-4 lg:flex-row lg:items-start lg:justify-between">
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-xs font-bold text-[#9670E8]">
                {ticket.ticket_number}
              </span>
              <Badge variant={statusVariant(ticket.status)} dot>
                {statusLabel(ticket.status)}
              </Badge>
              <Badge variant={priorityVariant(ticket.priority)}>
                {ticket.priority}
              </Badge>
              <Badge variant="neutral">{ticket.ticket_type}</Badge>
              <Badge variant="lavender">v{ticket.version}</Badge>
            </div>
            <h2 className="font-[family-name:var(--font-manrope)] text-xl font-bold text-[#17152C] truncate">
              {ticket.title}
            </h2>
            <div className="flex flex-wrap items-center gap-4 text-xs text-[#787392]">
              <span className="inline-flex items-center gap-1.5">
                <UserCheck className="h-3.5 w-3.5 text-[#9670E8]" />
                {ticket.creator_name ?? ticket.created_by}
              </span>
              <span className="inline-flex items-center gap-1.5">
                <Calendar className="h-3.5 w-3.5 text-[#9670E8]" />
                {ticket.project_name ?? ticket.project_id}
                {ticket.organization_name ? ` • ${ticket.organization_name}` : ''}
              </span>
              {ticket.due_date && (
                <span className="inline-flex items-center gap-1.5">
                  <Calendar className="h-3.5 w-3.5" />
                  Due {new Date(ticket.due_date).toLocaleDateString()}
                </span>
              )}
            </div>
          </div>
          <Button variant="outline" size="sm" onClick={() => void refreshTicket()}>
            Refresh
          </Button>
        </CardHeader>
        <CardDescription className="whitespace-pre-wrap pt-0">
          {ticket.description}
        </CardDescription>
      </Card>

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
        <div className="space-y-6 xl:col-span-2">
          <Card>
            <CardHeader className="flex flex-row items-center justify-between gap-4">
              <div>
                <CardTitle>Activity Timeline</CardTitle>
                <CardDescription>
                  Status transitions, clarification conversation, comments, and
                  attachments in chronological order.
                </CardDescription>
              </div>
              <Badge variant="lavender">{activity.length} events</Badge>
            </CardHeader>
            <CardContent className="p-0">
              {timelineLoading && activity.length === 0 ? (
                <div className="p-4">
                  <LoadingState label="Loading activity..." />
                </div>
              ) : activity.length > 0 ? (
                <div className="divide-y divide-[#E6DFFF]">
                  {activity.map((event) => (
                    <ActivityEvent key={`${event.kind}-${event.id}`} event={event} />
                  ))}
                </div>
              ) : (
                <EmptyState
                  icon={<MessageSquare className="h-5 w-5" />}
                  title="No activity yet"
                  description="Workflow transitions and comments will appear here."
                />
              )}
            </CardContent>
            <CardFooter className="pt-4">
              <form onSubmit={handleAddComment} className="w-full space-y-3">
                <label className="block text-xs font-semibold uppercase tracking-[0.06em] text-[#4C4866]">
                  Add a public comment
                </label>
                <textarea
                  rows={3}
                  value={commentBody}
                  onChange={(event) => setCommentBody(event.target.value)}
                  placeholder={
                    isStaff
                      ? 'Share a client-visible update...'
                      : 'Reply to the Zyvera team...'
                  }
                  className={TEXTAREA_CLASS}
                />
                <div className="flex items-center justify-between gap-3">
                  <p className="text-xs text-[#787392]">
                    Public comments are visible to the client organization.
                  </p>
                  <Button
                    type="submit"
                    variant="primary"
                    size="sm"
                    loading={commentSaving}
                    disabled={commentSaving || !commentBody.trim()}
                  >
                    Add Comment
                  </Button>
                </div>
              </form>
            </CardFooter>
          </Card>

          {showClarificationRequest && (
            <Card>
              <CardHeader>
                <CardTitle>Request Clarification</CardTitle>
                <CardDescription>
                  Ask the client for missing information. This moves the ticket to
                  Awaiting Clarification.
                </CardDescription>
              </CardHeader>
              <CardContent>
                <form onSubmit={handleRequestClarification} className="space-y-3">
                  <textarea
                    rows={3}
                    value={question}
                    onChange={(event) => setQuestion(event.target.value)}
                    placeholder="Which identity providers and acceptance criteria should be supported?"
                    className={TEXTAREA_CLASS}
                  />
                  <Button
                    type="submit"
                    variant="primary"
                    size="sm"
                    loading={questionSaving}
                    disabled={questionSaving || question.trim().length < 3}
                  >
                    Send Clarification Request
                  </Button>
                </form>
              </CardContent>
            </Card>
          )}

          {showClarificationResponse && (
            <Card>
              <CardHeader>
                <CardTitle>Respond to Clarification</CardTitle>
                <CardDescription>
                  Your response returns the ticket to triage for the Zyvera team.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-4">
                {latestClarification?.body && (
                  <div className="rounded-xl border border-[#FDE68A] bg-[#FFFBEB] px-4 py-3">
                    <p className="text-xs font-semibold uppercase tracking-[0.06em] text-[#92400E]">
                      Clarification question
                    </p>
                    <p className="mt-1 whitespace-pre-wrap text-sm text-[#78350F]">
                      {latestClarification.body}
                    </p>
                  </div>
                )}
                <form onSubmit={handleRespondToClarification} className="space-y-3">
                  <textarea
                    rows={3}
                    value={responseBody}
                    onChange={(event) => setResponseBody(event.target.value)}
                    placeholder="Provide the requested details..."
                    className={TEXTAREA_CLASS}
                  />
                  <Button
                    type="submit"
                    variant="primary"
                    size="sm"
                    leftIcon={<Send className="h-3.5 w-3.5" />}
                    loading={responseSaving}
                    disabled={responseSaving || !responseBody.trim()}
                  >
                    Send Response
                  </Button>
                </form>
              </CardContent>
            </Card>
          )}

          <Card>
            <CardHeader>
              <CardTitle>Attachments</CardTitle>
              <CardDescription>
                Validated attachment metadata only (no unrestricted file uploads).
              </CardDescription>
            </CardHeader>
            <CardContent className="p-0">
              {ticket.attachments.length > 0 ? (
                <div className="divide-y divide-[#E6DFFF]">
                  {ticket.attachments.map((attachment) => (
                    <div key={attachment.id} className="flex items-center gap-3 p-4">
                      <Paperclip className="h-4 w-4 text-[#787392]" />
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm text-[#17152C]">
                          {attachment.filename}
                        </p>
                        <p className="text-xs text-[#787392]">
                          {attachment.content_type} •{' '}
                          {(attachment.size_bytes / 1024).toFixed(1)} KB
                        </p>
                      </div>
                      <span className="text-xs text-[#787392]">
                        {new Date(attachment.created_at).toLocaleDateString()}
                      </span>
                    </div>
                  ))}
                </div>
              ) : (
                <EmptyState
                  icon={<Paperclip className="h-5 w-5" />}
                  title="No attachments"
                  description="Attachment metadata can be recorded for this ticket."
                />
              )}
            </CardContent>
          </Card>

          <TicketOrchestrationPanel
            organizationId={ticket.organization_id}
            ticketId={ticket.id}
            canRunOrchestration={canManage || isStaff}
            onTicketMutated={() => {
              setTicketReloadTick((value) => value + 1);
              setTimelineTick((value) => value + 1);
            }}
          />
        </div>

        <div className="space-y-6">
          <Card>
            <CardHeader>
              <CardTitle>Workflow</CardTitle>
              <CardDescription>
                Transitions are enforced by the backend for your role.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="rounded-xl border border-[#E6DFFF] bg-[#FAF9FF] p-4">
                <p className="text-xs font-semibold uppercase tracking-[0.06em] text-[#787392]">
                  Current status
                </p>
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <Badge variant={statusVariant(ticket.status)} dot>
                    {statusLabel(ticket.status)}
                  </Badge>
                  <span className="text-xs text-[#787392]">
                    Version {ticket.version}
                  </span>
                </div>
                {ticket.blocked_reason && (
                  <p className="mt-3 text-xs text-[#78350F]">
                    {ticket.blocked_reason}
                  </p>
                )}
              </div>

              {canEditStatus ? (
                <form onSubmit={handleStatusChange} className="space-y-3">
                  <div className="space-y-1.5">
                    <label className="block text-xs font-semibold uppercase tracking-[0.06em] text-[#4C4866]">
                      Next status
                    </label>
                    <select
                      value={statusTarget}
                      onChange={(event) => setStatusTarget(event.target.value)}
                      disabled={statusSaving}
                      className="h-10 w-full rounded-xl border border-[#E6DFFF] bg-white px-3 text-sm text-[#17152C] focus:border-[#9670E8] focus:outline-none"
                    >
                      <option value="">Select a status...</option>
                      {allowedTransitions.map((status) => (
                        <option key={status} value={status}>
                          {statusLabel(status)}
                        </option>
                      ))}
                    </select>
                  </div>

                  {statusTarget &&
                    requiresReason(ticket.status, statusTarget) && (
                      <div className="space-y-1.5">
                        <label className="block text-xs font-semibold uppercase tracking-[0.06em] text-[#4C4866]">
                          Reason (required)
                        </label>
                        <textarea
                          rows={3}
                          value={statusReason}
                          onChange={(event) => setStatusReason(event.target.value)}
                          placeholder="Explain the blocking, cancellation, or clarification reason..."
                          className={TEXTAREA_CLASS}
                        />
                      </div>
                    )}

                  <Button
                    type="submit"
                    variant="primary"
                    size="sm"
                    loading={statusSaving}
                    disabled={statusSaving || !statusTarget}
                  >
                    Apply Transition
                  </Button>
                  <p className="text-xs text-[#787392]">
                    A version check prevents overwriting concurrent updates.
                  </p>
                </form>
              ) : (
                <p className="text-xs text-[#787392]">
                  No workflow transitions are available for your role in the current
                  status.
                </p>
              )}
            </CardContent>
          </Card>

          {isStaff && (
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <Lock className="h-4 w-4 text-[#B45309]" />
                  Internal Notes
                </CardTitle>
                <CardDescription>
                  Staff-only context. Internal notes are never returned to clients.
                </CardDescription>
              </CardHeader>
              <CardContent className="p-0">
                {notes.length > 0 ? (
                  <div className="divide-y divide-[#E6DFFF]">
                    {notes.map((note) => (
                      <div key={note.id} className="p-4">
                        <div className="flex items-center gap-2 text-xs text-[#787392]">
                          <span className="font-semibold text-[#17152C]">
                            {note.author_name}
                          </span>
                          <span>•</span>
                          <span>{new Date(note.created_at).toLocaleString()}</span>
                        </div>
                        <p className="mt-1 whitespace-pre-wrap text-sm text-[#17152C]">
                          {note.body}
                        </p>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="px-4 py-6 text-xs text-[#787392]">
                    No internal notes yet.
                  </div>
                )}
              </CardContent>
              <CardFooter className="pt-4">
                <form onSubmit={handleAddNote} className="w-full space-y-3">
                  <textarea
                    rows={3}
                    value={noteBody}
                    onChange={(event) => setNoteBody(event.target.value)}
                    placeholder="Add context for Zyvera staff only..."
                    className={TEXTAREA_CLASS}
                  />
                  <Button
                    type="submit"
                    variant="outline"
                    size="sm"
                    leftIcon={<Lock className="h-3.5 w-3.5" />}
                    loading={noteSaving}
                    disabled={noteSaving || !noteBody.trim()}
                  >
                    Add Internal Note
                  </Button>
                </form>
              </CardFooter>
            </Card>
          )}

          <Card>
            <CardHeader>
              <CardTitle>Details</CardTitle>
              <CardDescription>Priority and assignment controls.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="rounded-xl border border-[#E6DFFF] bg-[#FAF9FF] p-4">
                <p className="text-xs font-semibold uppercase tracking-[0.06em] text-[#787392]">
                  Project
                </p>
                <p className="mt-1 text-sm text-[#17152C]">
                  {ticket.project_name ?? ticket.project_id}
                </p>
                <p className="mt-1 text-xs text-[#787392]">
                  {ticket.organization_name ?? ticket.organization_id}
                </p>
                <p className="mt-3 text-xs font-semibold uppercase tracking-[0.06em] text-[#787392]">
                  Assignee
                </p>
                <p className="mt-1 text-sm text-[#17152C]">
                  {ticket.assignee_name ?? 'Unassigned'}
                </p>
                {ticket.assignee_email && (
                  <p className="mt-1 text-xs text-[#787392]">
                    {ticket.assignee_email}
                  </p>
                )}
              </div>

              <div className="space-y-2">
                <label className="block text-xs font-semibold uppercase tracking-[0.06em] text-[#4C4866]">
                  Priority
                </label>
                <select
                  value={newPriority}
                  onChange={(event) =>
                    setNewPriority(event.target.value as TicketPriority)
                  }
                  disabled={priorityUpdating || !canSetPriority}
                  className="h-10 w-full rounded-xl border border-[#E6DFFF] bg-white px-3 text-sm text-[#17152C] focus:border-[#9670E8] focus:outline-none"
                >
                  {TICKET_PRIORITIES.map((priority) => (
                    <option key={priority} value={priority}>
                      {priority}
                    </option>
                  ))}
                </select>
                <Button
                  variant="primary"
                  size="sm"
                  loading={priorityUpdating}
                  disabled={priorityUpdating || !canSetPriority}
                  onClick={() => void handlePriorityChange()}
                >
                  Change Priority
                </Button>
                {!canSetPriority && (
                  <p className="text-xs text-[#787392]">
                    Priority changes are restricted to agency managers.
                  </p>
                )}
              </div>

              <form onSubmit={handleAssign} className="space-y-2">
                <Input
                  label="Assignee User ID (UUID)"
                  value={newAssigneeId ?? ''}
                  onChange={(event) => setNewAssigneeId(event.target.value)}
                  placeholder="Leave empty to unassign"
                  disabled={assignUpdating || !canAssign}
                />
                <Button
                  type="submit"
                  variant="outline"
                  size="sm"
                  loading={assignUpdating}
                  disabled={assignUpdating || !canAssign}
                >
                  Set Assignee
                </Button>
                {!canAssign && (
                  <p className="text-xs text-[#787392]">
                    Assignment is restricted to agency managers.
                  </p>
                )}
              </form>
            </CardContent>
          </Card>

          {isClient && (
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <ShieldAlert className="h-4 w-4 text-[#9670E8]" />
                  Client Access
                </CardTitle>
                <CardDescription>
                  Internal notes and agency staff details are hidden from client
                  accounts.
                </CardDescription>
              </CardHeader>
            </Card>
          )}
        </div>
      </div>

      <div className="text-xs text-[#787392]">
        Workflow permissions, tenant isolation, optimistic concurrency, and note
        privacy are enforced by the backend. Client roles never receive internal
        notes or agency staff contact details.
      </div>

      <EditTicketModal
        open={editOpen}
        ticket={ticket}
        onClose={() => setEditOpen(false)}
        onUpdated={(updated) => {
          setTicket(updated);
          setTimelineTick((value) => value + 1);
        }}
      />
    </div>
  );
}
