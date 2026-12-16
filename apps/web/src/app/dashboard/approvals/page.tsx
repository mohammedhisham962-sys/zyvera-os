'use client';

import * as React from 'react';
import Link from 'next/link';
import { CheckCircle2, ShieldCheck, XCircle } from 'lucide-react';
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
  Modal,
  PageHeader,
} from '@/components/ui';
import type { TicketApprovalDto } from '@/lib/api';

function approvalVariant(status: string) {
  if (status === 'approved') return 'success';
  if (status === 'rejected') return 'danger';
  if (status === 'superseded') return 'neutral';
  return 'warning';
}

export default function ApprovalsPage() {
  const [approvals, setApprovals] = React.useState<TicketApprovalDto[]>([]);
  const [statusFilter, setStatusFilter] = React.useState<'all' | 'pending' | 'approved' | 'rejected'>('all');
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  const [deciding, setDeciding] = React.useState<{
    approval: TicketApprovalDto;
    decision: 'approved' | 'rejected';
  } | null>(null);
  const [comment, setComment] = React.useState('');
  const [advanceTicket, setAdvanceTicket] = React.useState(true);
  const [submitting, setSubmitting] = React.useState(false);
  const [reloadTick, setReloadTick] = React.useState(0);

  React.useEffect(() => {
    let cancelled = false;
    async function fetchApprovals() {
      try {
        const qs = statusFilter === 'all' ? '' : `?status=${encodeURIComponent(statusFilter)}`;
        const res = await fetch(`/api/approvals${qs}`, { cache: 'no-store' });
        const body = (await res.json().catch(() => null)) as TicketApprovalDto[] | { detail?: string } | null;
        if (cancelled) return;
        if (!res.ok || !Array.isArray(body)) {
          setError('Unable to load approval requests.');
          return;
        }
        setApprovals(body);
        setError(null);
      } catch {
        if (!cancelled) setError('Unable to connect to approvals service.');
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    void fetchApprovals();
    return () => {
      cancelled = true;
    };
  }, [statusFilter, reloadTick]);

  const handleDecision = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!deciding) return;
    setSubmitting(true);
    setError(null);
    try {
      const res = await fetch(
        `/api/organizations/${encodeURIComponent(deciding.approval.organization_id)}/approvals/${encodeURIComponent(deciding.approval.id)}/decide`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            decision: deciding.decision,
            expected_deliverable_version: deciding.approval.deliverable_version,
            comment: comment.trim() || undefined,
            advance_ticket: advanceTicket,
          }),
        }
      );
      if (!res.ok) {
        const body = (await res.json().catch(() => null)) as { detail?: string } | null;
        setError(body?.detail ?? 'Unable to record approval decision.');
        return;
      }
      setDeciding(null);
      setComment('');
      setReloadTick((n) => n + 1);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Human-in-the-Loop Governance"
        title="Approvals"
        description="Version-pinned review gates for plans, client deliverables, security reviews, and production releases."
        actions={
          <div className="flex flex-wrap gap-1.5">
            {(['all', 'pending', 'approved', 'rejected'] as const).map((tab) => (
              <button
                key={tab}
                type="button"
                onClick={() => setStatusFilter(tab)}
                className={`rounded-xl px-3 py-1.5 text-xs font-semibold capitalize cursor-pointer ${
                  statusFilter === tab
                    ? 'bg-[#9670E8] text-white'
                    : 'border border-[#E6DFFF] bg-white text-[#4C4866] hover:bg-[#FAF9FF]'
                }`}
              >
                {tab}
              </button>
            ))}
          </div>
        }
      />

      {error && (
        <div className="rounded-2xl border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-xs text-[#B91C1C]">
          {error}
        </div>
      )}

      {loading ? (
        <LoadingState label="Loading approval queue..." />
      ) : approvals.length === 0 ? (
        <EmptyState
          icon={<ShieldCheck className="h-5 w-5" />}
          title="No matching approval requests"
          description="When workflows or administrators request plan, client, security, or deployment sign-off, version-pinned requests appear here."
        />
      ) : (
        <div className="space-y-4">
          {approvals.map((item) => (
            <Card key={item.id}>
              <CardHeader>
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge variant="violet">{item.approval_type.replaceAll('_', ' ')}</Badge>
                      <Badge variant={approvalVariant(item.status)} dot>
                        {item.status}
                      </Badge>
                      <Badge variant="neutral">Deliverable v{item.deliverable_version}</Badge>
                    </div>
                    <CardTitle className="pt-1">
                      <Link
                        href={`/dashboard/tickets/${item.ticket_id}`}
                        className="hover:text-[#9670E8] transition-colors"
                      >
                        {item.ticket_number}: {item.ticket_title}
                      </Link>
                    </CardTitle>
                    <CardDescription>
                      {item.organization_name} · Ticket status: {item.ticket_status}
                      {item.deliverable_ref ? ` · Ref: ${item.deliverable_ref}` : ''}
                    </CardDescription>
                  </div>

                  {item.status === 'pending' && (
                    <div className="flex items-center gap-2">
                      <Button
                        variant="outline"
                        size="sm"
                        leftIcon={<XCircle className="h-3.5 w-3.5 text-[#B91C1C]" />}
                        onClick={() => {
                          setComment('');
                          setDeciding({ approval: item, decision: 'rejected' });
                        }}
                      >
                        Reject
                      </Button>
                      <Button
                        variant="primary"
                        size="sm"
                        leftIcon={<CheckCircle2 className="h-3.5 w-3.5" />}
                        onClick={() => {
                          setComment('');
                          setDeciding({ approval: item, decision: 'approved' });
                        }}
                      >
                        Approve
                      </Button>
                    </div>
                  )}
                </div>
              </CardHeader>
              {(item.summary || item.decision_comment) && (
                <CardContent className="text-xs text-[#4C4866] space-y-1.5">
                  {item.summary && <p>{item.summary}</p>}
                  {item.decision_comment && (
                    <p className="rounded-xl border border-[#E6DFFF] bg-[#FAF9FF] p-2.5 text-[#17152C]">
                      <span className="font-semibold">Decision note:</span> {item.decision_comment}
                    </p>
                  )}
                </CardContent>
              )}
            </Card>
          ))}
        </div>
      )}

      <Modal
        open={Boolean(deciding)}
        onClose={() => setDeciding(null)}
        title={
          deciding
            ? `${deciding.decision === 'approved' ? 'Approve' : 'Reject'} ${deciding.approval.approval_type.replaceAll('_', ' ')}`
            : 'Approval Decision'
        }
        description={
          deciding
            ? `Pinned strictly to deliverable version v${deciding.approval.deliverable_version} of ${deciding.approval.ticket_number}.`
            : undefined
        }
      >
        <form onSubmit={handleDecision} className="space-y-4">
          <div>
            <label className="block text-xs font-semibold text-[#17152C] mb-1">
              Comment {deciding?.decision === 'rejected' ? '(Required)' : '(Optional)'}
            </label>
            <textarea
              rows={3}
              required={deciding?.decision === 'rejected'}
              value={comment}
              onChange={(e) => setComment(e.target.value)}
              placeholder="Explain approval verification or rejection feedback..."
              className="w-full rounded-xl border border-[#E6DFFF] bg-white p-3 text-sm text-[#17152C] focus:border-[#9670E8] focus:outline-none"
            />
          </div>

          <label className="flex items-center gap-2 text-xs text-[#4C4866]">
            <input
              type="checkbox"
              checked={advanceTicket}
              onChange={(e) => setAdvanceTicket(e.target.checked)}
              className="h-4 w-4 rounded border-[#C7AEFF]"
            />
            Automatically advance ticket status if eligible
          </label>

          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="ghost" onClick={() => setDeciding(null)}>
              Cancel
            </Button>
            <Button
              type="submit"
              variant={deciding?.decision === 'rejected' ? 'outline' : 'primary'}
              loading={submitting}
            >
              Confirm {deciding?.decision}
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
