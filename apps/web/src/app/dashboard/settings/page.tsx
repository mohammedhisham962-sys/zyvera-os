'use client';

import * as React from 'react';
import { Bell, Shield } from 'lucide-react';
import { useAuth } from '@/components/auth/AuthContext';
import { AIProviderGatewayManager } from '@/components/settings/AIProviderGatewayManager';
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  LoadingState,
  PageHeader,
} from '@/components/ui';
import type { NotificationPreferenceDto } from '@/lib/api';

export default function SettingsPage() {
  const { hasAnyRole } = useAuth();
  const isAdmin = hasAnyRole(['SUPER_ADMIN', 'ADMIN']);

  const [prefs, setPrefs] = React.useState<NotificationPreferenceDto | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [savingPrefs, setSavingPrefs] = React.useState(false);
  const [statusMessage, setStatusMessage] = React.useState<string | null>(null);

  const loadAll = React.useCallback(async () => {
    try {
      const prefRes = await fetch('/api/notifications/preferences', { cache: 'no-store' });
      if (prefRes.ok) {
        setPrefs((await prefRes.json()) as NotificationPreferenceDto);
      }
    } finally {
      setLoading(false);
    }
  }, []);

  React.useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const savePrefs = async () => {
    if (!prefs) return;
    setSavingPrefs(true);
    try {
      const res = await fetch('/api/notifications/preferences', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(prefs),
      });
      if (res.ok) {
        setStatusMessage('Notification preferences saved.');
      }
    } finally {
      setSavingPrefs(false);
    }
  };

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Administration & Preferences"
        title="Settings"
        description="Notification delivery preferences, security posture, and admin-controlled AI inference gateway configuration."
      />

      {statusMessage && (
        <div className="rounded-2xl border border-[#C7AEFF] bg-[#EDE6FF]/50 px-4 py-3 text-xs font-medium text-[#17152C]">
          {statusMessage}
        </div>
      )}

      {loading ? (
        <LoadingState label="Loading settings..." />
      ) : (
        <div className="space-y-6">
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            <Card>
              <CardHeader>
                <div className="flex items-center justify-between">
                  <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#EDE6FF] text-[#9670E8]">
                    <Shield className="h-4 w-4" />
                  </div>
                  <Badge variant="success" dot>Enforced</Badge>
                </div>
                <CardTitle className="pt-3">Security &amp; Multi-Tenant Isolation</CardTitle>
                <CardDescription>
                  PostgreSQL Row-Level Security, durable JWT revocation, and backend-enforced RBAC.
                </CardDescription>
              </CardHeader>
              <CardContent>
                <div className="rounded-xl border border-[#E6DFFF] bg-[#FAF9FF] p-4 text-xs text-[#4C4866] space-y-1.5">
                  <p>
                    <span className="font-semibold text-[#17152C]">Database RLS:</span>{' '}
                    Transaction-bound `FORCE ROW LEVEL SECURITY` across tenant tables
                  </p>
                  <p>
                    <span className="font-semibold text-[#17152C]">Session Auth:</span>{' '}
                    HttpOnly BFF cookies + PostgreSQL persisted `revoked_tokens`
                  </p>
                  <p>
                    <span className="font-semibold text-[#17152C]">Deployment Gate:</span>{' '}
                    Admin authorization required; client approval never auto-deploys
                  </p>
                </div>
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <div className="flex items-center justify-between">
                  <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#EDE6FF] text-[#9670E8]">
                    <Bell className="h-4 w-4" />
                  </div>
                  <Badge variant="lavender">In-App Active</Badge>
                </div>
                <CardTitle className="pt-3">Notification Preferences</CardTitle>
                <CardDescription>
                  Control real-time portal notifications and optional email adapter readiness.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-4 text-sm">
                {prefs && (
                  <>
                    <label className="flex items-center justify-between rounded-xl border border-[#E6DFFF] bg-[#FAF9FF] px-4 py-3">
                      <span className="text-xs font-medium text-[#17152C]">In-App Notifications</span>
                      <input
                        type="checkbox"
                        checked={prefs.in_app_enabled}
                        onChange={(e) => setPrefs({ ...prefs, in_app_enabled: e.target.checked })}
                        className="h-4 w-4"
                      />
                    </label>
                    <label className="flex items-center justify-between rounded-xl border border-[#E6DFFF] bg-[#FAF9FF] px-4 py-3">
                      <span className="text-xs font-medium text-[#17152C]">Email Notifications (Adapter Ready)</span>
                      <input
                        type="checkbox"
                        checked={prefs.email_enabled}
                        onChange={(e) => setPrefs({ ...prefs, email_enabled: e.target.checked })}
                        className="h-4 w-4"
                      />
                    </label>
                    <Button variant="primary" size="sm" loading={savingPrefs} onClick={() => void savePrefs()}>
                      Save Preferences
                    </Button>
                  </>
                )}
              </CardContent>
            </Card>
          </div>

          {isAdmin && <AIProviderGatewayManager />}
        </div>
      )}
    </div>
  );
}
