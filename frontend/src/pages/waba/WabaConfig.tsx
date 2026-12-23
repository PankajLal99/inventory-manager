import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { MessageCircle, Plus, Save, ShieldCheck, Trash2 } from 'lucide-react';
import { wabaApi } from '../../lib/api';
import { toast } from '../../lib/toast';
import { auth } from '../../lib/auth';
import PageHeader from '../../components/ui/PageHeader';
import Card from '../../components/ui/Card';
import Button from '../../components/ui/Button';
import Input from '../../components/ui/Input';
import Select from '../../components/ui/Select';
import LoadingState from '../../components/ui/LoadingState';
import ErrorState from '../../components/ui/ErrorState';

interface CustomRule {
  id: string;
  name: string;
  trigger: string;
  users: string;
  target_tag: string;
  quantity_only: boolean;
  include_caption: boolean;
  enabled: boolean;
}

export default function WabaConfig() {
  const queryClient = useQueryClient();
  const user = auth.getUser();
  const isAdmin = Boolean(user?.is_superuser || (user?.groups || []).some((g: string) => String(g).includes('Admin')));

  const { data, isLoading, error } = useQuery({
    queryKey: ['waba-config'],
    queryFn: async () => (await wabaApi.config.get()).data,
  });

  const [newRule, setNewRule] = useState({
    name: '',
    trigger: 'pos_credit',
    users: 'All POS users',
    target_tag: 'credit_invoice',
    quantity_only: false,
    include_caption: false,
  });
  const [wholesaleUsersDraft, setWholesaleUsersDraft] = useState<string | null>(null);
  const [routingTagsDraft, setRoutingTagsDraft] = useState<Record<string, string> | null>(null);

  const updateMutation = useMutation({
    mutationFn: (payload: { is_enabled?: boolean; rules?: Record<string, any> }) =>
      wabaApi.config.update(payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['waba-config'] });
      toast('WABA Config updated', 'success');
    },
    onError: (err: any) => {
      toast(err?.response?.data?.detail || 'Failed to update WABA Config', 'error');
    },
  });

  if (isLoading) return <LoadingState message="Loading WABA Config & Matching Rules..." />;
  if (error || !data) return <ErrorState message="Failed to load WABA Config" />;

  const rules = data.rules || {};
  const customRules: CustomRule[] = Array.isArray(rules.custom_rules) ? rules.custom_rules : [];
  const wholesaleUsersValue =
    wholesaleUsersDraft !== null
      ? wholesaleUsersDraft
      : Array.isArray(rules.pending_wholesale_usernames)
      ? rules.pending_wholesale_usernames.join(', ')
      : 'wholesale, wholesale1, wholesale2';

  const toggleFlag = (key: string, currentVal: boolean) => {
    if (!isAdmin) return;
    updateMutation.mutate({ rules: { [key]: !currentVal } });
  };

  const toggleRuleEnabled = (ruleId: string) => {
    if (!isAdmin) return;
    const updated = customRules.map((r) => (r.id === ruleId ? { ...r, enabled: !r.enabled } : r));
    updateMutation.mutate({ rules: { custom_rules: updated } });
  };

  const deleteRule = (ruleId: string) => {
    if (!isAdmin) return;
    const updated = customRules.filter((r) => r.id !== ruleId);
    updateMutation.mutate({ rules: { custom_rules: updated } });
  };

  const addCustomRule = () => {
    if (!isAdmin || !newRule.name.trim()) return;
    const rule: CustomRule = {
      id: `custom-${Date.now()}`,
      name: newRule.name.trim(),
      trigger: newRule.trigger,
      users: newRule.users.trim() || 'All users',
      target_tag: newRule.target_tag,
      quantity_only: newRule.quantity_only,
      include_caption: newRule.include_caption,
      enabled: true,
    };
    updateMutation.mutate({ rules: { custom_rules: [...customRules, rule] } });
    setNewRule({
      name: '',
      trigger: 'pos_credit',
      users: 'All POS users',
      target_tag: 'credit_invoice',
      quantity_only: false,
      include_caption: false,
    });
  };

  const saveWholesaleUsers = () => {
    if (!isAdmin) return;
    const list = wholesaleUsersValue
      .split(',')
      .map((s: string) => s.trim())
      .filter(Boolean);
    updateMutation.mutate({ rules: { pending_wholesale_usernames: list } });
    setWholesaleUsersDraft(null);
  };

  const TRIGGER_OPTIONS = [
    { value: 'pos_credit', label: 'POS Credit Bill', desc: 'When a POS invoice is marked Credit' },
    { value: 'pos_pending', label: 'POS Pending Bill', desc: 'When a POS invoice is saved as Pending' },
    { value: 'replacement_pos', label: 'Replacement POS', desc: 'When a Replacement POS bill is created' },
    { value: 'repair_credit', label: 'Repair Credit Bill', desc: 'When a Repair invoice is marked Credit' },
    { value: 'credit_invoice_created', label: 'Credit Invoice Photo', desc: 'When a Credit Invoice PNG is uploaded' },
    { value: 'credit_ledger_statement', label: 'Credit Ledger Statement', desc: 'When a Customer Credit Ledger PNG is sent' },
    { value: 'payment_send_ledger', label: 'Payment Send Ledger', desc: 'When Send to Bills Group is clicked in Payments' },
    { value: 'internal_ledger_cash_upi', label: 'Staff Cash / UPI / Mix Entry', desc: 'When an Internal Ledger Cash/UPI/Mix entry is saved' },
    { value: 'attendance_checkin_out', label: 'Attendance Check-In / Out', desc: 'When an MT Employee punches in or out' },
    { value: 'payment_reminder', label: 'Payment Reminder', desc: 'When a due/overdue payment reminder is dispatched' },
    { value: 'morning_stock_broadcast', label: '10:00 AM Stock Broadcast', desc: 'Daily morning category & brand stock update' },
    { value: 'nightly_auto_pending', label: '11:45 PM Auto-Pending', desc: 'Nightly unattended Pending bills (Qty Only)' },
    { value: 'nightly_auto_ledger', label: '11:45 PM Auto-Ledger', desc: 'Nightly unattended Credit Ledger statements' },
  ];

  const purposeOptionsMap: Record<string, { label?: string; description?: string }> =
    rules.purpose_options && typeof rules.purpose_options === 'object' ? rules.purpose_options : {};

  const dynamicTagOptions = [
    { value: 'credit_invoice', label: purposeOptionsMap.credit_invoice?.label || 'CREDIT BILLS' },
    { value: 'ledger', label: purposeOptionsMap.ledger?.label || 'LEDGER' },
    { value: 'mt_group', label: purposeOptionsMap.mt_group?.label || 'MT GROUP PENDING BILLS' },
    { value: 'salary', label: purposeOptionsMap.salary?.label || 'STAFF PAYMENT CASH OR UPI' },
    { value: 'attendance_checkin', label: purposeOptionsMap.attendance_checkin?.label || 'STAFF ATTENDANCE MSGS' },
    { value: 'payment_reminder', label: purposeOptionsMap.payment_reminder?.label || 'Payment Reminders' },
    { value: 'stock_update', label: purposeOptionsMap.stock_update?.label || 'Daily Stock Updates (10 AM)' },
    { value: 'general', label: purposeOptionsMap.general?.label || 'General' },
    ...Object.entries(purposeOptionsMap)
      .filter(
        ([k, v]) =>
          ![
            'credit_invoice',
            'ledger',
            'mt_group',
            'salary',
            'attendance_checkin',
            'payment_reminder',
            'stock_update',
            'general',
          ].includes(k) && v?.label,
      )
      .map(([k, v]) => ({ value: k, label: String(v.label) })),
  ];

  const ROUTING_CATEGORIES = [
    { key: 'invoice', label: 'Credit / POS / Repair Invoices' },
    { key: 'ledger', label: 'Credit Ledger Statements' },
    { key: 'mt_group', label: 'Pending Bills & Replacement (MT Group)' },
    { key: 'attendance', label: 'Attendance Check-In / Out' },
    { key: 'salary', label: 'Staff Cash / UPI / Salary' },
    { key: 'reminder', label: 'Payment Reminders' },
    { key: 'stock', label: '10 AM Stock Broadcasts' },
  ];
  const routingTagsObj = rules.routing_tags || {};
  const getRoutingTagText = (catKey: string) => {
    if (routingTagsDraft && catKey in routingTagsDraft) return routingTagsDraft[catKey];
    const val = routingTagsObj[catKey];
    return Array.isArray(val) ? val.join(', ') : String(val || '');
  };
  const saveRoutingTags = () => {
    if (!isAdmin || !routingTagsDraft) return;
    const next: Record<string, string[]> = {};
    for (const cat of ROUTING_CATEGORIES) {
      const txt = getRoutingTagText(cat.key);
      next[cat.key] = txt
        .split(',')
        .map((s) => s.trim().toLowerCase())
        .filter(Boolean);
    }
    updateMutation.mutate({ rules: { routing_tags: next } });
    setRoutingTagsDraft(null);
  };

  return (
    <div className="space-y-6 max-w-6xl mx-auto">
      <PageHeader
        title={`WABA Config & Matching — ${data.tenant_name || 'Manish Traders'}`}
        subtitle="Control WhatsApp group routing, guardrails, and automated bill/ledger matching rules."
      />

      <Card className="p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="flex items-start gap-3">
          <div className="p-2.5 rounded-lg bg-emerald-50 text-emerald-700">
            <MessageCircle className="h-5 w-5" />
          </div>
          <div>
            <h3 className="text-sm font-semibold text-gray-900">Automated WhatsApp Routing</h3>
            <p className="text-xs text-gray-500 mt-0.5">
              Master switch for POS, Replacement POS, Repairing, Payments, and 11:45 PM automated dispatches.
            </p>
          </div>
        </div>
        <Button
          variant={data.is_enabled ? 'primary' : 'outline'}
          size="sm"
          disabled={!isAdmin || updateMutation.isPending}
          onClick={() => updateMutation.mutate({ is_enabled: !data.is_enabled })}
        >
          {data.is_enabled ? 'Enabled' : 'Paused'}
        </Button>
      </Card>

      <Card className="p-5 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-gray-900">Dynamic Event → Group Tags</h3>
            <p className="text-xs text-gray-500 mt-0.5">
              Control which WhatsApp group tags (comma-separated) receive each type of automated message.
            </p>
          </div>
          {isAdmin && (
            <Button
              size="sm"
              variant="outline"
              disabled={updateMutation.isPending || routingTagsDraft === null}
              onClick={saveRoutingTags}
              className="gap-1.5"
            >
              <Save className="h-4 w-4" />
              Save Routing Tags
            </Button>
          )}
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {ROUTING_CATEGORIES.map((cat) => (
            <div key={cat.key} className="space-y-1">
              <Input
                label={cat.label}
                value={getRoutingTagText(cat.key)}
                disabled={!isAdmin}
                onChange={(e) => {
                  const base: Record<string, string> = {};
                  ROUTING_CATEGORIES.forEach((c) => {
                    base[c.key] = getRoutingTagText(c.key);
                  });
                  base[cat.key] = e.target.value;
                  setRoutingTagsDraft(base);
                }}
                placeholder="comma-separated tags"
              />
              {isAdmin && (
                <div className="flex flex-wrap gap-1">
                  {dynamicTagOptions.map((opt) => {
                    const currentList = getRoutingTagText(cat.key)
                      .split(',')
                      .map((s) => s.trim().toLowerCase())
                      .filter(Boolean);
                    const active = currentList.includes(opt.value.toLowerCase());
                    return (
                      <button
                        key={opt.value}
                        type="button"
                        onClick={() => {
                          const nextList = active
                            ? currentList.filter((t) => t !== opt.value.toLowerCase())
                            : [...currentList, opt.value.toLowerCase()];
                          const base: Record<string, string> = {};
                          ROUTING_CATEGORIES.forEach((c) => {
                            base[c.key] = getRoutingTagText(c.key);
                          });
                          base[cat.key] = nextList.join(', ');
                          setRoutingTagsDraft(base);
                        }}
                        className={`rounded-full px-2 py-0.5 text-[10px] font-medium border transition-colors ${
                          active
                            ? 'bg-emerald-50 text-emerald-700 border-emerald-300'
                            : 'bg-gray-50 text-gray-500 border-gray-200 hover:bg-gray-100'
                        }`}
                        title={`Tag key: ${opt.value}`}
                      >
                        {active ? '✓ ' : '+ '}
                        {opt.label}
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          ))}
        </div>
      </Card>

      <Card className="p-5 space-y-4">
        <div className="flex items-center gap-2">
          <ShieldCheck className="h-4 w-4 text-blue-600" />
          <h3 className="text-sm font-semibold text-gray-900">Safety &amp; Matching Guardrails</h3>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
          {[
            { key: 'group_only_no_1to1', label: 'Group-Only Dispatch (Block all 1-to-1 personal DMs)' },
            { key: 'no_auto_join_groups', label: 'Never Auto-Join Groups (Skip if not already a member)' },
            { key: 'pending_wholesale_only', label: 'Auto-Pending only for Wholesale POS users (Exclude Counter)' },
            { key: 'replacement_pos_enabled', label: 'Replacement POS Routing (Pending → MT Group / Instant → Bills)' },
            { key: 'repair_direct_credit', label: 'Repairing Credit → Bills Group (No Pending)' },
            { key: 'nightly_auto_pending', label: '11:45 PM Unattended Auto-Pending (Quantity Only)' },
            { key: 'nightly_auto_ledger', label: '11:45 PM Auto-Ledger (With Short Balance Caption)' },
          ].map((item) => {
            const active = Boolean(rules[item.key]);
            return (
              <label
                key={item.key}
                className="flex items-center justify-between rounded-lg border border-gray-200 px-3.5 py-2.5 bg-gray-50/60"
              >
                <span className="font-medium text-gray-800">{item.label}</span>
                <input
                  type="checkbox"
                  checked={active}
                  disabled={!isAdmin || updateMutation.isPending}
                  onChange={() => toggleFlag(item.key, active)}
                  className="h-4 w-4 rounded border-gray-300 text-blue-600 cursor-pointer"
                />
              </label>
            );
          })}
        </div>

        <div className="pt-2 border-t border-gray-100 flex flex-col sm:flex-row items-end gap-3">
          <div className="flex-1 w-full">
            <Input
              label="Wholesale Auto-Pending Usernames (comma-separated)"
              value={wholesaleUsersValue}
              disabled={!isAdmin}
              onChange={(e) => setWholesaleUsersDraft(e.target.value)}
              placeholder="wholesale, wholesale1, wholesale2"
            />
          </div>
          {isAdmin && (
            <Button
              size="sm"
              variant="outline"
              disabled={updateMutation.isPending || wholesaleUsersDraft === null}
              onClick={saveWholesaleUsers}
              className="gap-1.5"
            >
              <Save className="h-4 w-4" />
              Save Usernames
            </Button>
          )}
        </div>
      </Card>

      <Card className="p-5 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-gray-900">Dynamic Event → Group Tags</h3>
            <p className="text-xs text-gray-500 mt-0.5">
              Control which WhatsApp group tags (comma-separated) receive each type of automated message.
            </p>
          </div>
          {isAdmin && (
            <Button
              size="sm"
              variant="outline"
              disabled={updateMutation.isPending || routingTagsDraft === null}
              onClick={saveRoutingTags}
              className="gap-1.5"
            >
              <Save className="h-4 w-4" />
              Save Routing Tags
            </Button>
          )}
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {ROUTING_CATEGORIES.map((cat) => (
            <div key={cat.key} className="space-y-1">
              <Input
                label={cat.label}
                value={getRoutingTagText(cat.key)}
                disabled={!isAdmin}
                onChange={(e) => {
                  const base: Record<string, string> = {};
                  ROUTING_CATEGORIES.forEach((c) => {
                    base[c.key] = getRoutingTagText(c.key);
                  });
                  base[cat.key] = e.target.value;
                  setRoutingTagsDraft(base);
                }}
                placeholder="comma-separated tags"
              />
              {isAdmin && (
                <div className="flex flex-wrap gap-1">
                  {dynamicTagOptions.map((opt) => {
                    const currentList = getRoutingTagText(cat.key)
                      .split(',')
                      .map((s) => s.trim().toLowerCase())
                      .filter(Boolean);
                    const active = currentList.includes(opt.value.toLowerCase());
                    return (
                      <button
                        key={opt.value}
                        type="button"
                        onClick={() => {
                          const nextList = active
                            ? currentList.filter((t) => t !== opt.value.toLowerCase())
                            : [...currentList, opt.value.toLowerCase()];
                          const base: Record<string, string> = {};
                          ROUTING_CATEGORIES.forEach((c) => {
                            base[c.key] = getRoutingTagText(c.key);
                          });
                          base[cat.key] = nextList.join(', ');
                          setRoutingTagsDraft(base);
                        }}
                        className={`rounded-full px-2 py-0.5 text-[10px] font-medium border transition-colors ${
                          active
                            ? 'bg-emerald-50 text-emerald-700 border-emerald-300'
                            : 'bg-gray-50 text-gray-500 border-gray-200 hover:bg-gray-100'
                        }`}
                        title={`Tag key: ${opt.value}`}
                      >
                        {active ? '✓ ' : '+ '}
                        {opt.label}
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          ))}
        </div>
      </Card>

      <Card className="p-5 space-y-4">
        <h3 className="text-sm font-semibold text-gray-900">Active Matching Rules ({customRules.length})</h3>
        <div className="overflow-x-auto rounded-lg border border-gray-200">
          <table className="min-w-full divide-y divide-gray-200 text-xs">
            <thead className="bg-gray-50 text-left font-semibold text-gray-600">
              <tr>
                <th className="px-3 py-2.5">Rule Name</th>
                <th className="px-3 py-2.5">Trigger</th>
                <th className="px-3 py-2.5">Applies To</th>
                <th className="px-3 py-2.5">Target Tag</th>
                <th className="px-3 py-2.5">Format</th>
                <th className="px-3 py-2.5 text-right">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100 bg-white">
              {customRules.map((rule) => (
                <tr key={rule.id}>
                  <td className="px-3 py-2.5 font-semibold text-gray-900">{rule.name}</td>
                  <td className="px-3 py-2.5 font-mono text-gray-600">{rule.trigger}</td>
                  <td className="px-3 py-2.5 text-gray-700">{rule.users}</td>
                  <td className="px-3 py-2.5">
                    <span className="rounded-full bg-blue-50 px-2 py-0.5 text-[11px] font-medium text-blue-700 border border-blue-200">
                      {rule.target_tag}
                    </span>
                  </td>
                  <td className="px-3 py-2.5 text-gray-600">
                    {rule.quantity_only ? 'Qty Only PNG' : 'Full PNG'}{' '}
                    {rule.include_caption ? '+ Caption' : '(Image Only)'}
                  </td>
                  <td className="px-3 py-2.5 text-right">
                    <div className="inline-flex items-center gap-2">
                      <button
                        type="button"
                        disabled={!isAdmin || updateMutation.isPending}
                        onClick={() => toggleRuleEnabled(rule.id)}
                        className={`px-2.5 py-1 rounded-full text-[11px] font-semibold ${
                          rule.enabled
                            ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                            : 'bg-gray-100 text-gray-500 border border-gray-300'
                        }`}
                      >
                        {rule.enabled ? 'Active' : 'Off'}
                      </button>
                      {isAdmin && rule.id.startsWith('custom-') && (
                        <button
                          type="button"
                          onClick={() => deleteRule(rule.id)}
                          className="text-red-500 hover:text-red-700 p-1"
                          title="Delete rule"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {isAdmin && (
          <div className="rounded-lg border border-gray-200 bg-gray-50 p-4 space-y-3">
            <div>
              <h4 className="text-xs font-semibold text-gray-800">+ Define New Matching Rule / Trigger</h4>
              <p className="text-[11px] text-gray-500 mt-0.5">
                Choose <strong>Trigger</strong> (when an action happens) → <strong>Target Group Tag</strong> (which WhatsApp groups receive it) → <strong>Format</strong> (Full vs Qty Only).
              </p>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-4 gap-3">
              <Input
                label="Rule Name"
                value={newRule.name}
                onChange={(e) => setNewRule((r) => ({ ...r, name: e.target.value }))}
                placeholder="e.g. Counter Credit → Bills"
              />
              <div>
                <Select
                  label="Trigger"
                  value={newRule.trigger}
                  onChange={(e) => setNewRule((r) => ({ ...r, trigger: e.target.value }))}
                >
                  {TRIGGER_OPTIONS.map((t) => (
                    <option key={t.value} value={t.value}>
                      {t.label}
                    </option>
                  ))}
                </Select>
                <p className="mt-1 text-[10px] text-gray-500">
                  {TRIGGER_OPTIONS.find((t) => t.value === newRule.trigger)?.desc}
                </p>
              </div>
              <Input
                label="Applies To (Users)"
                value={newRule.users}
                onChange={(e) => setNewRule((r) => ({ ...r, users: e.target.value }))}
                placeholder="All POS users"
              />
              <Select
                label="Target Group Tag"
                value={newRule.target_tag}
                onChange={(e) => setNewRule((r) => ({ ...r, target_tag: e.target.value }))}
              >
                {dynamicTagOptions.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label} ({opt.value})
                  </option>
                ))}
              </Select>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-4 text-xs text-gray-700">
                <label className="flex items-center gap-1.5">
                  <input
                    type="checkbox"
                    checked={newRule.quantity_only}
                    onChange={(e) => setNewRule((r) => ({ ...r, quantity_only: e.target.checked }))}
                  />
                  Quantity Only (Hide Rates)
                </label>
                <label className="flex items-center gap-1.5">
                  <input
                    type="checkbox"
                    checked={newRule.include_caption}
                    onChange={(e) => setNewRule((r) => ({ ...r, include_caption: e.target.checked }))}
                  />
                  Include Caption
                </label>
              </div>
              <Button
                size="sm"
                disabled={!newRule.name.trim() || updateMutation.isPending}
                onClick={addCustomRule}
                className="gap-1.5"
              >
                <Plus className="h-4 w-4" />
                Add Rule
              </Button>
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}
