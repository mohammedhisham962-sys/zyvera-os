'use client';

import * as React from 'react';
import Link from 'next/link';
import {
  Bot,
  CheckCircle2,
  GitBranch,
  GitPullRequest,
  Play,
  RefreshCw,
} from 'lucide-react';
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui';
import type { OrchestrationRunDetailDto, OrchestrationRunDto } from '@/lib/api';

interface TicketOrchestrationPanelProps {
  organizationId: string;
  ticketId: string;
  canRunOrchestration: boolean;
  onTicketMutated: () => void;
}

export function TicketOrchestrationPanel({
  organizationId,
  ticketId,
  canRunOrchestration,
  onTicketMutated,
}: Readonly<TicketOrchestrationPanelProps>) {
  const [runs, setRuns] = React.useState<OrchestrationRunDto[]>([]);
  const [detail, setDetail] = React.useState<OrchestrationRunDetailDto | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [running, setRunning] = React.useState(false);
  const [resuming, setResuming] = React.useState(false);
  const [clarificationAnswer, setClarificationAnswer] = React.useState('');
  const [syncingPr, setSyncingPr] = React.useState(false);
  const [pushingPr, setPushingPr] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [reloadTick, setReloadTick] = React.useState(0);

  React.useEffect(() => {
    let cancelled = false;
    async function fetchRuns() {
      try {
        const res = await fetch(
          `/api/orchestration/runs?organization_id=${encodeURIComponent(
            organizationId
          )}&ticket_id=${encodeURIComponent(ticketId)}`,
          { cache: 'no-store' }
        );
        if (!res.ok || cancelled) return;
        const list = (await res.json()) as OrchestrationRunDto[];
        if (cancelled) return;
        setRuns(list);
        if (list.length > 0) {
          const latest = list[0];
          const detailRes = await fetch(
            `/api/organizations/${encodeURIComponent(
              organizationId
            )}/orchestration/runs/${encodeURIComponent(latest.id)}`,
            { cache: 'no-store' }
          );
          if (!cancelled && detailRes.ok) {
            setDetail((await detailRes.json()) as OrchestrationRunDetailDto);
          }
        }
      } catch {
        // Keep quiet on initial passive load.
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    void fetchRuns();
    return () => {
      cancelled = true;
    };
  }, [organizationId, ticketId, reloadTick]);

  const handleTrigger = async () => {
    setError(null);
    setRunning(true);
    try {
      const res = await fetch(
        `/api/organizations/${encodeURIComponent(
          organizationId
        )}/orchestration/tickets/${encodeURIComponent(ticketId)}/run`,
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
            'Failed to launch orchestration workflow.'
        );
        return;
      }
      setDetail(body as OrchestrationRunDetailDto);
      setReloadTick((n) => n + 1);
      onTicketMutated();
    } catch {
      setError('Unable to reach orchestration service.');
    } finally {
      setRunning(false);
    }
  };

  const handleResumeClarification = async (
    event: React.FormEvent<HTMLFormElement>
  ) => {
    event.preventDefault();
    if (!detail || !clarificationAnswer.trim()) return;
    setError(null);
    setResuming(true);
    try {
      const res = await fetch(
        `/api/organizations/${encodeURIComponent(
          organizationId
        )}/orchestration/runs/${encodeURIComponent(detail.id)}/resume`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            clarification_answer: clarificationAnswer.trim(),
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
            'Failed to resume orchestration.'
        );
        return;
      }
      setDetail(body as OrchestrationRunDetailDto);
      setClarificationAnswer('');
      setReloadTick((n) => n + 1);
      onTicketMutated();
    } catch {
      setError('Unable to resume orchestration.');
    } finally {
      setResuming(false);
    }
  };

  const isClarificationPaused = (status?: string | null) =>
    status === 'needs_clarification' || status === 'awaiting_clarification';

  const statusBadge = (status: string) => {
    if (status === 'completed' || status === 'awaiting_approval') return 'success';
    if (status === 'failed') return 'danger';
    if (isClarificationPaused(status)) return 'warning';
    return 'violet';
  };

  const handleSyncPr = async () => {
    if (!detail?.workspace) return;
    setError(null);
    setSyncingPr(true);
    try {
      const res = await fetch(
        `/api/organizations/${encodeURIComponent(
          organizationId
        )}/workspaces/${encodeURIComponent(detail.workspace.id)}/sync-pr`,
        { method: 'POST' }
      );
      const body = (await res.json().catch(() => null)) as { detail?: string } | null;
      if (!res.ok) {
        setError(body?.detail ?? 'Failed to synchronize pull request state.');
        return;
      }
      setReloadTick((n) => n + 1);
    } finally {
      setSyncingPr(false);
    }
  };

  const handlePushPr = async () => {
    if (!detail?.workspace) return;
    setError(null);
    setPushingPr(true);
    try {
      const res = await fetch(
        `/api/organizations/${encodeURIComponent(
          organizationId
        )}/workspaces/${encodeURIComponent(detail.workspace.id)}/push-pr`,
        { method: 'POST' }
      );
      const body = (await res.json().catch(() => null)) as { detail?: string } | null;
      if (!res.ok) {
        setError(body?.detail ?? 'Failed to push branch and open GitHub PR.');
        return;
      }
      setReloadTick((n) => n + 1);
      onTicketMutated();
    } finally {
      setPushingPr(false);
    }
  };

  return (
    <Card tone="aurora">
      <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <CardTitle className="flex items-center gap-2">
            <Bot className="h-4 w-4 text-[#9670E8]" />
            <span>Autonomous AI Orchestration &amp; Delivery</span>
          </CardTitle>
          <CardDescription>
            8-agent workflow pipeline with durable PostgreSQL checkpoints, isolated git branch, QA rework loops, and security gate.
          </CardDescription>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => setReloadTick((n) => n + 1)}
            leftIcon={<RefreshCw className="h-3.5 w-3.5" />}
          >
            Refresh
          </Button>
          {canRunOrchestration && (
            <Button
              variant="primary"
              size="sm"
              loading={running}
              onClick={() => void handleTrigger()}
              leftIcon={<Play className="h-3.5 w-3.5" />}
            >
              {runs.length > 0 ? 'Run New Pass' : 'Start AI Orchestration'}
            </Button>
          )}
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        {error && (
          <div
            role="alert"
            className="rounded-xl border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-xs font-medium text-[#B91C1C]"
          >
            {error}
          </div>
        )}

        {loading ? (
          <p className="text-xs text-[#787392]">Loading orchestration runs...</p>
        ) : !detail ? (
          <div className="rounded-xl border border-[#E6DFFF] bg-white/90 p-4 text-xs text-[#4C4866]">
            No autonomous orchestration runs have been started for this ticket yet.
            {canRunOrchestration
              ? ' Click "Start AI Orchestration" to run the Project Manager and specialized engineering agents.'
              : ' An agency manager can initiate autonomous orchestration from this ticket.'}
          </div>
        ) : (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#E6DFFF] bg-white p-3.5">
              <div className="space-y-0.5">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant={statusBadge(detail.status)} dot>
                    {detail.status}
                  </Badge>
                  <Badge variant="neutral">Node: {detail.current_node}</Badge>
                  <Badge variant="lavender">{detail.engine_mode}</Badge>
                </div>
                <p className="text-[11px] font-mono text-[#787392]">
                  Thread: {detail.thread_id} • Checkpoints: {detail.checkpoints.length}
                </p>
              </div>
              <Link
                href="/dashboard/orchestration"
                className="text-xs font-semibold text-[#9670E8] hover:text-[#8158DC]"
              >
                Inspect in Control Center &rarr;
              </Link>
            </div>

            {detail.plan_summary && (
              <div className="rounded-xl border border-[#E6DFFF] bg-white p-3.5">
                <p className="text-xs font-semibold uppercase tracking-[0.06em] text-[#787392]">
                  Project Manager Execution Plan
                </p>
                <p className="mt-1 whitespace-pre-wrap text-xs text-[#17152C]">
                  {detail.plan_summary}
                </p>
              </div>
            )}

            {isClarificationPaused(detail.status) && (
              <div className="rounded-xl border border-[#FDE68A] bg-[#FFFBEB] p-4 space-y-3">
                <p className="text-xs font-semibold uppercase tracking-[0.06em] text-[#92400E]">
                  Agent Clarification Required (Paused at Checkpoint)
                </p>
                <p className="text-sm text-[#78350F]">
                  {detail.clarification_question ??
                    'Provide additional details about the target repository or requirements to resume.'}
                </p>
                <form onSubmit={handleResumeClarification} className="space-y-2">
                  <textarea
                    rows={2}
                    value={clarificationAnswer}
                    onChange={(e) => setClarificationAnswer(e.target.value)}
                    placeholder="Provide clarification to resume orchestration from checkpoint..."
                    className="w-full rounded-xl border border-[#FCD34D] bg-white px-3 py-2 text-xs text-[#17152C] focus:outline-none"
                  />
                  <Button
                    type="submit"
                    size="sm"
                    variant="primary"
                    loading={resuming}
                    disabled={resuming || clarificationAnswer.trim().length < 2}
                  >
                    Submit Clarification &amp; Resume Graph
                  </Button>
                </form>
              </div>
            )}

            {detail.subtasks.length > 0 && (
              <div className="space-y-2">
                <p className="text-xs font-semibold uppercase tracking-[0.06em] text-[#787392]">
                  Assigned Subtasks ({detail.subtasks.length})
                </p>
                <div className="divide-y divide-[#E6DFFF] rounded-xl border border-[#E6DFFF] bg-white">
                  {detail.subtasks.map((task) => (
                    <div
                      key={task.id}
                      className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5 text-xs"
                    >
                      <div className="min-w-0">
                        <span className="font-semibold text-[#17152C]">
                          {task.sequence_order}. {task.title}
                        </span>
                        <span className="ml-2 font-mono text-[11px] text-[#787392]">
                          [{task.agent_type}]
                        </span>
                      </div>
                      <Badge
                        variant={task.status === 'completed' ? 'success' : 'neutral'}
                      >
                        {task.status}
                      </Badge>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {detail.error_message && (
              <div
                role="alert"
                className="rounded-xl border border-[#FECACA] bg-[#FEF2F2] px-3.5 py-2.5 text-xs text-[#B91C1C]"
              >
                <strong>Pipeline / GitHub Error:</strong> {detail.error_message}
              </div>
            )}

            {detail.workspace && (
              <div className="rounded-xl border border-[#E6DFFF] bg-white p-3.5 space-y-2 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1.5 font-semibold text-[#17152C]">
                    <GitBranch className="h-3.5 w-3.5 text-[#9670E8]" />
                    Branch: <span className="font-mono">{detail.workspace.branch_name}</span>
                  </span>
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge variant={detail.workspace.status === 'push_failed' ? 'danger' : 'success'}>
                      {detail.workspace.status}
                    </Badge>
                    {detail.workspace.pr_url && (
                      <>
                        <Badge variant={detail.workspace.is_mock_pr ? 'warning' : 'lavender'}>
                          {detail.workspace.is_mock_pr ? 'Mock PR' : detail.workspace.pr_merged ? 'Merged PR' : `GitHub PR (${detail.workspace.pr_state ?? 'open'})`}
                        </Badge>
                        <a
                          href={detail.workspace.pr_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 font-semibold text-[#9670E8] hover:underline"
                        >
                          <GitPullRequest className="h-3.5 w-3.5" />
                          PR #{detail.workspace.pr_number ?? ''}
                        </a>
                      </>
                    )}
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {detail.workspace.pr_number && (
                    <Button
                      variant="outline"
                      size="sm"
                      loading={syncingPr}
                      onClick={() => void handleSyncPr()}
                    >
                      Sync PR Status
                    </Button>
                  )}
                  {canRunOrchestration && detail.workspace.is_mock_pr && (
                    <Button
                      variant="secondary"
                      size="sm"
                      loading={pushingPr}
                      onClick={() => void handlePushPr()}
                    >
                      Push Branch &amp; Open Real PR
                    </Button>
                  )}
                </div>
                {detail.workspace.changed_files.length > 0 && (
                  <p className="text-[11px] text-[#4C4866]">
                    Changed files: {detail.workspace.changed_files.join(', ')}
                  </p>
                )}
                {detail.workspace.test_output && (
                  <div className="flex items-start gap-1.5 rounded-lg bg-[#FAF9FF] p-2 text-[11px] text-[#4C4866]">
                    <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#059669]" />
                    <span className="line-clamp-3 font-mono">{detail.workspace.test_output}</span>
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
