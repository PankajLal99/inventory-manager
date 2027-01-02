import { FormEvent, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Building2, Copy, Mail, Play, Power, Plus } from 'lucide-react';

import { auth } from '../../lib/auth';
import { platformApi } from '../../lib/api';
import { useToast } from '../../lib/toast';
import Button from '../../components/ui/Button';
import Input from '../../components/ui/Input';

interface Tenant {
  id: string;
  name: string;
  slug: string;
  short_code: string;
  timezone: string;
  currency: string;
  is_active: boolean;
  onboarding_started_at?: string | null;
  activated_at?: string | null;
  deboarded_at?: string | null;
}

const tenantRows = (payload: any): Tenant[] =>
  Array.isArray(payload) ? payload : payload?.results || [];

export default function PlatformTenants() {
  const user = auth.getUser('main');
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [newTenant, setNewTenant] = useState({
    name: '',
    slug: '',
    short_code: '',
    timezone: 'Asia/Kolkata',
  });
  const [inviteTenant, setInviteTenant] = useState<Tenant | null>(null);
  const [invite, setInvite] = useState({
    email: '',
    role_name: 'TenantAdmin',
    is_tenant_admin: true,
  });
  const [invitationUrl, setInvitationUrl] = useState('');

  const tenantsQuery = useQuery({
    queryKey: ['platform-tenants'],
    queryFn: () => platformApi.listTenants().then((response) => tenantRows(response.data)),
    enabled: Boolean(user?.is_superuser),
  });

  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: ['platform-tenants'] });

  const createTenant = useMutation({
    mutationFn: () => platformApi.createTenant(newTenant),
    onSuccess: () => {
      setNewTenant({ name: '', slug: '', short_code: '', timezone: 'Asia/Kolkata' });
      toast('Tenant onboarding started', 'success');
      void refresh();
    },
    onError: (error: any) => {
      toast(error?.response?.data?.detail || 'Could not create tenant', 'error');
    },
  });

  const tenantAction = useMutation({
    mutationFn: ({ id, activate }: { id: string; activate: boolean }) =>
      activate
        ? platformApi.activateTenant(id)
        : platformApi.deboardTenant(id),
    onSuccess: () => {
      toast('Tenant state updated', 'success');
      void refresh();
    },
    onError: () => toast('Could not update tenant state', 'error'),
  });

  const createInvitation = useMutation({
    mutationFn: () =>
      platformApi.createInvitation(inviteTenant!.id, invite),
    onSuccess: (response) => {
      const token = response.data.token;
      setInvitationUrl(
        `${window.location.origin}/accept-invitation?token=${encodeURIComponent(token)}`,
      );
      toast('Invitation created', 'success');
    },
    onError: () => toast('Could not create invitation', 'error'),
  });

  if (!user?.is_superuser) {
    return (
      <div className="p-8">
        <div className="rounded-xl border border-amber-200 bg-amber-50 p-6 text-amber-900">
          Platform administration is restricted to platform operators.
        </div>
      </div>
    );
  }

  const submitTenant = (event: FormEvent) => {
    event.preventDefault();
    createTenant.mutate();
  };

  return (
    <div className="p-6 space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Tenant onboarding</h1>
        <p className="text-sm text-slate-500">
          Create, activate, suspend, and invite tenant administrators.
        </p>
      </div>

      <form
        onSubmit={submitTenant}
        className="grid gap-4 rounded-2xl border border-slate-200 bg-white p-6 md:grid-cols-5"
      >
        <Input
          placeholder="Workspace name"
          value={newTenant.name}
          onChange={(event) => setNewTenant({ ...newTenant, name: event.target.value })}
          required
        />
        <Input
          placeholder="workspace-slug"
          value={newTenant.slug}
          onChange={(event) => setNewTenant({ ...newTenant, slug: event.target.value })}
          required
        />
        <Input
          placeholder="Short code"
          value={newTenant.short_code}
          onChange={(event) => setNewTenant({ ...newTenant, short_code: event.target.value })}
        />
        <Input
          placeholder="Timezone"
          value={newTenant.timezone}
          onChange={(event) => setNewTenant({ ...newTenant, timezone: event.target.value })}
          required
        />
        <Button type="submit" disabled={createTenant.isPending}>
          <Plus className="h-4 w-4" />
          Create tenant
        </Button>
      </form>

      <div className="grid gap-4 lg:grid-cols-2">
        {tenantRows(tenantsQuery.data).map((tenant) => (
          <section
            key={tenant.id}
            className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm"
          >
            <div className="flex items-start justify-between gap-4">
              <div className="flex items-center gap-3">
                <Building2 className="h-6 w-6 text-indigo-600" />
                <div>
                  <h2 className="font-semibold text-slate-900">{tenant.name}</h2>
                  <p className="text-xs text-slate-500">
                    {tenant.slug} · {tenant.short_code}
                  </p>
                </div>
              </div>
              <span
                className={`rounded-full px-3 py-1 text-xs font-semibold ${
                  tenant.is_active
                    ? 'bg-emerald-100 text-emerald-700'
                    : 'bg-slate-100 text-slate-600'
                }`}
              >
                {tenant.is_active ? 'Active' : 'Suspended'}
              </span>
            </div>

            <div className="mt-5 flex flex-wrap gap-2">
              <Button
                variant={tenant.is_active ? 'secondary' : 'primary'}
                disabled={tenantAction.isPending}
                onClick={() =>
                  tenantAction.mutate({ id: tenant.id, activate: !tenant.is_active })
                }
              >
                {tenant.is_active ? <Power className="h-4 w-4" /> : <Play className="h-4 w-4" />}
                {tenant.is_active ? 'Suspend' : 'Activate'}
              </Button>
              <Button
                variant="secondary"
                onClick={() => {
                  setInviteTenant(tenant);
                  setInvitationUrl('');
                }}
              >
                <Mail className="h-4 w-4" />
                Invite administrator
              </Button>
            </div>
          </section>
        ))}
      </div>

      {inviteTenant && (
        <div className="rounded-2xl border border-indigo-200 bg-indigo-50 p-6">
          <h2 className="font-semibold text-slate-900">
            Invite administrator for {inviteTenant.name}
          </h2>
          <div className="mt-4 grid gap-3 md:grid-cols-3">
            <Input
              type="email"
              placeholder="owner@example.com"
              value={invite.email}
              onChange={(event) => setInvite({ ...invite, email: event.target.value })}
            />
            <Input
              placeholder="Role name"
              value={invite.role_name}
              onChange={(event) => setInvite({ ...invite, role_name: event.target.value })}
            />
            <Button
              disabled={!invite.email || createInvitation.isPending}
              onClick={() => createInvitation.mutate()}
            >
              Create invitation
            </Button>
          </div>
          {invitationUrl && (
            <div className="mt-4 flex items-center gap-2 rounded-lg bg-white p-3">
              <code className="min-w-0 flex-1 truncate text-xs text-slate-600">
                {invitationUrl}
              </code>
              <Button
                variant="secondary"
                onClick={() => {
                  void navigator.clipboard.writeText(invitationUrl);
                  toast('Invitation link copied', 'success');
                }}
              >
                <Copy className="h-4 w-4" />
                Copy
              </Button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
