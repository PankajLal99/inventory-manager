import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ChevronDown, ChevronRight, GitBranch, MessageCircle, Plus, Save, Search, ShieldCheck, Trash2, X } from 'lucide-react';
import { ALL_TRIGGERS, TRIGGER_TREE } from './triggerCatalog';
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
  const [creditLedgerUsersDraft, setCreditLedgerUsersDraft] = useState<string | null>(null);
  const [creditLedgerStartDateDraft, setCreditLedgerStartDateDraft] = useState<string | null>(null);
  const [routingTagsDraft, setRoutingTagsDraft] = useState<Record<string, string> | null>(null);
  const [messageTemplatesDraft, setMessageTemplatesDraft] = useState<Record<string, string> | null>(null);
  const [triggerSearch, setTriggerSearch] = useState('');
  const [showTriggerTree, setShowTriggerTree] = useState(true);
  const [expandedModules, setExpandedModules] = useState<Record<string, boolean>>({
    'POS & Billing': true,
    'Credit, Payments & Ledgers': true,
  });

  const filteredTriggerTree = useMemo(() => {
    const q = triggerSearch.trim().toLowerCase();
    if (!q) return TRIGGER_TREE;
    return TRIGGER_TREE.map((mod) => ({
      ...mod,
      entities: mod.entities
        .map((ent) => ({
          ...ent,
          triggers: ent.triggers.filter(
            (t) =>
              t.key.toLowerCase().includes(q) ||
              t.label.toLowerCase().includes(q) ||
              t.description.toLowerCase().includes(q) ||
              t.action.toLowerCase().includes(q) ||
              ent.entity.toLowerCase().includes(q) ||
              mod.module.toLowerCase().includes(q),
          ),
        }))
        .filter((ent) => ent.triggers.length > 0),
    })).filter((mod) => mod.entities.length > 0);
  }, [triggerSearch]);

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
  const creditLedgerUsersValue =
    creditLedgerUsersDraft !== null
      ? creditLedgerUsersDraft
      : Array.isArray(rules.credit_ledger_sync_usernames)
      ? rules.credit_ledger_sync_usernames.join(', ')
      : 'wholesale, wholesale1, wholesale2, counter1, counter2, manishtraders, sunny';
  const creditLedgerStartDateValue =
    creditLedgerStartDateDraft !== null
      ? creditLedgerStartDateDraft
      : String(rules.credit_ledger_sync_start_date || '2026-12-23');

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

  const saveCreditLedgerSync = () => {
    if (!isAdmin) return;
    const list = creditLedgerUsersValue
      .split(',')
      .map((s: string) => s.trim().toLowerCase())
      .filter(Boolean);
    const startDate = creditLedgerStartDateValue.trim() || '2026-12-23';
    updateMutation.mutate({
      rules: {
        credit_ledger_sync_usernames: list,
        credit_ledger_sync_start_date: startDate,
      },
    });
    setCreditLedgerUsersDraft(null);
    setCreditLedgerStartDateDraft(null);
  };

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

  const routingTagsObj = rules.routing_tags || {};
  const DEFAULT_ROUTING_CATEGORY_LABELS: Record<string, { purposeKey?: string; fallback: string }> = {
    invoice: { purposeKey: 'credit_invoice', fallback: 'Credit / POS / Repair Invoices' },
    ledger: { purposeKey: 'ledger', fallback: 'Credit Ledger Statements' },
    mt_group: { purposeKey: 'mt_group', fallback: 'Pending Bills & Replacement (MT Group)' },
    attendance: { purposeKey: 'attendance_checkin', fallback: 'Attendance Check-In / Out' },
    salary: { purposeKey: 'salary', fallback: 'Staff Cash / UPI / Salary' },
    reminder: { purposeKey: 'payment_reminder', fallback: 'Payment Reminders' },
    stock: { purposeKey: 'stock_update', fallback: '10 AM Stock Broadcasts' },
  };
  const BUILTIN_PURPOSE_KEYS = new Set([
    'credit_invoice',
    'ledger',
    'mt_group',
    'salary',
    'attendance_checkin',
    'payment_reminder',
    'stock_update',
    'general',
  ]);
  const dynamicCategoryKeys = Array.from(
    new Set([
      ...Object.keys(DEFAULT_ROUTING_CATEGORY_LABELS),
      ...Object.keys(routingTagsObj),
      ...Object.keys(purposeOptionsMap).filter((k) => !BUILTIN_PURPOSE_KEYS.has(k)),
    ]),
  );
  const ROUTING_CATEGORIES = dynamicCategoryKeys.map((key) => {
    const meta = DEFAULT_ROUTING_CATEGORY_LABELS[key];
    const label =
      (meta?.purposeKey && purposeOptionsMap[meta.purposeKey]?.label) ||
      purposeOptionsMap[key]?.label ||
      meta?.fallback ||
      key.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
    return { key, label };
  });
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
            { key: 'credit_ledger_sync_enabled', label: 'Auto-Sync POS Credit Invoices → Credit Ledger' },
            { key: 'credit_ledger_sync_all_users', label: 'Credit Ledger Sync: Allow ALL POS Users' },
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

        <div className="pt-2 border-t border-gray-100 grid grid-cols-1 sm:grid-cols-12 items-end gap-3">
          <div className="sm:col-span-7">
            <Input
              label="Credit Ledger Sync Usernames (POS → Credit Ledger, comma-separated)"
              value={creditLedgerUsersValue}
              disabled={!isAdmin || Boolean(rules.credit_ledger_sync_all_users)}
              onChange={(e) => setCreditLedgerUsersDraft(e.target.value)}
              placeholder="wholesale, wholesale1, wholesale2, counter1, counter2, manishtraders"
            />
          </div>
          <div className="sm:col-span-3">
            <Input
              label="Sync Start Date (YYYY-MM-DD)"
              type="date"
              value={creditLedgerStartDateValue}
              disabled={!isAdmin}
              onChange={(e) => setCreditLedgerStartDateDraft(e.target.value)}
            />
          </div>
          {isAdmin && (
            <div className="sm:col-span-2 flex justify-end">
              <Button
                size="sm"
                variant="outline"
                disabled={
                  updateMutation.isPending ||
                  (creditLedgerUsersDraft === null && creditLedgerStartDateDraft === null)
                }
                onClick={saveCreditLedgerSync}
                className="gap-1.5 w-full sm:w-auto"
              >
                <Save className="h-4 w-4" />
                Save Ledger Sync
              </Button>
            </div>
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
              {customRules.map((rule) => {
                const tagDisplay =
                  dynamicTagOptions.find((o) => o.value === rule.target_tag)?.label || rule.target_tag;
                const triggerObj = ALL_TRIGGERS.find((t) => t.key === rule.trigger);
                return (
                <tr key={rule.id}>
                  <td className="px-3 py-2.5 font-semibold text-gray-900">{rule.name}</td>
                  <td className="px-3 py-2.5 text-gray-700">
                    <div className="font-medium">{triggerObj?.label || rule.trigger}</div>
                    {triggerObj && <div className="font-mono text-[10px] text-gray-400">{rule.trigger}</div>}
                  </td>
                  <td className="px-3 py-2.5 text-gray-700">{rule.users}</td>
                  <td className="px-3 py-2.5">
                    <span
                      className="rounded-full bg-blue-50 px-2.5 py-0.5 text-[11px] font-medium text-blue-700 border border-blue-200"
                      title={rule.target_tag}
                    >
                      {tagDisplay}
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
                );
              })}
            </tbody>
          </table>
        </div>

        {isAdmin && (
          <div className="rounded-lg border border-gray-200 bg-gray-50 p-4 space-y-4">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
              <div>
                <h4 className="text-xs font-semibold text-gray-800">+ Define New Matching Rule / Trigger</h4>
                <p className="text-[11px] text-gray-500 mt-0.5">
                  Search any action in the <strong>Trigger Architecture Tree</strong> below (e.g. purchase delete, product edit, customer save), pick a <strong>Target Group Tag</strong>, and save.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setShowTriggerTree((v) => !v)}
                className="inline-flex items-center gap-1.5 text-xs font-semibold text-blue-600 hover:underline self-start sm:self-auto"
              >
                <GitBranch className="h-3.5 w-3.5" />
                {showTriggerTree ? 'Hide Trigger Tree' : `Browse All Triggers (${ALL_TRIGGERS.length})`}
              </button>
            </div>

            {showTriggerTree && (
              <div className="rounded-lg border border-gray-200 bg-white p-3 space-y-3">
                <div className="relative">
                  <Search className="h-3.5 w-3.5 text-gray-400 absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    value={triggerSearch}
                    onChange={(e) => setTriggerSearch(e.target.value)}
                    placeholder="Search all website triggers (e.g. purchase delete, product edit, customer save, salary, repair)..."
                    className="w-full rounded-lg border border-gray-200 bg-gray-50 pl-8 pr-8 py-1.5 text-xs focus:bg-white focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-500"
                  />
                  {triggerSearch && (
                    <button
                      type="button"
                      onClick={() => setTriggerSearch('')}
                      className="absolute right-2.5 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>

                <div className="max-h-72 overflow-y-auto space-y-2 pr-1">
                  {filteredTriggerTree.length === 0 ? (
                    <div className="p-3 text-center text-xs text-gray-500">
                      No matching triggers. You can type a custom trigger key below.
                    </div>
                  ) : (
                    filteredTriggerTree.map((mod) => {
                      const isExpanded = Boolean(triggerSearch.trim()) || Boolean(expandedModules[mod.module]);
                      const totalTriggers = mod.entities.reduce((acc, e) => acc + e.triggers.length, 0);
                      return (
                        <div key={mod.module} className="rounded-lg border border-gray-200 overflow-hidden">
                          <button
                            type="button"
                            onClick={() =>
                              setExpandedModules((prev) => ({ ...prev, [mod.module]: !isExpanded }))
                            }
                            className="w-full px-3 py-2 bg-gray-50 hover:bg-gray-100 flex items-center justify-between text-xs font-semibold text-gray-800"
                          >
                            <span className="flex items-center gap-2">
                              {isExpanded ? <ChevronDown className="h-3.5 w-3.5 text-gray-500" /> : <ChevronRight className="h-3.5 w-3.5 text-gray-500" />}
                              <span>{mod.icon}</span>
                              <span>{mod.module}</span>
                            </span>
                            <span className="rounded-full bg-white border border-gray-200 px-2 py-0.5 text-[10px] font-medium text-gray-500">
                              {totalTriggers} triggers
                            </span>
                          </button>

                          {isExpanded && (
                            <div className="p-2.5 space-y-2.5 bg-white">
                              {mod.entities.map((ent) => (
                                <div key={ent.entity} className="space-y-1.5">
                                  <div className="text-[11px] font-semibold text-gray-500 uppercase tracking-wide pl-1">
                                    {ent.entity}
                                  </div>
                                  <div className="flex flex-wrap gap-1.5">
                                    {ent.triggers.map((t) => {
                                      const selected = newRule.trigger === t.key;
                                      const actionStyle =
                                        t.action === 'delete'
                                          ? 'border-red-200 bg-red-50 text-red-700'
                                          : t.action === 'edit'
                                          ? 'border-amber-200 bg-amber-50 text-amber-800'
                                          : t.action === 'create'
                                          ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
                                          : 'border-blue-200 bg-blue-50 text-blue-700';
                                      return (
                                        <button
                                          key={t.key}
                                          type="button"
                                          onClick={() =>
                                            setNewRule((r) => ({
                                              ...r,
                                              trigger: t.key,
                                              name: r.name.trim() ? r.name : t.label,
                                              target_tag: t.suggestedTag || r.target_tag,
                                            }))
                                          }
                                          className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[11px] transition-all ${
                                            selected
                                              ? 'bg-blue-600 text-white border-blue-600 shadow-sm font-semibold'
                                              : 'bg-white text-gray-700 border-gray-200 hover:border-blue-300 hover:bg-blue-50/40'
                                          }`}
                                          title={`${t.description} (${t.key})`}
                                        >
                                          <span
                                            className={`rounded px-1 py-0.2 text-[9px] font-bold uppercase ${
                                              selected ? 'bg-white/20 text-white' : actionStyle
                                            }`}
                                          >
                                            {t.action}
                                          </span>
                                          <span>{t.label}</span>
                                        </button>
                                      );
                                    })}
                                  </div>
                                </div>
                              ))}
                            </div>
                          )}
                        </div>
                      );
                    })
                  )}
                </div>
              </div>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-4 gap-3">
              <Input
                label="Rule Name"
                value={newRule.name}
                onChange={(e) => setNewRule((r) => ({ ...r, name: e.target.value }))}
                placeholder="e.g. Purchase Deleted → MT Group"
              />
              <div>
                <Input
                  label="Selected Trigger Key"
                  value={newRule.trigger}
                  onChange={(e) => setNewRule((r) => ({ ...r, trigger: e.target.value }))}
                  placeholder="e.g. purchase_delete"
                />
                <p className="mt-1 text-[10px] text-gray-500">
                  {ALL_TRIGGERS.find((t) => t.key === newRule.trigger)?.description ||
                    'Custom trigger key'}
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

      {/* Customizable Attendance & Repair Message Templates */}
      {(() => {
        const DEFAULT_TEMPLATES: Record<string, { label: string; placeholders: string; defaultText: string }> = {
          attendance_checkin: {
            label: 'Attendance — Check-In',
            placeholders: '{employee_name}, {employee_code}, {date}, {time}',
            defaultText:
              '✅ *Attendance Check-In — Manish Traders*\n👤 *{employee_name}* ({employee_code})\n📅 Date: {date}\n🕘 Checked In: *{time}*',
          },
          attendance_checkout: {
            label: 'Attendance — Check-Out',
            placeholders: '{employee_name}, {employee_code}, {date}, {time}, {worked_hours}',
            defaultText:
              '🏁 *Attendance Check-Out — Manish Traders*\n👤 *{employee_name}* ({employee_code})\n📅 Date: {date}\n🕒 Checked Out: *{time}*\n⏱️ Worked: {worked_hours} hrs',
          },
          repair_received: {
            label: 'Repair — Received (Registration)',
            placeholders: '{customer_name}, {model_name}, {barcode}, {invoice_number}, {description}, {booking_amount}, {delivery_date}',
            defaultText:
              'Hi *{customer_name}*,\nWe have received your *{model_name}* for repair at Manish Traders.\n🎫 Ticket: *{barcode}*\n🧾 Invoice: #{invoice_number}\n🔧 Issue / Details: {description}\n💰 Booking Amount: Rs. {booking_amount}\n📅 Expected Delivery: {delivery_date}\nWe will keep you updated as your repair progresses.',
          },
          repair_item_added: {
            label: 'Repair — Product / Part Added',
            placeholders: '{customer_name}, {model_name}, {barcode}, {status_label}, {added_items}, {total}',
            defaultText:
              'Hi *{customer_name}*,\nUpdate on your *{model_name}* repair (Ticket: *{barcode}*):\n🛠️ Status: *{status_label}*\n➕ Added: {added_items}\n💵 Updated Total: Rs. {total}',
          },
          repair_work_in_progress: {
            label: 'Repair — Work in Progress',
            placeholders: '{customer_name}, {model_name}, {barcode}, {invoice_number}, {status_label}, {total}',
            defaultText:
              'Hi *{customer_name}*,\nYour *{model_name}* repair (Ticket: *{barcode}*) is now *{status_label}*.\n🧾 Invoice: #{invoice_number}\n💵 Total Amount: Rs. {total}',
          },
          repair_done: {
            label: 'Repair — Done (Ready for Pickup)',
            placeholders: '{customer_name}, {model_name}, {barcode}, {invoice_number}, {status_label}, {total}',
            defaultText:
              'Hi *{customer_name}*,\nYour *{model_name}* repair (Ticket: *{barcode}*) is *{status_label}*!\n🧾 Invoice: #{invoice_number}\n💵 Total Amount: Rs. {total}\n✅ Your device is ready for pickup!',
          },
          repair_delivered: {
            label: 'Repair — Delivered',
            placeholders: '{customer_name}, {model_name}, {barcode}, {invoice_number}, {status_label}, {total}, {delivery_date}',
            defaultText:
              'Hi *{customer_name}*,\nYour *{model_name}* repair (Ticket: *{barcode}*) has been *{status_label}*.\n🧾 Invoice: #{invoice_number}\n💵 Total Amount: Rs. {total}\n📅 Delivery Date: {delivery_date}\n🙏 Thank you for choosing Manish Traders!',
          },
          repair_not_repaired: {
            label: 'Repair — Not Repaired',
            placeholders: '{customer_name}, {model_name}, {barcode}, {invoice_number}, {status_label}',
            defaultText:
              'Hi *{customer_name}*,\nUpdate on your *{model_name}* repair (Ticket: *{barcode}*): Status is *{status_label}*.\n🧾 Invoice: #{invoice_number}',
          },
          repair_cancelled: {
            label: 'Repair — Cancelled',
            placeholders: '{customer_name}, {model_name}, {barcode}, {invoice_number}, {status_label}',
            defaultText:
              'Hi *{customer_name}*,\nYour *{model_name}* repair (Ticket: *{barcode}*) has been *{status_label}*.\n🧾 Invoice: #{invoice_number}',
          },
        };

        const savedTemplates: Record<string, string> = rules.message_templates || {};
        const currentTemplates: Record<string, string> = {};
        Object.keys(DEFAULT_TEMPLATES).forEach((k) => {
          currentTemplates[k] =
            messageTemplatesDraft?.[k] !== undefined
              ? messageTemplatesDraft[k]
              : savedTemplates[k] || DEFAULT_TEMPLATES[k].defaultText;
        });

        const saveTemplates = () => {
          if (!isAdmin) return;
          updateMutation.mutate({ rules: { message_templates: currentTemplates } });
          setMessageTemplatesDraft(null);
        };

        const resetTemplates = () => {
          const resetObj: Record<string, string> = {};
          Object.keys(DEFAULT_TEMPLATES).forEach((k) => {
            resetObj[k] = DEFAULT_TEMPLATES[k].defaultText;
          });
          setMessageTemplatesDraft(resetObj);
        };

        return (
          <Card className="p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-semibold text-gray-900">
                  WhatsApp Message Templates (Attendance &amp; Repair Statuses)
                </h3>
                <p className="text-xs text-gray-500">
                  Customize messages sent for staff attendance and every repair lifecycle step.
                </p>
              </div>
              {isAdmin && (
                <div className="flex items-center gap-2">
                  <Button size="sm" variant="outline" onClick={resetTemplates}>
                    Reset Defaults
                  </Button>
                  <Button
                    size="sm"
                    onClick={saveTemplates}
                    disabled={updateMutation.isPending}
                    className="gap-1.5"
                  >
                    <Save className="h-3.5 w-3.5" />
                    Save Templates
                  </Button>
                </div>
              )}
            </div>
            <label className="flex items-center justify-between gap-3 rounded-lg border border-blue-200 bg-blue-50/70 px-3.5 py-2.5 cursor-pointer">
              <div className="space-y-0.5">
                <div className="flex items-center gap-2">
                  <span className="text-xs font-semibold text-gray-900">
                    Use AI / Smart Message Randomizer
                  </span>
                  <span className="px-1.5 py-0.5 rounded bg-blue-600 text-white text-[10px] font-bold uppercase tracking-wide">
                    Suggested: Use AI
                  </span>
                </div>
                <p className="text-[11px] text-gray-600">
                  We suggest enabling AI so every attendance &amp; repair WhatsApp message is naturally varied and polished instead of sending identical repeated text.
                </p>
              </div>
              <input
                type="checkbox"
                className="h-4 w-4 rounded border-gray-300 text-blue-600 focus:ring-blue-500 shrink-0"
                disabled={!isAdmin || updateMutation.isPending}
                checked={Boolean(rules.ai_message_randomizer_enabled)}
                onChange={() =>
                  toggleFlag('ai_message_randomizer_enabled', Boolean(rules.ai_message_randomizer_enabled))
                }
              />
            </label>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {Object.entries(DEFAULT_TEMPLATES).map(([key, meta]) => (
                <div key={key} className="rounded-lg border border-gray-200 p-3 bg-gray-50/50 space-y-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <label className="text-xs font-semibold text-gray-800">{meta.label}</label>
                    <span className="text-[10px] font-mono text-gray-400">{key}</span>
                  </div>
                  <textarea
                    rows={4}
                    disabled={!isAdmin}
                    value={currentTemplates[key]}
                    onChange={(e) =>
                      setMessageTemplatesDraft({
                        ...currentTemplates,
                        [key]: e.target.value,
                      })
                    }
                    className="w-full rounded-md border border-gray-300 bg-white px-2.5 py-2 text-xs font-sans text-gray-800 focus:border-blue-500 focus:outline-none disabled:bg-gray-100"
                  />
                  <p className="text-[10px] text-gray-500">
                    Placeholders: <span className="font-mono">{meta.placeholders}</span>
                  </p>
                </div>
              ))}
            </div>
          </Card>
        );
      })()}
    </div>
  );
}
