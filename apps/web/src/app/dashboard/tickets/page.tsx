'use client';

import * as React from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import {
  ArrowRight,
  Calendar,
  FolderKanban,
  MessageSquare,
  Paperclip,
  Plus,
  Search,
  SquareKanban,
  Ticket as TicketIcon,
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
  Modal,
  PageHeader,
} from '@/components/ui';
import type {
  OrganizationSummaryDto,
  ProjectDto,
  TicketDto,
  TicketPriority,
  TicketStatus,
  TicketType,
} from '@/lib/api';

const TICKET_STATUSES: TicketStatus[] = [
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

export default function TicketsPage() {
  const router = useRouter();
  const { memberships, hasAnyRole } = useAuth();
  const canCreateTicket = hasAnyRole([
    'SUPER_ADMIN',
    'ADMIN',
    'PROJECT_MANAGER',
    'CLIENT_ADMIN',
    'CLIENT_MEMBER',
  ]);
  const canCreateProject = hasAnyRole([
    'SUPER_ADMIN',
    'ADMIN',
    'PROJECT_MANAGER',
    'CLIENT_ADMIN',
  ]);
  const canAutoRunPipeline = hasAnyRole([
    'SUPER_ADMIN',
    'ADMIN',
    'PROJECT_MANAGER',
  ]);
  const isAgencyAdmin = hasAnyRole(['SUPER_ADMIN', 'ADMIN']);

  const [tickets, setTickets] = React.useState<TicketDto[]>([]);
  const [projects, setProjects] = React.useState<ProjectDto[]>([]);
  const [organizations, setOrganizations] = React.useState<OrganizationSummaryDto[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  const [search, setSearch] = React.useState('');
  const [projectFilter, setProjectFilter] = React.useState('');
  const [statusFilter, setStatusFilter] = React.useState('');
  const [priorityFilter, setPriorityFilter] = React.useState('');
  const [typeFilter, setTypeFilter] = React.useState('');
  const [reloadTick, setReloadTick] = React.useState(0);

  // Create Ticket Modal (and inline Quick Project Connect)
  const [createOpen, setCreateOpen] = React.useState(false);
  const [selectedProjectId, setSelectedProjectId] = React.useState('');
  const [connectNewProject, setConnectNewProject] = React.useState(false);
  const [newProjectOrgId, setNewProjectOrgId] = React.useState('');
  const [newProjectName, setNewProjectName] = React.useState('');
  const [newProjectRepoUrl, setNewProjectRepoUrl] = React.useState('');
  const [newProjectBranch, setNewProjectBranch] = React.useState('main');
  const [title, setTitle] = React.useState('');
  const [description, setDescription] = React.useState('');
  const [ticketType, setTicketType] = React.useState<TicketType>('FEATURE');
  const [priority, setPriority] = React.useState<TicketPriority>('MEDIUM');
  const [dueDate, setDueDate] = React.useState('');
  const [autoRunOnSubmit, setAutoRunOnSubmit] = React.useState(true);
  const [creating, setCreating] = React.useState(false);
  const [createError, setCreateError] = React.useState<string | null>(null);

  // Load authorized projects (and orgs for admins) for filter & ticket creation
  React.useEffect(() => {
    let cancelled = false;
    async function loadProjects() {
      try {
        const res = await fetch('/api/projects', { cache: 'no-store' });
        if (res.ok && !cancelled) {
          const data = (await res.json()) as ProjectDto[];
          if (!cancelled && Array.isArray(data)) {
            setProjects(data);
            const searchParams = new URLSearchParams(window.location.search);
            const linkedProjectId = searchParams.get('project_id');
            if (linkedProjectId) {
              setProjectFilter(linkedProjectId);
              setSelectedProjectId(linkedProjectId);
              if (searchParams.get('create') === '1') {
                setCreateOpen(true);
              }
            }
          }
        }
        if (isAgencyAdmin && !cancelled) {
          const orgRes = await fetch('/api/organizations', { cache: 'no-store' });
          if (orgRes.ok && !cancelled) {
            const orgData = (await orgRes.json()) as OrganizationSummaryDto[];
            if (!cancelled && Array.isArray(orgData)) {
              setOrganizations(orgData);
            }
          }
        }
      } catch {
        // Non-blocking for ticket listing
      }
    }
    void loadProjects();
    return () => {
      cancelled = true;
    };
  }, [isAgencyAdmin]);

  // Load tickets matching search and filters
  React.useEffect(() => {
    let cancelled = false;
    async function fetchTickets() {
      try {
        const params = new URLSearchParams();
        if (search.trim()) params.set('search', search.trim());
        if (projectFilter) params.set('project_id', projectFilter);
        if (statusFilter) params.set('status', statusFilter);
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
            body && !Array.isArray(body) ? body.detail : 'Unable to load tickets.';
          setError(detail ?? 'Unable to load tickets.');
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
  }, [search, projectFilter, statusFilter, priorityFilter, typeFilter, reloadTick]);

  const activeProjects = projects.filter((p) => p.status === 'active');

  const openCreateModal = () => {
    setCreateError(null);
    if (activeProjects.length === 0 && canCreateProject) {
      setConnectNewProject(true);
    } else {
      setConnectNewProject(false);
      if (!selectedProjectId && activeProjects.length > 0) {
        setSelectedProjectId(activeProjects[0].id);
      }
    }
    if (!newProjectOrgId) {
      const defaultOrg =
        organizations.find((o) => o.status === 'active')?.id ??
        memberships[0]?.organization_id ??
        '';
      setNewProjectOrgId(defaultOrg);
    }
    setCreateOpen(true);
  };

  const handleCreateTicket = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (creating) return;
    setCreateError(null);

    if (title.trim().length < 3) {
      setCreateError('Title must be at least 3 characters.');
      return;
    }
    if (description.trim().length < 5) {
      setCreateError('Description must be at least 5 characters.');
      return;
    }

    let targetProject = activeProjects.find((p) => p.id === selectedProjectId);

    if (connectNewProject) {
      const targetOrgId =
        newProjectOrgId ||
        organizations.find((o) => o.status === 'active')?.id ||
        memberships[0]?.organization_id ||
        '';
      if (!targetOrgId) {
        setCreateError('Select an active organization for the new project.');
        return;
      }
      if (newProjectName.trim().length < 2) {
        setCreateError('New project name must be at least 2 characters.');
        return;
      }
      setCreating(true);
      try {
        const projPayload: Record<string, unknown> = {
          name: newProjectName.trim(),
          repository_provider: 'github',
          default_branch: newProjectBranch.trim() || 'main',
          technology_stack: [],
        };
        if (newProjectRepoUrl.trim()) {
          projPayload.repository_url = newProjectRepoUrl.trim();
        }
        const projRes = await fetch(`/api/organizations/${targetOrgId}/projects`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(projPayload),
        });
        const projBody = (await projRes.json().catch(() => null)) as
          | ProjectDto
          | { detail?: string }
          | null;
        if (!projRes.ok || !projBody || !('id' in projBody)) {
          setCreateError(
            (projBody && 'detail' in projBody ? projBody.detail : null) ??
              'Failed to create and connect project.'
          );
          return;
        }
        targetProject = projBody;
        setProjects((prev) => [projBody, ...prev]);
        setSelectedProjectId(projBody.id);
        setConnectNewProject(false);
        setNewProjectName('');
        setNewProjectRepoUrl('');
        setNewProjectBranch('main');
      } catch {
        setCreateError('Unable to reach the project service.');
        setCreating(false);
        return;
      }
    } else if (!targetProject) {
      setCreateError('Please select or connect an active project.');
      return;
    } else {
      setCreating(true);
    }

    try {
      const payload: Record<string, unknown> = {
        project_id: targetProject.id,
        title: title.trim(),
        description: description.trim(),
        ticket_type: ticketType,
        priority,
      };
      if (dueDate) {
        payload.due_date = new Date(`${dueDate}T23:59:59Z`).toISOString();
      }

      const res = await fetch(
        `/api/organizations/${targetProject.organization_id}/tickets`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        }
      );
      const body = (await res.json().catch(() => null)) as
        | TicketDto
        | { detail?: string }
        | null;

      if (!res.ok) {
        setCreateError(
          (body && 'detail' in body ? body.detail : null) ?? 'Failed to create ticket.'
        );
        return;
      }

      setCreateOpen(false);
      setTitle('');
      setDescription('');
      setTicketType('FEATURE');
      setPriority('MEDIUM');
      setDueDate('');
      setReloadTick((n) => n + 1);

      if (canAutoRunPipeline && autoRunOnSubmit && body && 'id' in body) {
        const runRes = await fetch(
          `/api/organizations/${encodeURIComponent(
            targetProject.organization_id
          )}/orchestration/tickets/${encodeURIComponent(body.id)}/run`,
          {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ auto_approve_plan: true }),
          }
        );
        if (runRes.ok) {
          router.push('/dashboard/orchestration');
          return;
        }
        const runErr = (await runRes.json().catch(() => null)) as { detail?: string } | null;
        setError(
          `Ticket created (${body.ticket_number}), but autonomous pipeline failed: ${
            runErr?.detail ?? 'see AI Pipeline for details.'
          }`
        );
      }
    } catch {
      setCreateError('Unable to reach the ticket service.');
    } finally {
      setCreating(false);
    }
  };

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Engineering Intake"
        title="Tickets"
        description="Submit, triage, assign, and track feature requests, bug reports, and maintenance work across authorized projects."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Link href="/dashboard/tickets/board">
              <Button variant="outline" leftIcon={<SquareKanban className="h-4 w-4" />}>
                Board View
              </Button>
            </Link>
            {canCreateTicket ? (
              <Button
                variant="primary"
                leftIcon={<Plus className="h-4 w-4" />}
                onClick={openCreateModal}
              >
                Create Ticket
              </Button>
            ) : undefined}
          </div>
        }
      />

      {/* Search & Filters */}
      <Card className="p-4">
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-5">
          <Input
            placeholder="Search number, title, or details..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            leftIcon={<Search className="h-4 w-4" />}
            aria-label="Search tickets"
          />

          <select
            aria-label="Filter by project"
            value={projectFilter}
            onChange={(e) => setProjectFilter(e.target.value)}
            className="h-10 w-full rounded-xl border border-[#E6DFFF] bg-white px-3 text-sm text-[#17152C] focus:border-[#9670E8] focus:outline-none"
          >
            <option value="">All Authorized Projects</option>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                [{p.project_key}] {p.name}
              </option>
            ))}
          </select>

          <select
            aria-label="Filter by status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="h-10 w-full rounded-xl border border-[#E6DFFF] bg-white px-3 text-sm text-[#17152C] focus:border-[#9670E8] focus:outline-none"
          >
            <option value="">All Statuses</option>
            {TICKET_STATUSES.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>

          <select
            aria-label="Filter by priority"
            value={priorityFilter}
            onChange={(e) => setPriorityFilter(e.target.value)}
            className="h-10 w-full rounded-xl border border-[#E6DFFF] bg-white px-3 text-sm text-[#17152C] focus:border-[#9670E8] focus:outline-none"
          >
            <option value="">All Priorities</option>
            {TICKET_PRIORITIES.map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
          </select>

          <select
            aria-label="Filter by ticket type"
            value={typeFilter}
            onChange={(e) => setTypeFilter(e.target.value)}
            className="h-10 w-full rounded-xl border border-[#E6DFFF] bg-white px-3 text-sm text-[#17152C] focus:border-[#9670E8] focus:outline-none"
          >
            <option value="">All Types</option>
            {TICKET_TYPES.map((t) => (
              <option key={t} value={t}>
                {t}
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
        <LoadingState label="Loading tickets..." />
      ) : tickets.length === 0 ? (
        <EmptyState
          icon={<TicketIcon className="h-5 w-5" />}
          title="No tickets found"
          description="Submit a new ticket for an active project or clear your active search and filters."
          action={
            canCreateTicket ? (
              <Button
                variant="primary"
                leftIcon={<Plus className="h-4 w-4" />}
                onClick={openCreateModal}
              >
                Create Ticket
              </Button>
            ) : undefined
          }
        />
      ) : (
        <Card className="overflow-hidden">
          <div className="divide-y divide-[#E6DFFF]">
            {tickets.map((ticket) => (
              <div
                key={ticket.id}
                className="flex flex-col gap-4 p-5 hover:bg-[#FAF9FF]/70 transition-colors lg:flex-row lg:items-center lg:justify-between"
              >
                <div className="min-w-0 space-y-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-xs font-bold text-[#9670E8]">
                      {ticket.ticket_number}
                    </span>
                    <Badge variant={statusVariant(ticket.status)} dot>
                      {ticket.status}
                    </Badge>
                    <Badge variant={priorityVariant(ticket.priority)}>
                      {ticket.priority}
                    </Badge>
                    <Badge variant="neutral">{ticket.ticket_type}</Badge>
                  </div>

                  <Link
                    href={`/dashboard/tickets/${ticket.id}`}
                    className="block font-[family-name:var(--font-manrope)] text-base font-bold text-[#17152C] hover:text-[#9670E8] truncate"
                  >
                    {ticket.title}
                  </Link>

                  <div className="flex flex-wrap items-center gap-4 text-xs text-[#787392]">
                    <span className="inline-flex items-center gap-1.5">
                      <FolderKanban className="h-3.5 w-3.5 text-[#9670E8]" />
                      {ticket.project_name ?? ticket.project_id}
                      {ticket.organization_name ? ` • ${ticket.organization_name}` : ''}
                    </span>
                    <span className="inline-flex items-center gap-1.5">
                      <UserCheck className="h-3.5 w-3.5 text-[#9670E8]" />
                      {ticket.assignee_name ?? 'Unassigned'}
                    </span>
                    <span className="inline-flex items-center gap-1">
                      <MessageSquare className="h-3.5 w-3.5" />
                      {ticket.comment_count}
                    </span>
                    <span className="inline-flex items-center gap-1">
                      <Paperclip className="h-3.5 w-3.5" />
                      {ticket.attachment_count}
                    </span>
                    {ticket.due_date && (
                      <span className="inline-flex items-center gap-1">
                        <Calendar className="h-3.5 w-3.5" />
                        Due {new Date(ticket.due_date).toLocaleDateString()}
                      </span>
                    )}
                  </div>
                </div>

                <Link href={`/dashboard/tickets/${ticket.id}`} className="shrink-0">
                  <Button
                    variant="outline"
                    size="sm"
                    rightIcon={<ArrowRight className="h-3.5 w-3.5" />}
                  >
                    Open Ticket
                  </Button>
                </Link>
              </div>
            ))}
          </div>
        </Card>
      )}

      {/* Create Ticket Modal */}
      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="Create Ticket"
        description="Submit a feature request, bug report, or maintenance task to an active project."
        className="max-w-xl"
        footer={
          <>
            <Button variant="ghost" onClick={() => setCreateOpen(false)}>
              Cancel
            </Button>
            <Button
              type="submit"
              form="create-ticket-form"
              variant="primary"
              loading={creating}
            >
              Submit Ticket
            </Button>
          </>
        }
      >
        <form id="create-ticket-form" onSubmit={handleCreateTicket} className="space-y-4">
          <div className="space-y-2">
            <div className="flex items-center justify-between gap-2">
              <label className="block text-xs font-semibold uppercase tracking-[0.06em] text-[#4C4866]">
                Project Connection
              </label>
              {canCreateProject && activeProjects.length > 0 && (
                <button
                  type="button"
                  onClick={() => setConnectNewProject((prev) => !prev)}
                  className="text-xs font-semibold text-[#9670E8] hover:text-[#8158DC] cursor-pointer"
                >
                  {connectNewProject
                    ? 'Select Existing Project'
                    : '+ Connect New Project'}
                </button>
              )}
            </div>

            {connectNewProject && canCreateProject ? (
              <div className="space-y-3 rounded-xl border border-[#C7AEFF]/70 bg-[#FAF9FF] p-3.5">
                <p className="text-xs text-[#4C4866]">
                  Create &amp; connect a project directly with this ticket.
                </p>
                {isAgencyAdmin && organizations.length > 0 && (
                  <div className="space-y-1">
                    <label className="block text-[11px] font-semibold uppercase tracking-[0.06em] text-[#4C4866]">
                      Organization
                    </label>
                    <select
                      value={newProjectOrgId}
                      onChange={(e) => setNewProjectOrgId(e.target.value)}
                      className="h-9 w-full rounded-xl border border-[#E6DFFF] bg-white px-3 text-sm text-[#17152C] focus:border-[#9670E8] focus:outline-none"
                      required
                    >
                      <option value="">Select organization...</option>
                      {organizations
                        .filter((o) => o.status === 'active')
                        .map((org) => (
                          <option key={org.id} value={org.id}>
                            {org.name}
                          </option>
                        ))}
                    </select>
                  </div>
                )}
                <Input
                  label="New Project Name"
                  placeholder="Customer Portal Web"
                  value={newProjectName}
                  onChange={(e) => setNewProjectName(e.target.value)}
                  required
                />
                <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
                  <div className="sm:col-span-2">
                    <Input
                      label="GitHub URL (Optional)"
                      placeholder="https://github.com/org/repo"
                      value={newProjectRepoUrl}
                      onChange={(e) => setNewProjectRepoUrl(e.target.value)}
                    />
                  </div>
                  <Input
                    label="Base Branch"
                    placeholder="main"
                    value={newProjectBranch}
                    onChange={(e) => setNewProjectBranch(e.target.value)}
                  />
                </div>
              </div>
            ) : activeProjects.length === 0 ? (
              <div className="rounded-xl border border-[#FDE68A] bg-[#FFFBEB] p-3 text-xs text-[#78350F]">
                No active projects are available yet. Ask an administrator or client
                admin to create a project before submitting a ticket.
              </div>
            ) : (
              <select
                value={selectedProjectId}
                onChange={(e) => setSelectedProjectId(e.target.value)}
                className="h-10 w-full rounded-xl border border-[#E6DFFF] bg-white px-3.5 text-sm text-[#17152C] focus:border-[#9670E8] focus:outline-none"
                required
              >
                <option value="">Select active project...</option>
                {activeProjects.map((p) => (
                  <option key={p.id} value={p.id}>
                    [{p.project_key}] {p.name}
                    {p.organization_name ? ` — ${p.organization_name}` : ''}
                  </option>
                ))}
              </select>
            )}
          </div>

          <Input
            label="Title"
            placeholder="Add SSO login callback validation"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            required
          />

          <div className="space-y-1.5">
            <label className="block text-xs font-semibold uppercase tracking-[0.06em] text-[#4C4866]">
              Detailed Description
            </label>
            <textarea
              rows={4}
              placeholder="Describe requirements, reproduction steps, and acceptance criteria..."
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className="w-full rounded-xl border border-[#E6DFFF] bg-white px-3.5 py-2.5 text-sm text-[#17152C] placeholder:text-[#787392]/75 focus:border-[#9670E8] focus:outline-none focus:ring-2 focus:ring-[#C7AEFF]/40"
              required
            />
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div className="space-y-1.5">
              <label className="block text-xs font-semibold uppercase tracking-[0.06em] text-[#4C4866]">
                Ticket Type
              </label>
              <select
                value={ticketType}
                onChange={(e) => setTicketType(e.target.value as TicketType)}
                className="h-10 w-full rounded-xl border border-[#E6DFFF] bg-white px-3 text-sm text-[#17152C] focus:border-[#9670E8] focus:outline-none"
              >
                {TICKET_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </select>
            </div>

            <div className="space-y-1.5">
              <label className="block text-xs font-semibold uppercase tracking-[0.06em] text-[#4C4866]">
                Priority
              </label>
              <select
                value={priority}
                onChange={(e) => setPriority(e.target.value as TicketPriority)}
                className="h-10 w-full rounded-xl border border-[#E6DFFF] bg-white px-3 text-sm text-[#17152C] focus:border-[#9670E8] focus:outline-none"
              >
                {TICKET_PRIORITIES.map((p) => (
                  <option key={p} value={p}>
                    {p}
                  </option>
                ))}
              </select>
            </div>

            <Input
              label="Due Date (Optional)"
              type="date"
              value={dueDate}
              onChange={(e) => setDueDate(e.target.value)}
            />
          </div>

          {canAutoRunPipeline && (
            <label className="flex items-center gap-2.5 rounded-xl border border-[#E6DFFF] bg-[#FAF9FF] px-3 py-2.5 text-xs text-[#17152C] cursor-pointer">
              <input
                type="checkbox"
                checked={autoRunOnSubmit}
                onChange={(e) => setAutoRunOnSubmit(e.target.checked)}
                className="h-4 w-4 rounded border-[#C7AEFF] accent-[#9670E8]"
              />
              <span>
                Automatically analyze, build, verify, and open a GitHub Pull Request with all 8 AI agents right after submit
              </span>
            </label>
          )}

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
