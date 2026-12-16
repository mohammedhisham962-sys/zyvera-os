'use client';

import * as React from 'react';
import { Button, Input, Modal } from '@/components/ui';
import type { TicketDetailDto, TicketType } from '@/lib/api';

const TICKET_TYPES: TicketType[] = ['FEATURE', 'BUG', 'MAINTENANCE'];

interface EditTicketModalProps {
  open: boolean;
  ticket: TicketDetailDto;
  onClose: () => void;
  onUpdated: (updated: TicketDetailDto) => void;
}

function EditTicketFormContent({
  ticket,
  onClose,
  onUpdated,
  setSaving,
}: Readonly<{
  ticket: TicketDetailDto;
  onClose: () => void;
  onUpdated: (updated: TicketDetailDto) => void;
  setSaving: (value: boolean) => void;
}>) {
  const [title, setTitle] = React.useState(ticket.title);
  const [description, setDescription] = React.useState(ticket.description);
  const [ticketType, setTicketType] = React.useState<TicketType>(
    (ticket.ticket_type as TicketType) || 'FEATURE'
  );
  const [dueDate, setDueDate] = React.useState(
    ticket.due_date ? ticket.due_date.slice(0, 10) : ''
  );
  const [error, setError] = React.useState<string | null>(null);

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);
    setSaving(true);
    try {
      const res = await fetch(
        `/api/tickets/${encodeURIComponent(ticket.id)}?org_id=${encodeURIComponent(
          ticket.organization_id
        )}`,
        {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            title: title.trim(),
            description: description.trim(),
            ticket_type: ticketType,
            due_date: dueDate ? `${dueDate}T00:00:00Z` : null,
          }),
        }
      );
      const body = (await res.json().catch(() => null)) as
        | TicketDetailDto
        | { detail?: string }
        | null;
      if (!res.ok) {
        setError(
          (body && !Array.isArray(body) && 'detail' in body ? body.detail : null) ??
            'Failed to update ticket.'
        );
        return;
      }
      onUpdated(body as TicketDetailDto);
      onClose();
    } catch {
      setError('Unable to reach the ticket service.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <form id="edit-ticket-form" onSubmit={handleSubmit} className="space-y-4">
      <Input
        label="Title"
        value={title}
        onChange={(e) => setTitle(e.target.value)}
        required
      />
      <div className="space-y-1.5">
        <label className="block text-xs font-semibold uppercase tracking-[0.06em] text-[#4C4866]">
          Description
        </label>
        <textarea
          rows={5}
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          required
          className="w-full rounded-xl border border-[#E6DFFF] bg-white px-3.5 py-2.5 text-sm text-[#17152C] placeholder:text-[#787392] focus:border-[#9670E8] focus:outline-none focus:ring-2 focus:ring-[#C7AEFF]/60"
        />
      </div>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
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
        <Input
          label="Target Due Date"
          type="date"
          value={dueDate}
          onChange={(e) => setDueDate(e.target.value)}
        />
      </div>
      {error && (
        <p role="alert" className="text-xs font-medium text-[#B91C1C]">
          {error}
        </p>
      )}
    </form>
  );
}

export function EditTicketModal({
  open,
  ticket,
  onClose,
  onUpdated,
}: Readonly<EditTicketModalProps>) {
  const [saving, setSaving] = React.useState(false);

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={`Edit ${ticket.ticket_number}`}
      description="Update the ticket title, scope description, category, or target date."
      className="max-w-xl"
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={saving}>
            Cancel
          </Button>
          <Button
            type="submit"
            form="edit-ticket-form"
            variant="primary"
            loading={saving}
          >
            Save Changes
          </Button>
        </>
      }
    >
      {open && (
        <EditTicketFormContent
          key={`${ticket.id}-${ticket.version}`}
          ticket={ticket}
          onClose={onClose}
          onUpdated={onUpdated}
          setSaving={setSaving}
        />
      )}
    </Modal>
  );
}
