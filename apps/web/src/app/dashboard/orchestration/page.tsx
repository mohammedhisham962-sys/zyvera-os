'use client';

import * as React from 'react';
import Link from 'next/link';
import {
  Box,
  Check,
  CheckCircle2,
  Cloud,
  Code2,
  Database,
  Download,
  ExternalLink,
  FileCode2,
  FileText,
  GitBranch,
  PenTool,
  Play,
  Plus,
  RefreshCw,
  Search,
  Server,
  Shield,
  Sparkles,
  UserCheck,
} from 'lucide-react';
import { useAuth } from '@/components/auth/AuthContext';
import { Badge, Button, Card, LoadingState } from '@/components/ui';
import type {
  AuditLogDto,
  OrchestrationRunDetailDto,
  OrchestrationRunDto,
  ProjectDto,
  TicketDto,
} from '@/lib/api';

type StageState = 'completed' | 'in_progress' | 'pending' | 'waiting' | 'failed';

interface PipelineStageSpec {
  step: number;
  agentType: string;
  label: string;
  defaultSummary: string;
  roleDescription: string;
  icon: React.ComponentType<{ className?: string }>;
}

const PIPELINE_STAGES: PipelineStageSpec[] = [
  {
    step: 1,
    agentType: 'project_manager',
    label: 'Project Manager',
    defaultSummary: 'Analyzes requirements & creates task plan',
    roleDescription:
      'Triages client requirements, surfaces missing clarifications, and decomposes work into dependency-ordered subtasks.',
    icon: UserCheck,
  },
  {
    step: 2,
    agentType: 'ui_ux_designer',
    label: 'UI/UX Designer',
    defaultSummary: 'Creates wireframes & component specs',
    roleDescription:
      'Designs Soft Aurora layouts, interaction states, responsive breakpoints, and accessibility criteria.',
    icon: PenTool,
  },
  {
    step: 3,
    agentType: 'frontend_developer',
    label: 'Frontend Developer',
    defaultSummary: 'Implements UI components & routes',
    roleDescription:
      'Builds React and Next.js App Router views, BFF integrations, loading/error states, and frontend unit checks.',
    icon: Code2,
  },
  {
    step: 4,
    agentType: 'backend_developer',
    label: 'Backend Developer',
    defaultSummary: 'Builds API endpoints & domain logic',
    roleDescription:
      'Implements FastAPI services, Pydantic validation schemas, tenant authorization, and workflow transitions.',
    icon: Server,
  },
  {
    step: 5,
    agentType: 'database_engineer',
    label: 'Database Engineer',
    defaultSummary: 'Designs schema & Alembic migrations',
    roleDescription:
      'Maintains SQLAlchemy 2.x models, non-destructive PostgreSQL migrations, indexes, constraints, and RLS alignment.',
    icon: Database,
  },
  {
    step: 6,
    agentType: 'qa_engineer',
    label: 'QA Engineer',
    defaultSummary: 'Tests implementation & acceptance rules',
    roleDescription:
      'Executes sandboxed test suites against acceptance criteria and routes failing builds back for targeted rework.',
    icon: Search,
  },
  {
    step: 7,
    agentType: 'security_engineer',
    label: 'Security Engineer',
    defaultSummary: 'Audits vulnerabilities & tenant isolation',
    roleDescription:
      'Scans workspace diffs for secret leakage, injection vectors, RBAC gaps, and tenant boundary regressions.',
    icon: Shield,
  },
  {
    step: 8,
    agentType: 'devops_engineer',
    label: 'DevOps Engineer',
    defaultSummary: 'Prepares branch, PR & release notes',
    roleDescription:
      'Validates build readiness, prepares Git branches and pull requests, and stages human-gated release packages.',
    icon: Cloud,
  },
];

function formatDuration(startIso?: string | null, endIso?: string | null): string {
  if (!startIso) return '—';
  const start = new Date(startIso).getTime();
  const end = endIso ? new Date(endIso).getTime() : Date.now();
  if (Number.isNaN(start) || Number.isNaN(end) || end < start) return '—';
  const totalSec = Math.max(1, Math.round((end - start) / 1000));
  if (totalSec < 60) return `${totalSec}s`;
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec % 60;
  if (mins < 60) return `${mins}m ${secs.toString().padStart(2, '0')}s`;
  const hrs = Math.floor(mins / 60);
  const remMins = mins % 60;
  return `${hrs}h ${remMins}m`;
}

function isClarificationStatus(status?: string | null): boolean {
  return status === 'needs_clarification' || status === 'awaiting_clarification';
}

function humanStatus(status: string): string {
  return status.replaceAll('_', ' ').replace(/\b\w/g, (ch) => ch.toUpperCase());
}

function triggerDownload(filename: string, content: string) {
  const blob = new Blob([content], { type: 'text/plain;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

function computeStageState(
  stage: PipelineStageSpec,
  detail: OrchestrationRunDetailDto | null
): {
  state: StageState;
  duration: string;
  summary: string;
} {
  if (!detail) {
    return {
      state: 'waiting',
      duration: '—',
      summary: stage.defaultSummary,
    };
  }

  const stageSubtasks = detail.subtasks.filter((s) => s.agent_type === stage.agentType);
  const stageAssignments = detail.assignments.filter((a) => a.agent_type === stage.agentType);
  const stageFailures = detail.failures.filter((f) => f.agent_type === stage.agentType);
  const stageEvents = detail.events.filter((e) => e.agent_type === stage.agentType);

  const firstTime =
    stageAssignments[0]?.assigned_at ?? stageEvents[0]?.occurred_at ?? null;
  const lastTime =
    stageAssignments[stageAssignments.length - 1]?.completed_at ??
    stageEvents[stageEvents.length - 1]?.occurred_at ??
    null;

  const hasCompletedAssignment = stageAssignments.some(
    (a) => a.status === 'completed' || a.status === 'awaiting_approval'
  );
  const hasRunningAssignment = stageAssignments.some((a) => a.status === 'running');
  const hasCompletedSubtask = stageSubtasks.some(
    (s) => s.status === 'completed' || s.status === 'awaiting_approval'
  );
  const awaitingClarification = isClarificationStatus(detail.status);

  const node = detail.current_node.toLowerCase();
  const matchesCurrentNode =
    (stage.agentType === 'project_manager' &&
      (node.includes('analyze') || node.includes('clarif') || node.includes('plan'))) ||
    (stage.agentType === 'ui_ux_designer' && node.includes('design')) ||
    ((stage.agentType === 'frontend_developer' ||
      stage.agentType === 'backend_developer' ||
      stage.agentType === 'database_engineer') &&
      (node.includes('implement') || node.includes('rework'))) ||
    (stage.agentType === 'qa_engineer' && node.includes('qa')) ||
    (stage.agentType === 'security_engineer' && node.includes('security')) ||
    (stage.agentType === 'devops_engineer' &&
      (node.includes('devops') || node.includes('approval')));

  let state: StageState = 'waiting';
  if (detail.status === 'failed' && (matchesCurrentNode || stageFailures.length > 0)) {
    state = 'failed';
  } else if (hasRunningAssignment || (matchesCurrentNode && detail.status === 'running')) {
    state = 'in_progress';
  } else if (
    hasCompletedAssignment ||
    hasCompletedSubtask ||
    stageEvents.some((e) => e.event_type.includes('completed'))
  ) {
    state = 'completed';
  } else if (
    stage.agentType === 'project_manager' &&
    awaitingClarification
  ) {
    state = 'in_progress';
  } else if (stageSubtasks.length > 0 || awaitingClarification) {
    state = awaitingClarification ? 'waiting' : 'pending';
  } else if (detail.status === 'completed' || detail.status === 'awaiting_approval') {
    state = stageAssignments.length > 0 ? 'completed' : 'waiting';
  }

  const summary =
    stageSubtasks[0]?.title ??
    stage.defaultSummary;

  return {
    state,
    duration: firstTime ? formatDuration(firstTime, lastTime) : '—',
    summary,
  };
}

const STAGE_STYLE: Record<
  StageState,
  {
    pillBg: string;
    pillText: string;
    label: string;
    cardBorder: string;
    iconBg: string;
    iconText: string;
    dotBg: string;
  }
> = {
  completed: {
    pillBg: 'bg-[#ECFDF5]',
    pillText: 'text-[#059669]',
    label: 'COMPLETED',
    cardBorder: 'border-[#E6DFFF] bg-white/95',
    iconBg: 'bg-[#ECFDF5] border-[#A7F3D0]',
    iconText: 'text-[#059669]',
    dotBg: 'bg-[#10B981]',
  },
  in_progress: {
    pillBg: 'bg-[#EDE6FF]',
    pillText: 'text-[#7C3AED]',
    label: 'IN PROGRESS',
    cardBorder:
      'border-[#9670E8] bg-gradient-to-b from-white via-[#FAF9FF] to-[#EDE6FF]/55 shadow-[0_12px_32px_-8px_rgba(150,112,232,0.38)] ring-2 ring-[#C7AEFF]/50',
    iconBg: 'bg-[#EDE6FF] border-[#9670E8]/60',
    iconText: 'text-[#7C3AED]',
    dotBg: 'bg-[#9670E8]',
  },
  pending: {
    pillBg: 'bg-[#FFFBEB]',
    pillText: 'text-[#D97706]',
    label: 'PENDING',
    cardBorder: 'border-[#E6DFFF] bg-white/90',
    iconBg: 'bg-[#FFFBEB] border-[#FDE68A]',
    iconText: 'text-[#D97706]',
    dotBg: 'bg-[#F59E0B]',
  },
  waiting: {
    pillBg: 'bg-[#F1F5F9]',
    pillText: 'text-[#64748B]',
    label: 'WAITING',
    cardBorder: 'border-[#E6DFFF]/80 bg-white/80',
    iconBg: 'bg-[#F8FAFC] border-[#E2E8F0]',
    iconText: 'text-[#64748B]',
    dotBg: 'bg-[#94A3B8]',
  },
  failed: {
    pillBg: 'bg-[#FEF2F2]',
    pillText: 'text-[#DC2626]',
    label: 'FAILED',
    cardBorder: 'border-[#FCA5A5] bg-[#FEF2F2]/40',
    iconBg: 'bg-[#FEF2F2] border-[#FECACA]',
    iconText: 'text-[#DC2626]',
    dotBg: 'bg-[#EF4444]',
  },
};

export default function AIPipelinePage() {
  const { hasAnyRole } = useAuth();
  const isAdmin = hasAnyRole(['SUPER_ADMIN', 'ADMIN']);
  const canStartRun = hasAnyRole(['SUPER_ADMIN', 'ADMIN', 'PROJECT_MANAGER']);

  const [runs, setRuns] = React.useState<OrchestrationRunDto[]>([]);
  const [tickets, setTickets] = React.useState<TicketDto[]>([]);
  const [projects, setProjects] = React.useState<ProjectDto[]>([]);
  const [selectedDetail, setSelectedDetail] =
    React.useState<OrchestrationRunDetailDto | null>(null);
  const [selectedStageType, setSelectedStageType] = React.useState<string>('project_manager');
  const [auditLogs, setAuditLogs] = React.useState<AuditLogDto[]>([]);
  const [engineStatus, setEngineStatus] = React.useState<{
    engine_mode: string;
    native_langgraph_available: boolean;
    detail?: string | null;
  } | null>(null);
  const [launchTicketId, setLaunchTicketId] = React.useState('');
  const [launching, setLaunching] = React.useState(false);
  const [clarificationAnswer, setClarificationAnswer] = React.useState('');
  const [resuming, setResuming] = React.useState(false);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);
  const [reloadTick, setReloadTick] = React.useState(0);

  React.useEffect(() => {
    let cancelled = false;
    async function loadPipelineData() {
      try {
        const [runsRes, statusRes, ticketsRes, projectsRes, auditRes] =
          await Promise.all([
            fetch('/api/orchestration/runs', { cache: 'no-store' }),
            fetch('/api/orchestration/engine-status', { cache: 'no-store' }),
            fetch('/api/tickets', { cache: 'no-store' }),
            fetch('/api/projects', { cache: 'no-store' }),
            isAdmin
              ? fetch('/api/monitoring/audit-logs?limit=15', { cache: 'no-store' })
              : Promise.resolve(null),
          ]);
        if (cancelled) return;

        const runsBody = (await runsRes.json().catch(() => [])) as OrchestrationRunDto[];
        const statusBody = (await statusRes.json().catch(() => null)) as typeof engineStatus;
        const ticketsBody = (await ticketsRes.json().catch(() => [])) as TicketDto[];
        const projectsBody = (await projectsRes.json().catch(() => [])) as ProjectDto[];

        if (Array.isArray(ticketsBody)) {
          setTickets(ticketsBody);
          if (ticketsBody.length > 0) {
            setLaunchTicketId((prev) => prev || ticketsBody[0].id);
          }
        }
        if (Array.isArray(projectsBody)) {
          setProjects(projectsBody);
        }
        if (statusBody) setEngineStatus(statusBody);
        if (auditRes && auditRes.ok) {
          const audits = (await auditRes.json().catch(() => [])) as AuditLogDto[];
          if (Array.isArray(audits)) setAuditLogs(audits);
        }

        if (Array.isArray(runsBody)) {
          setRuns(runsBody);
          if (runsBody.length > 0) {
            const firstRun = runsBody[0];
            const detailRes = await fetch(
              `/api/organizations/${encodeURIComponent(
                firstRun.organization_id
              )}/orchestration/runs/${encodeURIComponent(firstRun.id)}`,
              { cache: 'no-store' }
            );
            if (!cancelled && detailRes.ok) {
              const detail = (await detailRes.json()) as OrchestrationRunDetailDto;
              setSelectedDetail(detail);
              const activeOrLatest =
                PIPELINE_STAGES.find(
                  (stage) => computeStageState(stage, detail).state === 'in_progress'
                ) ??
                [...PIPELINE_STAGES]
                  .reverse()
                  .find(
                    (stage) => computeStageState(stage, detail).state === 'completed'
                  ) ??
                PIPELINE_STAGES[0];
              setSelectedStageType(activeOrLatest.agentType);
            }
          } else {
            setSelectedDetail(null);
          }
        }
        setError(null);
      } catch {
        if (!cancelled) setError('Unable to load orchestration pipeline data.');
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    void loadPipelineData();
    return () => {
      cancelled = true;
    };
  }, [isAdmin, reloadTick]);

  const handleSelectRun = async (runId: string) => {
    const target = runs.find((r) => r.id === runId);
    if (!target) return;
    setError(null);
    const res = await fetch(
      `/api/organizations/${encodeURIComponent(
        target.organization_id
      )}/orchestration/runs/${encodeURIComponent(target.id)}`,
      { cache: 'no-store' }
    );
    if (res.ok) {
      const detail = (await res.json()) as OrchestrationRunDetailDto;
      setSelectedDetail(detail);
      const focusStage =
        PIPELINE_STAGES.find(
          (stage) => computeStageState(stage, detail).state === 'in_progress'
        ) ??
        [...PIPELINE_STAGES]
          .reverse()
          .find((stage) => computeStageState(stage, detail).state === 'completed') ??
        PIPELINE_STAGES[0];
      setSelectedStageType(focusStage.agentType);
    }
  };

  const handleTriggerRun = async () => {
    const ticket = tickets.find((t) => t.id === launchTicketId);
    if (!ticket) {
      setError('Select a ticket first to start an 8-agent pipeline run.');
      return;
    }
    setError(null);
    setLaunching(true);
    try {
      const res = await fetch(
        `/api/organizations/${encodeURIComponent(
          ticket.organization_id
        )}/orchestration/tickets/${encodeURIComponent(ticket.id)}/run`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ auto_approve_plan: true }),
        }
      );
      const body = (await res.json().catch(() => null)) as
        | OrchestrationRunDetailDto
        | { detail?: string }
        | null;
      if (!res.ok) {
        setError(
          (body && 'detail' in body ? body.detail : null) ??
            'Failed to start AI pipeline run.'
        );
        return;
      }
      setSelectedDetail(body as OrchestrationRunDetailDto);
      setReloadTick((n) => n + 1);
    } catch {
      setError('Unable to reach orchestration endpoint.');
    } finally {
      setLaunching(false);
    }
  };

  const resumeWithAnswer = async (answerText: string) => {
    if (!selectedDetail || answerText.trim().length < 2) return;
    setError(null);
    setResuming(true);
    try {
      const res = await fetch(
        `/api/organizations/${encodeURIComponent(
          selectedDetail.organization_id
        )}/orchestration/runs/${encodeURIComponent(selectedDetail.id)}/resume`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            clarification_answer: answerText.trim(),
          }),
        }
      );
      const body = (await res.json().catch(() => null)) as
        | OrchestrationRunDetailDto
        | { detail?: string }
        | null;
      if (!res.ok) {
        setError(
          (body && 'detail' in body ? body.detail : null) ??
            'Failed to resume pipeline.'
        );
        return;
      }
      setSelectedDetail(body as OrchestrationRunDetailDto);
      setClarificationAnswer('');
      setReloadTick((n) => n + 1);
    } finally {
      setResuming(false);
    }
  };

  const handleResumeClarification = async (event: React.FormEvent) => {
    event.preventDefault();
    await resumeWithAnswer(clarificationAnswer);
  };

  const handleAutoResolveAndRun = async () => {
    await resumeWithAnswer(
      'Proceed autonomously with sensible defaults based on the repository files and ticket request. Apply changes cleanly across all matching files and prepare a Pull Request.'
    );
  };

  if (loading) {
    return <LoadingState label="Loading 8-Agent Pipeline..." />;
  }

  // Real computed pipeline metrics from selected run & DB history
  const stageEvaluations = PIPELINE_STAGES.map((stage) => ({
    spec: stage,
    ...computeStageState(stage, selectedDetail),
  }));

  const completedStagesCount = stageEvaluations.filter(
    (s) => s.state === 'completed'
  ).length;
  const activeStage =
    stageEvaluations.find((s) => s.state === 'in_progress') ??
    [...stageEvaluations].reverse().find((s) => s.state === 'completed') ??
    stageEvaluations[0];

  const pipelinePercent = selectedDetail
    ? Math.round((completedStagesCount / 8) * 100)
    : 0;

  const totalTasks = selectedDetail?.subtasks.length ?? 0;
  const completedTasks =
    selectedDetail?.subtasks.filter(
      (s) => s.status === 'completed' || s.status === 'awaiting_approval'
    ).length ?? 0;
  const tasksPercent =
    totalTasks > 0 ? Math.round((completedTasks / totalTasks) * 100) : 0;

  const successfulRuns = runs.filter(
    (r) => r.status === 'completed' || r.status === 'awaiting_approval'
  ).length;
  const passRate =
    runs.length > 0 ? `${Math.round((successfulRuns / runs.length) * 100)}%` : '—';

  const currentTicket = selectedDetail
    ? tickets.find((t) => t.id === selectedDetail.ticket_id) ?? null
    : tickets.find((t) => t.id === launchTicketId) ?? null;
  const currentProject = currentTicket
    ? projects.find((p) => p.id === currentTicket.project_id) ?? null
    : null;

  const selectedStageSpec =
    PIPELINE_STAGES.find((s) => s.agentType === selectedStageType) ?? PIPELINE_STAGES[0];
  const selectedStageEval =
    stageEvaluations.find((s) => s.spec.agentType === selectedStageSpec.agentType) ??
    stageEvaluations[0];
  const SelectedIcon = selectedStageSpec.icon;

  const selectedAgentSubtasks = (selectedDetail?.subtasks ?? []).filter(
    (s) => s.agent_type === selectedStageSpec.agentType
  );
  const selectedAgentCompletedCount = selectedAgentSubtasks.filter(
    (s) => s.status === 'completed' || s.status === 'awaiting_approval'
  ).length;
  const selectedAgentProgress =
    selectedAgentSubtasks.length > 0
      ? Math.round((selectedAgentCompletedCount / selectedAgentSubtasks.length) * 100)
      : selectedStageEval.state === 'completed'
        ? 100
        : 0;

  // Build real chronological feed from events + failures + checkpoints
  const activityFeed = selectedDetail
    ? [
        ...selectedDetail.events.map((ev) => ({
          id: ev.id,
          time: new Date(ev.occurred_at).toLocaleTimeString(),
          sortAt: new Date(ev.occurred_at).getTime(),
          status: ev.event_type.includes('failed')
            ? ('failed' as const)
            : ev.event_type.includes('completed')
              ? ('completed' as const)
              : ('active' as const),
          actor:
            PIPELINE_STAGES.find((s) => s.agentType === ev.agent_type)?.label ??
            ev.agent_type,
          message: ev.event_type.replaceAll('_', ' '),
        })),
        ...selectedDetail.failures.map((f) => ({
          id: f.id,
          time: new Date(f.failed_at).toLocaleTimeString(),
          sortAt: new Date(f.failed_at).getTime(),
          status: 'failed' as const,
          actor:
            PIPELINE_STAGES.find((s) => s.agentType === f.agent_type)?.label ??
            f.agent_type,
          message: f.error_message ?? f.error_type,
        })),
      ]
        .sort((a, b) => b.sortAt - a.sortAt)
        .slice(0, 8)
    : [];

  // Real generated artifacts & workspace files
  const artifactRows: Array<{
    id: string;
    name: string;
    meta: string;
    timestamp: string;
    kind: 'plan' | 'diff' | 'test' | 'file';
    content?: string;
    href?: string;
  }> = [];

  if (selectedDetail) {
    if (selectedDetail.plan_summary) {
      const planMarkdown = `# Zyvera OS Execution Plan\n\nTicket ID: ${selectedDetail.ticket_id}\nThread ID: ${selectedDetail.thread_id}\n\n## Summary\n${selectedDetail.plan_summary}\n\n## Subtasks\n${selectedDetail.subtasks
        .map(
          (st) =>
            `${st.sequence_order}. [${st.status.toUpperCase()}] (${st.agent_type}) ${st.title}`
        )
        .join('\n')}\n`;
      artifactRows.push({
        id: 'plan-md',
        name: 'requirements-plan.md',
        meta: `${(planMarkdown.length / 1024).toFixed(1)} KB`,
        timestamp: new Date(selectedDetail.created_at).toLocaleTimeString(),
        kind: 'plan',
        content: planMarkdown,
      });
    }
    if (selectedDetail.workspace) {
      for (const file of selectedDetail.workspace.changed_files) {
        artifactRows.push({
          id: `file-${file}`,
          name: file,
          meta: selectedDetail.workspace.branch_name,
          timestamp: new Date(selectedDetail.updated_at).toLocaleTimeString(),
          kind: 'file',
          href: selectedDetail.workspace.pr_url ?? undefined,
        });
      }
      if (selectedDetail.workspace.diff_summary) {
        artifactRows.push({
          id: 'diff-summary',
          name: 'workspace-diff.patch',
          meta: `${(selectedDetail.workspace.diff_summary.length / 1024).toFixed(1)} KB`,
          timestamp: new Date(selectedDetail.updated_at).toLocaleTimeString(),
          kind: 'diff',
          content: selectedDetail.workspace.diff_summary,
        });
      }
      if (selectedDetail.workspace.test_output) {
        artifactRows.push({
          id: 'qa-report',
          name: 'qa-verification-report.txt',
          meta: `${(selectedDetail.workspace.test_output.length / 1024).toFixed(1)} KB`,
          timestamp: new Date(selectedDetail.updated_at).toLocaleTimeString(),
          kind: 'test',
          content: selectedDetail.workspace.test_output,
        });
      }
    }
  }

  return (
    <div className="space-y-6">
      {/* Header Bar */}
      <div className="flex flex-col gap-4 xl:flex-row xl:items-center xl:justify-between">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="font-[family-name:var(--font-manrope)] text-2xl sm:text-3xl font-bold tracking-tight text-[#17152C]">
              8 Agent Pipeline
            </h1>
            <Sparkles className="h-5 w-5 text-[#9670E8]" />
          </div>
          <p className="mt-1 text-sm text-[#4C4866]">
            Autonomous AI Software Development Pipeline — backed by live PostgreSQL checkpoints
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {runs.length > 0 && (
            <select
              aria-label="Select orchestration run"
              value={selectedDetail?.id ?? ''}
              onChange={(e) => void handleSelectRun(e.target.value)}
              className="h-10 rounded-xl border border-[#E6DFFF] bg-white px-3 text-xs font-medium text-[#17152C] focus:border-[#9670E8] focus:outline-none"
            >
              {runs.map((r) => {
                const tk = tickets.find((t) => t.id === r.ticket_id);
                return (
                  <option key={r.id} value={r.id}>
                    {tk ? `${tk.ticket_number} — ${tk.title}` : r.thread_id.slice(-14)} ({r.status})
                  </option>
                );
              })}
            </select>
          )}

          {canStartRun && tickets.length > 0 && (
            <div className="flex items-center gap-2">
              <select
                aria-label="Select ticket to run"
                value={launchTicketId}
                onChange={(e) => setLaunchTicketId(e.target.value)}
                className="h-10 rounded-xl border border-[#E6DFFF] bg-white px-3 text-xs text-[#17152C] focus:border-[#9670E8] focus:outline-none"
              >
                {tickets.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.ticket_number}: {t.title}
                  </option>
                ))}
              </select>
              <Button
                variant="secondary"
                size="sm"
                loading={launching}
                onClick={() => void handleTriggerRun()}
                leftIcon={<Play className="h-3.5 w-3.5" />}
              >
                Run Pipeline
              </Button>
            </div>
          )}

          <Button
            variant="outline"
            size="sm"
            onClick={() => setReloadTick((n) => n + 1)}
            leftIcon={<RefreshCw className="h-3.5 w-3.5" />}
          >
            Refresh
          </Button>

          <Link href="/dashboard/tickets?create=1">
            <Button variant="primary" size="sm" leftIcon={<Plus className="h-3.5 w-3.5" />}>
              New Ticket
            </Button>
          </Link>
        </div>
      </div>

      {engineStatus && !engineStatus.native_langgraph_available && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-[#E6DFFF] bg-white/90 px-4 py-2.5 text-xs text-[#4C4866]">
          <span>
            <strong className="text-[#17152C]">Runtime Mode:</strong>{' '}
            {engineStatus.engine_mode} (Native `langgraph` binary dependency blocked by host policy; PostgreSQL checkpoint persistence active).
          </span>
          <Badge variant="lavender" dot>
            {runs.length} Stored Run{runs.length === 1 ? '' : 's'}
          </Badge>
        </div>
      )}

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-sm font-medium text-[#B91C1C]"
        >
          {error}
        </div>
      )}

      {selectedDetail?.status === 'failed' &&
        (selectedDetail.error_message || selectedDetail.failures.length > 0) && (
          <div
            role="alert"
            className="rounded-2xl border border-[#FECACA] bg-[#FEF2F2] p-4 text-sm text-[#991B1B]"
          >
            <p className="font-semibold">
              Pipeline Run Failed at Stage: {selectedDetail.current_node}
            </p>
            <p className="mt-1 text-xs">
              {selectedDetail.error_message ??
                selectedDetail.failures[selectedDetail.failures.length - 1]
                  ?.error_message ??
                'Agent execution encountered an unexpected error.'}
            </p>
          </div>
        )}

      {selectedDetail && isClarificationStatus(selectedDetail.status) && (
        <Card className="border-[#FDE68A] bg-[#FFFBEB] p-5">
          <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
            <div className="space-y-1">
              <div className="flex items-center gap-2">
                <Badge variant="warning" dot>
                  Paused at Checkpoint
                </Badge>
                <span className="text-xs font-semibold uppercase tracking-[0.06em] text-[#92400E]">
                  Project Manager Needs Clarification
                </span>
              </div>
              <p className="text-sm font-medium text-[#78350F]">
                {selectedDetail.clarification_question ??
                  'Provide additional details about the target repository, UI expectations, or acceptance criteria to continue the 8-agent pipeline.'}
              </p>
            </div>
            <form
              onSubmit={handleResumeClarification}
              className="flex w-full flex-col gap-2 sm:flex-row lg:w-auto lg:min-w-[440px]"
            >
              <input
                type="text"
                value={clarificationAnswer}
                onChange={(e) => setClarificationAnswer(e.target.value)}
                placeholder="Answer clarification question to resume..."
                className="h-10 flex-1 rounded-xl border border-[#FCD34D] bg-white px-3 text-xs text-[#17152C] focus:border-[#D97706] focus:outline-none"
              />
              <Button
                type="submit"
                size="sm"
                variant="primary"
                loading={resuming}
                disabled={resuming || clarificationAnswer.trim().length < 2}
              >
                Resume Pipeline
              </Button>
              <Button
                type="button"
                size="sm"
                variant="secondary"
                loading={resuming}
                disabled={resuming}
                onClick={() => void handleAutoResolveAndRun()}
              >
                Auto-Resolve &amp; Run All
              </Button>
            </form>
          </div>
        </Card>
      )}

      {selectedDetail?.status === 'awaiting_approval' && (
        <Card className="border-[#A7F3D0] bg-[#ECFDF5] p-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="space-y-0.5">
              <p className="text-xs font-semibold uppercase tracking-[0.06em] text-[#065F46]">
                Deliverable Staged — Client Approval Required
              </p>
              <p className="text-xs text-[#047857]">
                All engineering, QA, security, and DevOps stages completed. Review the branch diff or approve deployment in Approvals.
              </p>
            </div>
            <Link href="/dashboard/approvals">
              <Button variant="primary" size="sm">
                Open Approvals
              </Button>
            </Link>
          </div>
        </Card>
      )}

      {/* Top 6 KPI Strip */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
        {/* 1. Pipeline Status */}
        <Card className="p-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-[#787392]">Pipeline Status</span>
            <Badge
              variant={
                selectedDetail?.status === 'completed' ||
                selectedDetail?.status === 'awaiting_approval'
                  ? 'success'
                  : selectedDetail?.status === 'failed'
                    ? 'danger'
                    : isClarificationStatus(selectedDetail?.status)
                      ? 'warning'
                      : selectedDetail
                        ? 'violet'
                        : 'neutral'
              }
            >
              {selectedDetail
                ? isClarificationStatus(selectedDetail.status)
                  ? 'CLARIFY'
                  : 'LIVE'
                : 'IDLE'}
            </Badge>
          </div>
          <p className="mt-2 font-[family-name:var(--font-manrope)] text-lg font-bold text-[#17152C]">
            {selectedDetail ? humanStatus(selectedDetail.status) : 'Awaiting Run'}
          </p>
          <p className="mt-0.5 text-xs font-medium text-[#4C4866]">
            {pipelinePercent}% Complete
          </p>
          <div className="mt-2.5 h-1.5 w-full overflow-hidden rounded-full bg-[#EDE6FF]">
            <div
              className="h-full rounded-full bg-gradient-to-r from-[#9670E8] to-[#7C3AED] transition-all duration-300"
              style={{ width: `${pipelinePercent}%` }}
            />
          </div>
          <p className="mt-2 text-[11px] text-[#787392]">
            {selectedDetail
              ? `Started: ${new Date(selectedDetail.created_at).toLocaleTimeString()}`
              : 'Create a ticket to begin'}
          </p>
        </Card>

        {/* 2. Current Stage */}
        <Card className="p-4">
          <span className="text-xs font-medium text-[#787392]">Current Stage</span>
          <div className="mt-2 flex items-center gap-2.5">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[#EDE6FF] text-[#7C3AED]">
              <activeStage.spec.icon className="h-4 w-4" />
            </div>
            <div className="min-w-0">
              <p className="truncate text-sm font-bold text-[#17152C]">
                {activeStage.spec.step}. {activeStage.spec.label}
              </p>
              <p className="truncate text-[11px] text-[#787392]">
                {selectedDetail
                  ? `Node: ${selectedDetail.current_node}`
                  : 'Waiting for ticket intake'}
              </p>
            </div>
          </div>
          <div className="mt-4 flex items-center justify-between gap-1">
            {stageEvaluations.map((s) => (
              <span
                key={s.spec.step}
                className={`flex h-5 w-5 items-center justify-center rounded-full text-[10px] font-bold ${
                  s.state === 'in_progress'
                    ? 'bg-[#7C3AED] text-white ring-2 ring-[#C7AEFF]'
                    : s.state === 'completed'
                      ? 'bg-[#9670E8] text-white'
                      : 'bg-[#EDE6FF] text-[#787392]'
                }`}
              >
                {s.spec.step}
              </span>
            ))}
          </div>
        </Card>

        {/* 3. Agents Engaged */}
        <Card className="p-4">
          <span className="text-xs font-medium text-[#787392]">Agents Engaged</span>
          <div className="mt-2 flex items-baseline justify-between">
            <p className="font-[family-name:var(--font-manrope)] text-2xl font-bold text-[#17152C]">
              {selectedDetail
                ? stageEvaluations.filter(
                    (s) => s.state === 'completed' || s.state === 'in_progress'
                  ).length
                : 0}{' '}
              <span className="text-sm font-normal text-[#787392]">/ 8</span>
            </p>
            <span className="text-xs font-semibold text-[#9670E8]">
              {pipelinePercent}%
            </span>
          </div>
          <svg viewBox="0 0 120 34" className="mt-2 h-9 w-full">
            <defs>
              <linearGradient id="sparkAurora1" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="#9670E8" stopOpacity="0.32" />
                <stop offset="100%" stopColor="#9670E8" stopOpacity="0" />
              </linearGradient>
            </defs>
            <path
              d="M0 28 C 20 26, 30 14, 50 18 C 70 22, 85 8, 120 6 L120 34 L0 34 Z"
              fill="url(#sparkAurora1)"
            />
            <path
              d="M0 28 C 20 26, 30 14, 50 18 C 70 22, 85 8, 120 6"
              fill="none"
              stroke="#9670E8"
              strokeWidth="2"
            />
          </svg>
        </Card>

        {/* 4. Tasks Completed */}
        <Card className="p-4">
          <span className="text-xs font-medium text-[#787392]">Tasks Completed</span>
          <div className="mt-2 flex items-baseline justify-between">
            <p className="font-[family-name:var(--font-manrope)] text-2xl font-bold text-[#17152C]">
              {completedTasks}{' '}
              <span className="text-sm font-normal text-[#787392]">/ {totalTasks}</span>
            </p>
            <span className="text-xs font-semibold text-[#17152C]">
              {tasksPercent}%
            </span>
          </div>
          <div className="mt-4 h-2 w-full overflow-hidden rounded-full bg-[#EDE6FF]">
            <div
              className="h-full rounded-full bg-gradient-to-r from-[#C7AEFF] to-[#9670E8] transition-all duration-300"
              style={{ width: `${tasksPercent}%` }}
            />
          </div>
          <p className="mt-2 text-[11px] text-[#787392]">
            {totalTasks > 0
              ? `${selectedDetail?.checkpoints.length ?? 0} checkpoints persisted`
              : 'Subtasks populated per ticket'}
          </p>
        </Card>

        {/* 5. Pipeline Success Rate */}
        <Card className="p-4">
          <span className="text-xs font-medium text-[#787392]">Run Completion Rate</span>
          <p className="mt-2 font-[family-name:var(--font-manrope)] text-2xl font-bold text-[#059669]">
            {passRate}
          </p>
          <p className="mt-0.5 text-[11px] font-medium text-[#4C4866]">
            {runs.length > 0
              ? `${successfulRuns}/${runs.length} runs passed QA`
              : 'No historical runs yet'}
          </p>
          <svg viewBox="0 0 120 26" className="mt-2 h-7 w-full">
            <path
              d="M0 22 C 25 20, 45 14, 70 15 C 90 16, 105 6, 120 4"
              fill="none"
              stroke="#9670E8"
              strokeWidth="2"
            />
          </svg>
        </Card>

        {/* 6. Run Duration / Retries */}
        <Card className="p-4 flex items-center justify-between gap-2">
          <div>
            <span className="text-xs font-medium text-[#787392]">Run Elapsed</span>
            <p className="mt-1.5 font-[family-name:var(--font-manrope)] text-xl font-bold text-[#17152C]">
              {selectedDetail
                ? formatDuration(selectedDetail.created_at, selectedDetail.completed_at)
                : '—'}
            </p>
            <p className="mt-1 text-[11px] text-[#787392]">
              Retries: {selectedDetail?.retry_count ?? 0}
            </p>
          </div>
          <svg className="h-12 w-12 shrink-0 -rotate-90" viewBox="0 0 40 40">
            <circle
              cx="20"
              cy="20"
              r="15"
              fill="none"
              stroke="#EDE6FF"
              strokeWidth="4"
            />
            <circle
              cx="20"
              cy="20"
              r="15"
              fill="none"
              stroke="#9670E8"
              strokeWidth="4"
              strokeDasharray={94.2}
              strokeDashoffset={94.2 - (94.2 * pipelinePercent) / 100}
              strokeLinecap="round"
            />
          </svg>
        </Card>
      </div>

      {/* 8 Agent Pipeline Flow */}
      <Card className="relative overflow-hidden p-5 sm:p-6">
        <div className="mb-5 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="font-[family-name:var(--font-manrope)] text-base sm:text-lg font-bold text-[#17152C]">
              8 Agent Pipeline Flow
            </h2>
            <p className="text-xs text-[#787392]">
              Click any agent card below to inspect assigned subtasks and deliverables.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-4 text-xs text-[#4C4866]">
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2 w-2 rounded-full bg-[#10B981]" />
              Completed
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2 w-2 rounded-full bg-[#9670E8]" />
              In Progress
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2 w-2 rounded-full bg-[#F59E0B]" />
              Pending
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2 w-2 rounded-full bg-[#94A3B8]" />
              Waiting
            </span>
          </div>
        </div>

        {/* Subtle Aurora Flow Ribbon Behind Cards */}
        <svg
          aria-hidden="true"
          viewBox="0 0 1200 180"
          preserveAspectRatio="none"
          className="pointer-events-none absolute inset-x-0 top-1/2 -translate-y-1/2 h-44 w-full opacity-45"
        >
          <defs>
            <linearGradient id="pipelineAuroraWave" x1="0" y1="0" x2="1" y2="0">
              <stop offset="0%" stopColor="#A7F3D0" stopOpacity="0.4" />
              <stop offset="45%" stopColor="#C7AEFF" stopOpacity="0.7" />
              <stop offset="75%" stopColor="#9670E8" stopOpacity="0.55" />
              <stop offset="100%" stopColor="#EDE6FF" stopOpacity="0.4" />
            </linearGradient>
          </defs>
          <path
            d="M0,115 C220,30 390,155 620,85 C830,25 1010,145 1200,75 L1200,120 C1010,165 830,65 620,115 C390,175 220,75 0,140 Z"
            fill="url(#pipelineAuroraWave)"
          />
        </svg>

        <div className="relative z-10 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-8">
          {stageEvaluations.map(({ spec, state, duration, summary }) => {
            const Icon = spec.icon;
            const style = STAGE_STYLE[state];
            const isSelected = selectedStageType === spec.agentType;
            return (
              <button
                key={spec.agentType}
                type="button"
                onClick={() => setSelectedStageType(spec.agentType)}
                className={`group flex flex-col items-center justify-between rounded-2xl border p-4 text-center transition-all cursor-pointer ${
                  style.cardBorder
                } ${
                  isSelected && state !== 'in_progress'
                    ? 'ring-2 ring-[#9670E8]/60 border-[#9670E8]'
                    : ''
                }`}
              >
                <span
                  className={`inline-flex h-6 w-6 items-center justify-center rounded-full border text-[11px] font-bold ${style.iconBg} ${style.iconText}`}
                >
                  {spec.step}
                </span>

                <div
                  className={`my-4 flex h-12 w-12 items-center justify-center rounded-2xl border shadow-xs ${style.iconBg} ${style.iconText}`}
                >
                  <Icon className="h-5 w-5" />
                </div>

                <div className="space-y-1">
                  <p className="text-xs font-bold text-[#17152C]">{spec.label}</p>
                  <p className="line-clamp-2 text-[11px] leading-snug text-[#787392]">
                    {summary}
                  </p>
                </div>

                <div className="mt-4 w-full space-y-1.5">
                  <span
                    className={`inline-block rounded-lg px-2 py-0.5 text-[10px] font-bold tracking-wide ${style.pillBg} ${style.pillText}`}
                  >
                    {style.label}
                  </span>
                  <p className="text-[11px] text-[#787392]">{duration}</p>
                </div>
              </button>
            );
          })}
        </div>
      </Card>

      {/* Bottom 3 Panels */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Left: Selected Agent Details */}
        <Card className="lg:col-span-4 flex flex-col justify-between p-5">
          <div className="space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="font-[family-name:var(--font-manrope)] text-sm font-bold text-[#17152C]">
                Current Agent Details
              </h3>
              <span
                className={`rounded-lg px-2 py-0.5 text-[10px] font-bold ${
                  STAGE_STYLE[selectedStageEval.state].pillBg
                } ${STAGE_STYLE[selectedStageEval.state].pillText}`}
              >
                {STAGE_STYLE[selectedStageEval.state].label}
              </span>
            </div>

            <div className="flex items-center gap-3 rounded-xl border border-[#E6DFFF] bg-[#FAF9FF] p-3">
              <div
                className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl border ${
                  STAGE_STYLE[selectedStageEval.state].iconBg
                } ${STAGE_STYLE[selectedStageEval.state].iconText}`}
              >
                <SelectedIcon className="h-5 w-5" />
              </div>
              <div>
                <p className="text-sm font-bold text-[#17152C]">
                  {selectedStageSpec.label}
                </p>
                <p className="text-xs text-[#787392]">
                  {selectedStageEval.summary}
                </p>
              </div>
            </div>

            <div>
              <p className="text-xs font-semibold text-[#17152C]">Agent Role</p>
              <p className="mt-1 text-xs leading-relaxed text-[#4C4866]">
                {selectedStageSpec.roleDescription}
              </p>
            </div>

            <div>
              <div className="flex items-center justify-between text-xs">
                <span className="font-semibold text-[#17152C]">
                  Assigned Tasks ({selectedAgentCompletedCount} /{' '}
                  {selectedAgentSubtasks.length})
                </span>
                <span className="font-semibold text-[#9670E8]">
                  {selectedAgentProgress}%
                </span>
              </div>
              <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-[#EDE6FF]">
                <div
                  className="h-full rounded-full bg-[#9670E8]"
                  style={{ width: `${selectedAgentProgress}%` }}
                />
              </div>

              {selectedAgentSubtasks.length > 0 ? (
                <ul className="mt-3 space-y-2 text-xs">
                  {selectedAgentSubtasks.map((st, idx) => (
                    <li
                      key={st.id}
                      className="flex items-center justify-between gap-2"
                    >
                      <span
                        className={
                          st.status === 'running'
                            ? 'font-semibold text-[#7C3AED]'
                            : 'text-[#4C4866]'
                        }
                      >
                        {idx + 1}. {st.title}
                      </span>
                      {st.status === 'completed' || st.status === 'awaiting_approval' ? (
                        <Check className="h-3.5 w-3.5 shrink-0 text-[#059669]" />
                      ) : st.status === 'running' ? (
                        <span className="h-3 w-3 shrink-0 rounded-full border-2 border-[#7C3AED]" />
                      ) : isClarificationStatus(st.status) ? (
                        <span
                          title="Needs Clarification"
                          className="h-3 w-3 shrink-0 rounded-full bg-[#F59E0B]"
                        />
                      ) : st.status === 'failed' ? (
                        <span
                          title="Failed"
                          className="h-3 w-3 shrink-0 rounded-full bg-[#EF4444]"
                        />
                      ) : (
                        <span className="h-3 w-3 shrink-0 rounded-full border border-[#CBD5E1]" />
                      )}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-3 text-xs text-[#787392]">
                  {selectedDetail
                    ? 'No subtasks assigned to this agent in the current run.'
                    : 'Run a ticket through the orchestrator to view assigned subtasks.'}
                </p>
              )}
            </div>

            {selectedDetail &&
              isClarificationStatus(selectedDetail.status) &&
              selectedDetail.clarification_question && (
                <form
                  onSubmit={handleResumeClarification}
                  className="space-y-2 rounded-xl border border-[#FDE68A] bg-[#FFFBEB] p-3"
                >
                  <p className="text-[11px] font-semibold text-[#92400E]">
                    Clarification Required: {selectedDetail.clarification_question}
                  </p>
                  <input
                    type="text"
                    value={clarificationAnswer}
                    onChange={(e) => setClarificationAnswer(e.target.value)}
                    placeholder="Answer to resume pipeline..."
                    className="h-8 w-full rounded-lg border border-[#FCD34D] bg-white px-2.5 text-xs text-[#17152C]"
                  />
                  <Button
                    type="submit"
                    size="sm"
                    variant="primary"
                    loading={resuming}
                    disabled={resuming || clarificationAnswer.trim().length < 2}
                  >
                    Resume From Checkpoint
                  </Button>
                </form>
              )}
          </div>
        </Card>

        {/* Middle: Pipeline Activity Feed */}
        <Card className="lg:col-span-4 p-5">
          <div className="mb-4 flex items-center justify-between">
            <h3 className="font-[family-name:var(--font-manrope)] text-sm font-bold text-[#17152C]">
              Pipeline Activity Feed
            </h3>
            {currentTicket && (
              <Link
                href={`/dashboard/tickets/${currentTicket.id}`}
                className="rounded-lg border border-[#E6DFFF] bg-[#FAF9FF] px-2.5 py-1 text-[11px] font-semibold text-[#4C4866] hover:border-[#C7AEFF] hover:text-[#17152C]"
              >
                Open Ticket
              </Link>
            )}
          </div>

          {activityFeed.length === 0 ? (
            <div className="rounded-xl border border-[#E6DFFF] bg-[#FAF9FF] p-4 text-xs text-[#787392]">
              No pipeline execution events recorded yet. Once an orchestration run
              executes, real agent transitions, test outputs, and checkpoint saves
              appear here chronologically.
            </div>
          ) : (
            <div className="space-y-3.5">
              {activityFeed.map((item) => (
                <div key={item.id} className="flex items-start gap-3 text-xs">
                  <span className="w-20 shrink-0 font-mono text-[11px] text-[#787392]">
                    {item.time}
                  </span>
                  <span className="mt-0.5 shrink-0">
                    {item.status === 'completed' ? (
                      <CheckCircle2 className="h-3.5 w-3.5 text-[#10B981]" />
                    ) : item.status === 'failed' ? (
                      <span className="inline-block h-3 w-3 rounded-full bg-[#EF4444]" />
                    ) : (
                      <span className="inline-block h-3 w-3 rounded-full bg-[#9670E8]" />
                    )}
                  </span>
                  <p className="text-[#4C4866]">
                    <strong className="text-[#17152C]">{item.actor}</strong>{' '}
                    {item.message}
                  </p>
                </div>
              ))}
            </div>
          )}
        </Card>

        {/* Right: Pipeline Artifacts */}
        <Card className="lg:col-span-4 p-5">
          <div className="mb-4 flex items-center justify-between">
            <h3 className="font-[family-name:var(--font-manrope)] text-sm font-bold text-[#17152C]">
              Pipeline Artifacts
            </h3>
            {selectedDetail?.workspace?.pr_url && (
              <a
                href={selectedDetail.workspace.pr_url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 rounded-lg border border-[#E6DFFF] bg-[#FAF9FF] px-2.5 py-1 text-[11px] font-semibold text-[#9670E8] hover:border-[#C7AEFF]"
              >
                PR #{selectedDetail.workspace.pr_number ?? ''}
                <ExternalLink className="h-3 w-3" />
              </a>
            )}
          </div>

          {artifactRows.length === 0 ? (
            <div className="rounded-xl border border-[#E6DFFF] bg-[#FAF9FF] p-4 text-xs text-[#787392]">
              No workspace artifacts produced yet. Execution plans, changed repository
              files, git diffs, and QA verification reports appear here automatically.
            </div>
          ) : (
            <div className="space-y-2.5">
              {artifactRows.map((art) => (
                <div
                  key={art.id}
                  className="flex items-center justify-between gap-2 rounded-xl border border-[#E6DFFF] bg-[#FAF9FF]/80 px-3 py-2 text-xs"
                >
                  <div className="flex min-w-0 items-center gap-2.5">
                    {art.kind === 'file' ? (
                      <FileCode2 className="h-4 w-4 shrink-0 text-[#9670E8]" />
                    ) : (
                      <FileText className="h-4 w-4 shrink-0 text-[#7C3AED]" />
                    )}
                    <span className="truncate font-mono font-medium text-[#17152C]">
                      {art.name}
                    </span>
                  </div>
                  <div className="flex shrink-0 items-center gap-2.5 text-[11px] text-[#787392]">
                    <span>{art.meta}</span>
                    {art.content ? (
                      <button
                        type="button"
                        aria-label={`Download ${art.name}`}
                        onClick={() => triggerDownload(art.name, art.content ?? '')}
                        className="rounded-md p-1 text-[#9670E8] hover:bg-[#EDE6FF] cursor-pointer"
                      >
                        <Download className="h-3.5 w-3.5" />
                      </button>
                    ) : art.href ? (
                      <a
                        href={art.href}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="rounded-md p-1 text-[#9670E8] hover:bg-[#EDE6FF]"
                      >
                        <ExternalLink className="h-3.5 w-3.5" />
                      </a>
                    ) : null}
                  </div>
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>

      {/* Bottom Dark Aurora Pipeline Summary Bar */}
      <div className="rounded-2xl bg-gradient-to-r from-[#17152C] via-[#281E4A] to-[#3B2670] p-4 sm:px-6 text-white shadow-[0_14px_34px_-12px_rgba(23,21,44,0.45)]">
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-6 items-center">
          <div className="flex items-center gap-3 col-span-2 sm:col-span-1">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-white/10 border border-[#C7AEFF]/30">
              <Box className="h-5 w-5 text-[#C7AEFF]" />
            </div>
            <div>
              <p className="font-[family-name:var(--font-manrope)] text-sm font-bold">
                Pipeline Summary
              </p>
              <p className="text-[11px] text-[#C7AEFF]/80">
                {selectedDetail ? `${selectedDetail.checkpoints.length} checkpoints` : 'Standby'}
              </p>
            </div>
          </div>

          <div>
            <p className="text-[11px] text-[#C7AEFF]/75">Ticket</p>
            {currentTicket ? (
              <Link
                href={`/dashboard/tickets/${currentTicket.id}`}
                className="font-mono text-xs font-semibold text-white hover:underline"
              >
                {currentTicket.ticket_number}
              </Link>
            ) : (
              <p className="text-xs text-white/70">None selected</p>
            )}
          </div>

          <div>
            <p className="text-[11px] text-[#C7AEFF]/75">Project</p>
            <p className="truncate text-xs font-semibold">
              {currentProject?.name ?? currentTicket?.project_name ?? '—'}
            </p>
          </div>

          <div>
            <p className="text-[11px] text-[#C7AEFF]/75">Repository</p>
            <p className="inline-flex items-center gap-1 truncate text-xs font-medium text-[#EDE6FF]">
              <GitBranch className="h-3 w-3 shrink-0" />
              <span className="truncate">
                {selectedDetail?.workspace?.branch_name ??
                  currentProject?.repository_url ??
                  'Workspace Ready'}
              </span>
            </p>
          </div>

          <div>
            <p className="text-[11px] text-[#C7AEFF]/75">Priority</p>
            <span className="mt-0.5 inline-block rounded-md bg-white/15 px-2 py-0.5 text-[11px] font-bold">
              {currentTicket?.priority ?? '—'}
            </span>
          </div>

          <div>
            <p className="text-[11px] text-[#C7AEFF]/75">Created At</p>
            <p className="text-xs font-medium">
              {selectedDetail
                ? new Date(selectedDetail.created_at).toLocaleString()
                : currentTicket
                  ? new Date(currentTicket.created_at).toLocaleDateString()
                  : '—'}
            </p>
          </div>
        </div>
      </div>

      {/* Admin Security Audit Stream (Agency Staff Admins) */}
      {isAdmin && auditLogs.length > 0 && (
        <Card className="p-5">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="flex items-center gap-2 font-[family-name:var(--font-manrope)] text-sm font-bold text-[#17152C]">
              <Shield className="h-4 w-4 text-[#9670E8]" />
              Platform Audit Stream
            </h3>
            <span className="text-xs text-[#787392]">Latest {auditLogs.length} events</span>
          </div>
          <div className="divide-y divide-[#E6DFFF] max-h-60 overflow-y-auto text-xs">
            {auditLogs.map((log) => (
              <div
                key={log.id}
                className="flex flex-wrap items-center justify-between gap-2 py-2"
              >
                <div className="flex items-center gap-2">
                  <Badge variant="neutral">{log.action}</Badge>
                  <span className="text-[#4C4866]">{log.entity_type}</span>
                </div>
                <span className="text-[#787392]">
                  {new Date(log.created_at).toLocaleString()}
                </span>
              </div>
            ))}
          </div>
        </Card>
      )}
    </div>
  );
}
