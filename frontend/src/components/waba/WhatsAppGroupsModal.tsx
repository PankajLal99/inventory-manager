import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  Bell,
  Check,
  Copy,
  Edit3,
  ExternalLink,
  Link2,
  MessageCircle,
  Pause,
  Play,
  Plus,
  Search,
  ShieldCheck,
  Trash2,
  Users,
  X,
} from 'lucide-react';
import { customersApi, wabaApi } from '../../lib/api';
import { toast } from '../../lib/toast';
import Button from '../ui/Button';
import Input from '../ui/Input';
import Select from '../ui/Select';

const DEFAULT_TAG_OPTIONS = [
  {
    value: 'credit_invoice',
    label: 'Customer Bills & Ledger',
    description: 'Sends Credit/POS invoices, Repair bills, and Ledger photos',
  },
  {
    value: 'mt_group',
    label: 'Pending Orders & Staff (MT Group)',
    description: 'Sends quantity-only Pending bills, Replacement POS, and attendance',
  },
  {
    value: 'attendance_checkin',
    label: 'Staff Attendance (Check-In / Out)',
    description: 'Sends daily staff punch-in and punch-out alerts',
  },
  {
    value: 'salary',
    label: 'Staff Salary & Attendance',
    description: 'Sends salary slips, advances, and attendance alerts',
  },
  {
    value: 'payment_reminder',
    label: 'Payment & Collection Reminders',
    description: 'Sends due balance and overdue payment reminders',
  },
  {
    value: 'stock_update',
    label: 'Daily Stock Updates (10 AM)',
    description: 'Sends morning category & brand stock availability updates',
  },
  {
    value: 'general',
    label: 'General (Manual Only)',
    description: 'Linked for reference only; no automatic dispatches',
  },
];

const extractInviteCode = (url: string) => {
  const match = url.trim().match(/chat\.whatsapp\.com\/([A-Za-z0-9]+)/i);
  return match ? match[1] : url.trim();
};

const normalizeWhatsAppLink = (raw: string): string => {
  const trimmed = raw.trim();
  if (!trimmed) return '';
  const waMatch = trimmed.match(/(?:https?:\/\/)?chat\.whatsapp\.com\/([A-Za-z0-9_-]+(?:\?[^\s]*)?)/i);
  if (waMatch) {
    const path = waMatch[1].replace(/[.,;!?]+$/, '');
    return `https://chat.whatsapp.com/${path}`;
  }
  if (/^[A-Za-z0-9_-]{15,32}$/.test(trimmed)) {
    return `https://chat.whatsapp.com/${trimmed}`;
  }
  if (/^https?:\/\//i.test(trimmed)) return trimmed;
  return trimmed.includes('.') ? `https://${trimmed}` : trimmed;
};

const getInitials = (name: string) => {
  const parts = String(name || 'WA').trim().split(/\s+/);
  return parts.slice(0, 2).map((p) => p[0]?.toUpperCase() || '').join('') || 'WA';
};

const TAG_BADGE_STYLES: Record<string, string> = {
  credit_invoice: 'bg-amber-50 text-amber-800 border-amber-200',
  ledger: 'bg-blue-50 text-blue-800 border-blue-200',
  salary: 'bg-emerald-50 text-emerald-800 border-emerald-200',
  mt_group: 'bg-purple-50 text-purple-800 border-purple-200',
  attendance_checkin: 'bg-teal-50 text-teal-800 border-teal-200',
  payment_reminder: 'bg-rose-50 text-rose-800 border-rose-200',
  stock_update: 'bg-indigo-50 text-indigo-800 border-indigo-200',
  general: 'bg-gray-100 text-gray-700 border-gray-200',
};

const tagBadgeClass = (tag: string) =>
  TAG_BADGE_STYLES[tag] || 'bg-[#E7FCE8] text-[#075E54] border-[#B9F3C6]';

interface WhatsAppGroupsModalProps {
  customer: any;
  onClose: () => void;
  onCustomerUpdated: (freshCustomer: any) => void;
  onOpenSalaryBook?: (employeeId: number) => void;
}

export default function WhatsAppGroupsModal({
  customer,
  onClose,
  onCustomerUpdated,
  onOpenSalaryBook,
}: WhatsAppGroupsModalProps) {
  const queryClient = useQueryClient();

  const [addMode, setAddMode] = useState<'existing' | 'new'>('existing');
  const [groupSearch, setGroupSearch] = useState('');
  const [pickerTagFilter, setPickerTagFilter] = useState<string>('all');
  const [selectedGroupId, setSelectedGroupId] = useState('');
  const [selectedTags, setSelectedTags] = useState<string[]>(['credit_invoice']);
  const [attachInviteLink, setAttachInviteLink] = useState('');

  const [newGroup, setNewGroup] = useState({
    name: '',
    group_link: '',
    tag: 'credit_invoice',
  });

  const [editingLinkId, setEditingLinkId] = useState<number | null>(null);
  const [editForm, setEditForm] = useState({ name: '', group_link: '', tag: 'credit_invoice' });
  const [quickLinkEditId, setQuickLinkEditId] = useState<number | null>(null);
  const [quickLinkValue, setQuickLinkValue] = useState('');
  const [renamingGroupId, setRenamingGroupId] = useState<number | null>(null);
  const [renameValue, setRenameValue] = useState('');
  const [deletingGroup, setDeletingGroup] = useState<any | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [verifyingId, setVerifyingId] = useState<number | null>(null);
  const [editingPurposes, setEditingPurposes] = useState(false);
  const [purposeDraft, setPurposeDraft] = useState<Record<string, { label: string; description: string }>>({});
  const [newPurposeName, setNewPurposeName] = useState('');
  const [newPurposeDesc, setNewPurposeDesc] = useState('');

  const { data: wabaConfigData } = useQuery({
    queryKey: ['waba-config'],
    queryFn: async () => (await wabaApi.config.get()).data,
    retry: false,
  });

  const defaultKeys = useMemo(() => new Set(DEFAULT_TAG_OPTIONS.map((o) => o.value)), []);

  const tagOptions = useMemo(() => {
    const custom = wabaConfigData?.rules?.purpose_options || {};
    const builtIn = DEFAULT_TAG_OPTIONS.map((opt) => ({
      value: opt.value,
      label: String(custom?.[opt.value]?.label || '').trim() || opt.label,
      description:
        custom?.[opt.value]?.description !== undefined
          ? String(custom[opt.value].description)
          : opt.description,
    }));
    const extra = Object.entries(custom)
      .filter(([key, val]: [string, any]) => !defaultKeys.has(key) && val && String(val.label || '').trim())
      .map(([key, val]: [string, any]) => ({
        value: key,
        label: String(val.label).trim(),
        description: String(val.description || '').trim(),
      }));
    return [...builtIn, ...extra];
  }, [wabaConfigData, defaultKeys]);

  const tagLabel = (t: string) => tagOptions.find((o) => o.value === t)?.label || t || 'General';
  const tagDescription = (t: string) => tagOptions.find((o) => o.value === t)?.description || '';

  const savePurposeLabelsMutation = useMutation({
    mutationFn: (purpose_options: Record<string, { label: string; description: string }>) =>
      wabaApi.config.update({ rules: { purpose_options } }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['waba-config'] });
      setEditingPurposes(false);
      toast('Purpose menu names updated', 'success');
    },
    onError: (err: any) => {
      toast(err?.response?.data?.detail || 'Failed to update purpose menu names', 'error');
    },
  });

  const { data: wabaGroupsData } = useQuery({
    queryKey: ['waba-groups'],
    queryFn: async () => (await wabaApi.groups.list()).data,
    retry: false,
  });

  const wabaGroupsList = useMemo(
    () => (Array.isArray(wabaGroupsData?.results) ? wabaGroupsData.results : []),
    [wabaGroupsData],
  );

  const wabaGroupsById = useMemo(() => {
    const map = new Map<number, any>();
    wabaGroupsList.forEach((g: any) => map.set(g.id, g));
    return map;
  }, [wabaGroupsList]);

  const linkedLinks = useMemo(
    () => (Array.isArray(customer?.waba_group_links) ? customer.waba_group_links : []),
    [customer],
  );

  const linkedGroupIds = useMemo(
    () => new Set(linkedLinks.map((l: any) => l.waba_group_id)),
    [linkedLinks],
  );

  const duplicateWarnings = useMemo(() => {
    const activeLinks = linkedLinks.filter((l: any) => l.is_active !== false);
    if (activeLinks.length < 2) return [];

    const rt = wabaConfigData?.rules?.routing_tags || {};
    const DEFAULT_ROUTING_TAGS: Record<string, string[]> = {
      attendance: ['attendance', 'checkin', 'check_in', 'attendance_checkin', 'mt_attendance', 'mt_group'],
      invoice: ['credit_invoice', 'invoice', 'bill', 'billing'],
      ledger: ['ledger'],
      salary: ['salary'],
      reminder: ['payment_reminder', 'reminder', 'collection', 'payment'],
    };
    const CATEGORY_META: Record<
      string,
      {
        name: string;
        purposeKey?: string;
        flagField?: 'notify_on_checkin' | 'notify_on_invoice' | 'notify_on_reminder';
        flagLabel?: string;
      }
    > = {
      attendance: {
        name: 'Attendance Check-In / Out',
        purposeKey: 'attendance_checkin',
        flagField: 'notify_on_checkin',
        flagLabel: 'Attendance alert',
      },
      invoice: {
        name: 'Invoices & Bills',
        purposeKey: 'credit_invoice',
        flagField: 'notify_on_invoice',
        flagLabel: 'Bills & Invoices alert',
      },
      ledger: { name: 'Credit Ledger', purposeKey: 'ledger' },
      mt_group: { name: 'Pending Bills & Replacement (MT Group)', purposeKey: 'mt_group' },
      salary: { name: 'Staff Cash / UPI / Salary', purposeKey: 'salary' },
      reminder: {
        name: 'Payment Reminders',
        purposeKey: 'payment_reminder',
        flagField: 'notify_on_reminder',
        flagLabel: 'Reminders alert',
      },
      stock: { name: '10 AM Stock Broadcasts', purposeKey: 'stock_update' },
    };

    const formatKeyName = (key: string) =>
      key.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());

    const categories: Array<{
      key: string;
      name: string;
      tags: Set<string>;
      flagField?: 'notify_on_checkin' | 'notify_on_invoice' | 'notify_on_reminder';
      flagLabel?: string;
    }> = [];
    const coveredTags = new Set<string>();

    const allCategoryKeys = Array.from(
      new Set([...Object.keys(DEFAULT_ROUTING_TAGS), ...Object.keys(rt)]),
    );

    for (const key of allCategoryKeys) {
      const rawTags = Array.isArray(rt[key]) ? rt[key] : DEFAULT_ROUTING_TAGS[key] || [];
      const tagSet = new Set(
        rawTags.map((s: any) => String(s).trim().toLowerCase()).filter(Boolean),
      );
      if (tagSet.size === 0) continue;
      tagSet.forEach((t) => coveredTags.add(t));

      const meta = CATEGORY_META[key];
      const customPurposeLabel = meta?.purposeKey
        ? tagOptions.find((t) => t.value === meta.purposeKey)?.label
        : tagOptions.find((t) => t.value === key)?.label;
      const name = customPurposeLabel || meta?.name || formatKeyName(key);

      categories.push({
        key,
        name,
        tags: tagSet,
        flagField: meta?.flagField,
        flagLabel: meta?.flagLabel,
      });
    }

    // Also include any custom/uncovered active link tags dynamically
    for (const lnk of activeLinks) {
      const tagLower = String(lnk.tag || '').trim().toLowerCase();
      if (!tagLower || tagLower === 'general' || coveredTags.has(tagLower)) continue;
      coveredTags.add(tagLower);
      categories.push({
        key: tagLower,
        name: tagLabel(lnk.tag),
        tags: new Set([tagLower]),
      });
    }

    const mtGroupTags = new Set(
      (Array.isArray(rt.mt_group) ? rt.mt_group : ['mt_group']).map((s: any) => String(s).trim().toLowerCase()),
    );

    const warnings: Array<{ category: string; targets: string[]; reason: string }> = [];
    for (const cat of categories) {
      const matchedGroups = new Map<number, { name: string; reasons: string[] }>();
      for (const lnk of activeLinks) {
        const tagLower = String(lnk.tag || '').trim().toLowerCase();
        // MT Group (pending bills only) does not receive Credit Bills
        if (cat.key === 'invoice' && mtGroupTags.has(tagLower)) continue;
        const reasons: string[] = [];
        if (cat.tags.has(tagLower)) reasons.push(`tag "${tagLabel(lnk.tag)}"`);
        if (cat.flagField && lnk[cat.flagField]) reasons.push(`${cat.flagLabel} is ON`);
        if (reasons.length > 0) {
          const existing = matchedGroups.get(lnk.waba_group_id);
          if (existing) {
            existing.reasons.push(...reasons);
          } else {
            matchedGroups.set(lnk.waba_group_id, { name: lnk.name, reasons });
          }
        }
      }
      if (matchedGroups.size > 1) {
        const targetList = Array.from(matchedGroups.values()).map(
          (g) => `${g.name} (${Array.from(new Set(g.reasons)).join(' + ')})`,
        );
        warnings.push({
          category: cat.name,
          targets: targetList,
          reason: `Multiple active groups match ${cat.name}`,
        });
      }
    }
    return warnings;
  }, [linkedLinks, wabaConfigData, tagOptions]);

  const filteredExistingGroups = useMemo(() => {
    const q = groupSearch.trim().toLowerCase();
    return wabaGroupsList.filter((g: any) => {
      if (pickerTagFilter !== 'all' && String(g.tag || '') !== pickerTagFilter) return false;
      if (!q) return true;
      const name = String(g.name || '').toLowerCase();
      const tag = tagLabel(g.tag).toLowerCase();
      const rawTag = String(g.tag || '').toLowerCase();
      const link = String(g.group_link || '').toLowerCase();
      return name.includes(q) || tag.includes(q) || rawTag.includes(q) || link.includes(q);
    });
  }, [wabaGroupsList, groupSearch, pickerTagFilter, tagOptions]);

  const selectedGroupObj = useMemo(
    () => wabaGroupsList.find((g: any) => String(g.id) === selectedGroupId) || null,
    [wabaGroupsList, selectedGroupId],
  );

  const matchedNewLinkGroup = useMemo(() => {
    const code = extractInviteCode(newGroup.group_link);
    if (!code || code.length < 6) return null;
    const matches = wabaGroupsList.filter((g: any) =>
      String(g.group_link || '').toLowerCase().includes(code.toLowerCase()),
    );
    if (matches.length === 0) return null;
    const typedName = newGroup.name.trim().toLowerCase();
    if (typedName) {
      const nameMatch = matches.find(
        (g: any) => String(g.name || '').trim().toLowerCase() === typedName,
      );
      if (nameMatch) return nameMatch;
    }
    return matches[0];
  }, [wabaGroupsList, newGroup.group_link, newGroup.name]);

  const refreshCustomerAndGroups = async () => {
    await queryClient.invalidateQueries({ queryKey: ['waba-groups'] });
    await queryClient.invalidateQueries({ queryKey: ['customers'] });
    const fresh = await customersApi.get(customer.id);
    onCustomerUpdated(fresh.data);
  };

  const copyText = async (text: string, id: string) => {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text);
      } else {
        throw new Error('Clipboard API unavailable');
      }
    } catch {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      document.body.removeChild(ta);
    }
    setCopiedId(id);
    toast('Copied full link to clipboard', 'success');
    setTimeout(() => setCopiedId((prev) => (prev === id ? null : prev)), 1500);
  };

  const linkMutation = useMutation({
    mutationFn: async (payload: {
      customer_id: number;
      waba_group_id: number;
      tag: string;
      notify_on_checkin?: boolean;
      notify_on_invoice?: boolean;
      notify_on_reminder?: boolean;
      is_active?: boolean;
      attachLink?: string;
    }) => {
      const { attachLink, ...upsertPayload } = payload;
      if (attachLink && attachLink.trim()) {
        await wabaApi.groups.update(upsertPayload.waba_group_id, {
          group_link: normalizeWhatsAppLink(attachLink),
        });
      }
      return wabaApi.customerLinks.upsert(upsertPayload);
    },
    onSuccess: async () => {
      setSelectedGroupId('');
      setAttachInviteLink('');
      await refreshCustomerAndGroups();
      toast('WhatsApp group updated', 'success');
    },
    onError: (err: any) => {
      const d = err?.response?.data;
      toast(d?.detail || d?.group_link?.[0] || 'Failed to update WhatsApp group', 'error');
    },
  });

  const unlinkMutation = useMutation({
    mutationFn: (linkId: number) => wabaApi.customerLinks.delete(linkId),
    onSuccess: async () => {
      await refreshCustomerAndGroups();
      toast('WhatsApp group unlinked', 'success');
    },
    onError: () => toast('Failed to unlink group', 'error'),
  });

  const saveQuickLinkMutation = useMutation({
    mutationFn: async ({ groupId, link }: { groupId: number; link: string }) =>
      wabaApi.groups.update(groupId, { group_link: normalizeWhatsAppLink(link) }),
    onSuccess: async () => {
      setQuickLinkEditId(null);
      setQuickLinkValue('');
      await refreshCustomerAndGroups();
      toast('Invite link saved', 'success');
    },
    onError: (err: any) => {
      const d = err?.response?.data;
      toast(d?.detail || d?.group_link?.[0] || 'Failed to save invite link', 'error');
    },
  });

  const editLinkMutation = useMutation({
    mutationFn: async (lnk: any) => {
      const nextName = editForm.name.trim();
      const nextLink = normalizeWhatsAppLink(editForm.group_link);
      const nextTag = editForm.tag;
      if (!nextName) throw new Error('Group name is required');

      // Update current group details in place (never silently swap to another group)
      await wabaApi.groups.update(lnk.waba_group_id, {
        name: nextName,
        group_link: nextLink,
      });

      if (nextTag !== lnk.tag) {
        await wabaApi.customerLinks.delete(lnk.id);
        await wabaApi.customerLinks.upsert({
          customer_id: customer.id,
          waba_group_id: lnk.waba_group_id,
          tag: nextTag,
          notify_on_checkin: nextTag === 'attendance_checkin' || nextTag === 'mt_group',
          notify_on_invoice: nextTag === 'credit_invoice' || nextTag === 'mt_group',
          notify_on_reminder: nextTag === 'payment_reminder',
        });
      }
    },
    onSuccess: async () => {
      setEditingLinkId(null);
      await refreshCustomerAndGroups();
      toast('Group details updated', 'success');
    },
    onError: (err: any) => {
      const d = err?.response?.data;
      toast(d?.detail || d?.group_link?.[0] || err?.message || 'Failed to update group', 'error');
    },
  });

  const renameGroupMutation = useMutation({
    mutationFn: async ({ groupId, name }: { groupId: number; name: string }) => {
      const trimmed = name.trim();
      if (!trimmed) throw new Error('Group name is required');
      await wabaApi.groups.update(groupId, { name: trimmed });
    },
    onSuccess: async () => {
      setRenamingGroupId(null);
      setRenameValue('');
      await refreshCustomerAndGroups();
      toast('Group name updated', 'success');
    },
    onError: (err: any) => {
      const d = err?.response?.data;
      toast(d?.detail || d?.name?.[0] || err?.message || 'Failed to rename group', 'error');
    },
  });

  const deleteGroupMutation = useMutation({
    mutationFn: async (groupId: number) => {
      await wabaApi.groups.delete(groupId);
      return groupId;
    },
    onSuccess: async (deletedId: number) => {
      if (String(deletedId) === selectedGroupId) {
        setSelectedGroupId('');
        setAttachInviteLink('');
      }
      setDeletingGroup(null);
      await refreshCustomerAndGroups();
      toast('WhatsApp group deleted', 'success');
    },
    onError: (err: any) => {
      const d = err?.response?.data;
      toast(d?.detail || err?.message || 'Failed to delete group', 'error');
    },
  });

  const { data: deletingAffectedData, isLoading: loadingAffected } = useQuery({
    queryKey: ['waba-group-affected', deletingGroup?.id],
    queryFn: async () => (await wabaApi.customerLinks.list({ waba_group_id: deletingGroup.id })).data,
    enabled: Boolean(deletingGroup?.id),
    staleTime: 0,
    gcTime: 0,
  });
  const deletingAffectedLinks: any[] = deletingAffectedData?.results || [];

  const createAndLinkMutation = useMutation({
    mutationFn: async () => {
      const linkTrimmed = normalizeWhatsAppLink(newGroup.group_link);
      const targetGrp = matchedNewLinkGroup
        ? matchedNewLinkGroup
        : (
            await wabaApi.groups.create({
              name: newGroup.name.trim(),
              group_link: linkTrimmed,
              tag: newGroup.tag,
            })
          ).data;

      if (targetGrp?.id) {
        await wabaApi.customerLinks.upsert({
          customer_id: customer.id,
          waba_group_id: targetGrp.id,
          tag: newGroup.tag,
          notify_on_checkin:
            newGroup.tag === 'attendance_checkin' || newGroup.tag === 'mt_group',
          notify_on_invoice: newGroup.tag === 'credit_invoice' || newGroup.tag === 'mt_group',
          notify_on_reminder: newGroup.tag === 'payment_reminder',
        });
      }
      return { ...targetGrp, _reused: Boolean(matchedNewLinkGroup) };
    },
    onSuccess: async (createdGrp: any) => {
      const hadLink = Boolean(newGroup.group_link.trim());
      setNewGroup({ name: '', group_link: '', tag: 'credit_invoice' });
      setAddMode('existing');
      await refreshCustomerAndGroups();
      if (hadLink && !createdGrp?.group_jid) {
        toast('Group linked! Add our WhatsApp number to the group and click Verify.', 'error');
      } else if (createdGrp?._reused) {
        toast(`Linked existing group "${createdGrp.name}"`, 'success');
      } else {
        toast('WhatsApp group created & linked', 'success');
      }
    },
    onError: (err: any) => {
      const d = err?.response?.data;
      toast(d?.detail || d?.group_link?.[0] || 'Failed to create WhatsApp group', 'error');
    },
  });

  const handleVerifyGroup = async (wabaGroupId: number) => {
    setVerifyingId(wabaGroupId);
    try {
      const res = await wabaApi.groups.checkMembership(wabaGroupId);
      if (res.data?.is_member && res.data?.group_jid) {
        toast(`Verified! Group ID: ${res.data.group_jid}`, 'success');
        await refreshCustomerAndGroups();
      } else {
        toast(res.data?.message || 'Our WhatsApp number is not added to this group yet.', 'error');
      }
    } catch (e: any) {
      toast(e?.response?.data?.detail || 'Could not verify group membership', 'error');
    } finally {
      setVerifyingId(null);
    }
  };

  return (
    <div className="fixed inset-0 z-50 overflow-y-auto">
      <div
        className="fixed inset-0 bg-gray-900/30 backdrop-blur-[2px] transition-opacity"
        onClick={onClose}
        aria-hidden="true"
      />
      <div className="flex min-h-full sm:items-center sm:justify-center p-0 sm:p-3">
        <div
          className="relative w-full sm:max-w-[96vw] bg-[#F0F2F5] sm:rounded-2xl shadow-2xl overflow-hidden flex flex-col min-h-full sm:min-h-0 sm:h-[94vh] sm:max-h-[94vh]"
          onClick={(e) => e.stopPropagation()}
        >
          {/* WhatsApp-style Header */}
          <div className="bg-[#075E54] text-white px-5 py-4 flex items-center justify-between flex-shrink-0">
            <div className="flex items-center gap-3 min-w-0">
              <div className="h-10 w-10 rounded-full bg-[#00A884] flex items-center justify-center font-bold text-sm text-white shadow-inner flex-shrink-0">
                <MessageCircle className="h-5 w-5" />
              </div>
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="text-base font-semibold truncate">{customer.name}</h3>
                  <span className="rounded-full bg-white/15 px-2 py-0.5 text-[11px] font-medium whitespace-nowrap">
                    {linkedLinks.length} {linkedLinks.length === 1 ? 'group' : 'groups'}
                  </span>
                  {customer.phone && (
                    <span className="rounded-full bg-white/10 px-2 py-0.5 text-[11px] text-emerald-100 whitespace-nowrap">
                      {customer.phone}
                    </span>
                  )}
                </div>
                <p className="text-xs text-emerald-100/90 truncate">
                  WhatsApp Group Mapping &amp; Routing
                  {customer.customer_group_name ? ` • ${customer.customer_group_name}` : ''}
                </p>
              </div>
            </div>
            <button
              type="button"
              onClick={onClose}
              className="p-1.5 rounded-full text-emerald-100 hover:text-white hover:bg-white/10 transition-colors"
              aria-label="Close"
            >
              <X className="h-5 w-5" />
            </button>
          </div>

          {/* Scrollable Body */}
          <div className="flex-1 overflow-y-auto p-4 sm:p-5 space-y-4">
            {/* Salary Book Banner */}
            {customer.salary_book_employee_code && (
              <div className="rounded-xl border border-emerald-200 bg-[#D9FDD3]/70 px-4 py-2.5 text-xs text-[#075E54] flex items-center justify-between gap-2">
                <span>
                  Salary Book Employee: <strong>{customer.salary_book_employee_code}</strong>
                </span>
                {onOpenSalaryBook && customer.salary_book_employee_id && (
                  <button
                    type="button"
                    onClick={() => onOpenSalaryBook(customer.salary_book_employee_id)}
                    className="font-semibold text-[#008069] hover:underline whitespace-nowrap"
                  >
                    Open Salary Book →
                  </button>
                )}
              </div>
            )}

            <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
            {/* Linked Groups Section */}
            <div className="lg:col-span-7 space-y-2.5">
              <div className="flex items-center justify-between px-1">
                <h4 className="text-xs font-semibold uppercase tracking-wider text-gray-500">
                  Linked WhatsApp Groups ({linkedLinks.length})
                </h4>
              </div>

              {duplicateWarnings.length > 0 && (
                <div className="rounded-xl border border-red-300 bg-red-50 px-3.5 py-2.5 text-xs text-red-900 space-y-1.5">
                  <div className="flex items-center gap-1.5 font-semibold text-red-800">
                    <AlertTriangle className="h-4 w-4 text-red-600 flex-shrink-0" />
                    Duplicate Message Warning
                  </div>
                  <ul className="space-y-1 pl-5 list-disc text-[11px] text-red-800">
                    {duplicateWarnings.map((w) => (
                      <li key={w.category}>
                        <strong>{w.category}</strong> will send to <strong>{w.targets.length} groups</strong>:{' '}
                        {w.targets.join(' & ')} — because {w.reason.toLowerCase()}.
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {linkedLinks.length === 0 ? (
                <div className="rounded-xl bg-white border border-gray-200/80 p-5 text-center shadow-sm">
                  <div className="mx-auto h-10 w-10 rounded-full bg-[#D9FDD3] text-[#008069] flex items-center justify-center mb-2">
                    <MessageCircle className="h-5 w-5" />
                  </div>
                  <p className="text-sm font-medium text-gray-900">No WhatsApp groups linked yet</p>
                  <p className="text-xs text-gray-500 mt-0.5">
                    Pick an existing group or paste a WhatsApp invite link on the right.
                  </p>
                </div>
              ) : (
                <div className="space-y-3">
                  {linkedLinks.map((lnk: any) => {
                    const groupMeta = wabaGroupsById.get(lnk.waba_group_id);
                    const isEditing = editingLinkId === lnk.id;
                    const isQuickLinking = quickLinkEditId === lnk.id;
                    const effectiveLink = lnk.group_link || groupMeta?.group_link || '';
                    const effectiveJid = lnk.group_jid || groupMeta?.group_jid || '';

                    return (
                      <div
                        key={lnk.id}
                        className={`rounded-xl bg-white border transition-shadow shadow-sm ${
                          lnk.is_active === false ? 'border-gray-200 opacity-80' : 'border-gray-200/90'
                        }`}
                      >
                        {/* Main Card Row */}
                        <div className="p-3.5 flex flex-col gap-3">
                          <div className="flex items-start justify-between gap-3">
                            <div className="flex items-start gap-3 min-w-0">
                              {/* WhatsApp-style Group Avatar */}
                              <div className="relative flex-shrink-0">
                                <div className="h-10 w-10 rounded-full bg-[#D9FDD3] text-[#075E54] flex items-center justify-center font-bold text-xs">
                                  {getInitials(lnk.name)}
                                </div>
                                <span
                                  className={`absolute -bottom-0.5 -right-0.5 h-3 w-3 rounded-full border-2 border-white ${
                                    effectiveJid ? 'bg-[#00A884]' : 'bg-amber-400'
                                  }`}
                                  title={effectiveJid ? 'ID Verified' : 'Number Not Added'}
                                />
                              </div>

                              <div className="min-w-0 space-y-1">
                                <div className="flex flex-wrap items-center gap-1.5">
                                  {renamingGroupId === lnk.waba_group_id && !isEditing ? (
                                    <div className="flex items-center gap-1">
                                      <input
                                        type="text"
                                        value={renameValue}
                                        onChange={(e) => setRenameValue(e.target.value)}
                                        onKeyDown={(e) => {
                                          if (e.key === 'Enter' && renameValue.trim()) {
                                            e.preventDefault();
                                            renameGroupMutation.mutate({
                                              groupId: lnk.waba_group_id,
                                              name: renameValue,
                                            });
                                          } else if (e.key === 'Escape') {
                                            setRenamingGroupId(null);
                                          }
                                        }}
                                        placeholder="Group name"
                                        autoFocus
                                        className="rounded-md border border-[#00A884] bg-white px-2 py-0.5 text-sm font-semibold text-gray-900 focus:outline-none focus:ring-2 focus:ring-[#00A884]/30"
                                      />
                                      <button
                                        type="button"
                                        disabled={!renameValue.trim() || renameGroupMutation.isPending}
                                        onClick={() =>
                                          renameGroupMutation.mutate({
                                            groupId: lnk.waba_group_id,
                                            name: renameValue,
                                          })
                                        }
                                        className="p-1 rounded bg-[#00A884] text-white hover:bg-[#008f70] disabled:opacity-50"
                                        title="Save group name"
                                      >
                                        <Check className="h-3.5 w-3.5" />
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => setRenamingGroupId(null)}
                                        className="p-1 rounded bg-gray-100 text-gray-600 hover:bg-gray-200"
                                        title="Cancel"
                                      >
                                        <X className="h-3.5 w-3.5" />
                                      </button>
                                    </div>
                                  ) : (
                                    <div className="inline-flex items-center gap-1 min-w-0">
                                      <span className="font-semibold text-sm text-gray-900 truncate">
                                        {lnk.name}
                                      </span>
                                      <button
                                        type="button"
                                        onClick={() => {
                                          setRenamingGroupId(lnk.waba_group_id);
                                          setRenameValue(lnk.name || '');
                                        }}
                                        className="p-0.5 rounded text-gray-400 hover:text-[#008069] hover:bg-gray-100 transition-colors"
                                        title="Rename group"
                                      >
                                        <Edit3 className="h-3 w-3" />
                                      </button>
                                    </div>
                                  )}
                                  <span
                                    className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold border ${tagBadgeClass(lnk.tag)}`}
                                  >
                                    {tagLabel(lnk.tag)}
                                  </span>
                                  {groupMeta?.tag && groupMeta.tag !== lnk.tag && (
                                    <span
                                      className="rounded-full bg-gray-100 px-2 py-0.5 text-[10px] font-medium text-gray-600 border border-gray-200"
                                      title="Group's default tag"
                                    >
                                      Default: {tagLabel(groupMeta.tag)}
                                    </span>
                                  )}
                                  {effectiveJid ? (
                                    <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700 border border-emerald-200">
                                      <ShieldCheck className="h-3 w-3" />
                                      Verified
                                    </span>
                                  ) : (
                                    <span className="rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-800 border border-amber-200">
                                      Number Not Added
                                    </span>
                                  )}
                                  {lnk.is_active === false && (
                                    <span className="rounded-full bg-gray-100 px-2 py-0.5 text-[11px] font-medium text-gray-600 border border-gray-300">
                                      Paused
                                    </span>
                                  )}
                                </div>

                                {/* Invite Link Quick Bar */}
                                {effectiveLink ? (
                                  <div className="flex flex-wrap items-center gap-1.5 text-xs text-gray-600">
                                    <Link2 className="h-3.5 w-3.5 text-[#00A884] flex-shrink-0" />
                                    <a
                                      href={effectiveLink}
                                      target="_blank"
                                      rel="noreferrer"
                                      className="text-[#008069] hover:underline break-all"
                                    >
                                      {effectiveLink}
                                    </a>
                                    <button
                                      type="button"
                                      onClick={() => copyText(effectiveLink, `link-${lnk.id}`)}
                                      className="p-1 rounded hover:bg-gray-100 text-gray-500 hover:text-gray-800"
                                      title="Copy invite link"
                                    >
                                      {copiedId === `link-${lnk.id}` ? (
                                        <Check className="h-3.5 w-3.5 text-[#00A884]" />
                                      ) : (
                                        <Copy className="h-3.5 w-3.5" />
                                      )}
                                    </button>
                                    <a
                                      href={effectiveLink}
                                      target="_blank"
                                      rel="noreferrer"
                                      className="p-1 rounded hover:bg-gray-100 text-gray-500 hover:text-gray-800"
                                      title="Open in WhatsApp"
                                    >
                                      <ExternalLink className="h-3.5 w-3.5" />
                                    </a>
                                  </div>
                                ) : (
                                  <div className="flex items-center gap-2 text-xs">
                                    <span className="text-gray-400">No invite link</span>
                                    <button
                                      type="button"
                                      onClick={() => {
                                        setQuickLinkEditId(isQuickLinking ? null : lnk.id);
                                        setQuickLinkValue('');
                                      }}
                                      className="font-medium text-[#008069] hover:underline inline-flex items-center gap-0.5"
                                    >
                                      <Plus className="h-3 w-3" /> Add Link
                                    </button>
                                  </div>
                                )}
                              </div>
                            </div>

                            {/* Card Action Buttons */}
                            <div className="flex items-center gap-1 flex-shrink-0">
                              <button
                                type="button"
                                onClick={() => {
                                  if (isEditing) {
                                    setEditingLinkId(null);
                                  } else {
                                    setEditingLinkId(lnk.id);
                                    setEditForm({
                                      name: lnk.name || '',
                                      group_link: effectiveLink,
                                      tag: lnk.tag || 'credit_invoice',
                                    });
                                  }
                                }}
                                className="p-1.5 rounded-lg text-gray-600 hover:text-gray-900 hover:bg-gray-100 border border-transparent hover:border-gray-200 transition-colors"
                                title="Edit Group"
                              >
                                <Edit3 className="h-3.5 w-3.5" />
                              </button>
                              <button
                                type="button"
                                onClick={() =>
                                  linkMutation.mutate({
                                    customer_id: customer.id,
                                    waba_group_id: lnk.waba_group_id,
                                    tag: lnk.tag,
                                    notify_on_checkin: lnk.notify_on_checkin,
                                    notify_on_invoice: lnk.notify_on_invoice,
                                    notify_on_reminder: lnk.notify_on_reminder,
                                    is_active: lnk.is_active === false,
                                  })
                                }
                                disabled={linkMutation.isPending}
                                className="p-1.5 rounded-lg text-gray-600 hover:text-gray-900 hover:bg-gray-100 transition-colors"
                                title={lnk.is_active === false ? 'Resume' : 'Pause'}
                              >
                                {lnk.is_active === false ? (
                                  <Play className="h-3.5 w-3.5 text-[#00A884]" />
                                ) : (
                                  <Pause className="h-3.5 w-3.5" />
                                )}
                              </button>
                              <button
                                type="button"
                                onClick={() => unlinkMutation.mutate(lnk.id)}
                                disabled={unlinkMutation.isPending}
                                className="p-1.5 rounded-lg text-red-500 hover:text-red-700 hover:bg-red-50 transition-colors"
                                title="Remove Link"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </button>
                            </div>
                          </div>

                          {/* Quick Add Invite Link Inline Input */}
                          {isQuickLinking && (
                            <div className="flex items-center gap-2 pt-2 border-t border-gray-100">
                              <input
                                type="url"
                                value={quickLinkValue}
                                onChange={(e) => setQuickLinkValue(e.target.value)}
                                placeholder="Paste https://chat.whatsapp.com/..."
                                className="flex-1 rounded-lg border border-gray-300 px-3 py-1.5 text-xs focus:outline-none focus:ring-2 focus:ring-[#00A884]/30 focus:border-[#00A884]"
                                autoFocus
                              />
                              <Button
                                type="button"
                                size="sm"
                                className="!bg-[#00A884] hover:!bg-[#008f70] !text-white"
                                disabled={!quickLinkValue.trim() || saveQuickLinkMutation.isPending}
                                onClick={() =>
                                  saveQuickLinkMutation.mutate({
                                    groupId: lnk.waba_group_id,
                                    link: quickLinkValue,
                                  })
                                }
                              >
                                {saveQuickLinkMutation.isPending ? 'Saving…' : 'Save Link'}
                              </Button>
                              <button
                                type="button"
                                onClick={() => setQuickLinkEditId(null)}
                                className="text-xs text-gray-500 hover:text-gray-800 px-1.5"
                              >
                                Cancel
                              </button>
                            </div>
                          )}

                          {/* Verify Banner when number not added */}
                          {!effectiveJid && (
                            <div className="flex items-center justify-between gap-2 rounded-lg bg-amber-50/80 border border-amber-200/80 px-3 py-2 text-xs text-amber-900">
                              <span>Add our WhatsApp number to this group, then verify to activate auto-sending.</span>
                              <Button
                                type="button"
                                size="sm"
                                variant="outline"
                                disabled={verifyingId === lnk.waba_group_id}
                                onClick={() => handleVerifyGroup(lnk.waba_group_id)}
                                className="whitespace-nowrap bg-white"
                              >
                                {verifyingId === lnk.waba_group_id ? 'Checking…' : 'Verify Group'}
                              </Button>
                            </div>
                          )}
                        </div>

                        {/* Direct Group Info & Notification Triggers (Always Visible) */}
                        <div className="border-t border-gray-100 bg-gray-50/60 px-3.5 py-3 rounded-b-xl space-y-2.5 text-xs">
                          <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-gray-600">
                            <div className="flex items-center gap-1.5 min-w-0">
                              <span className="font-semibold text-gray-500">JID:</span>
                              <code className="rounded bg-white border border-gray-200 px-1.5 py-0.5 text-[11px] text-gray-700 font-mono truncate max-w-[200px]">
                                {effectiveJid || 'Not verified yet'}
                              </code>
                              {effectiveJid && (
                                <button
                                  type="button"
                                  onClick={() => copyText(effectiveJid, `jid-${lnk.id}`)}
                                  className="p-0.5 rounded hover:bg-gray-200/70 text-gray-500"
                                  title="Copy Group JID"
                                >
                                  {copiedId === `jid-${lnk.id}` ? (
                                    <Check className="h-3.5 w-3.5 text-[#00A884]" />
                                  ) : (
                                    <Copy className="h-3.5 w-3.5" />
                                  )}
                                </button>
                              )}
                            </div>

                            <div className="flex items-center gap-2.5">
                              <span className="inline-flex items-center gap-1 text-gray-700">
                                <Users className="h-3.5 w-3.5 text-gray-400" />
                                <strong>{groupMeta?.customers_count ?? 1}</strong> customer(s)
                              </span>
                              {groupMeta?.only_active_customers && (
                                <span className="text-gray-400">• Active only</span>
                              )}
                            </div>
                          </div>

                          {/* Notification Triggers */}
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-gray-500 mr-1">
                              <Bell className="h-3 w-3" /> Alerts:
                            </span>
                            {[
                              { key: 'notify_on_invoice', label: 'Bills & Invoices', active: Boolean(lnk.notify_on_invoice) },
                              { key: 'notify_on_checkin', label: 'Attendance', active: Boolean(lnk.notify_on_checkin) },
                              { key: 'notify_on_reminder', label: 'Reminders', active: Boolean(lnk.notify_on_reminder) },
                            ].map((trig) => (
                              <button
                                key={trig.key}
                                type="button"
                                disabled={linkMutation.isPending}
                                onClick={() =>
                                  linkMutation.mutate({
                                    customer_id: customer.id,
                                    waba_group_id: lnk.waba_group_id,
                                    tag: lnk.tag,
                                    notify_on_checkin:
                                      trig.key === 'notify_on_checkin' ? !trig.active : lnk.notify_on_checkin,
                                    notify_on_invoice:
                                      trig.key === 'notify_on_invoice' ? !trig.active : lnk.notify_on_invoice,
                                    notify_on_reminder:
                                      trig.key === 'notify_on_reminder' ? !trig.active : lnk.notify_on_reminder,
                                    is_active: lnk.is_active !== false,
                                  })
                                }
                                className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-medium border transition-colors ${
                                  trig.active
                                    ? 'bg-[#D9FDD3] text-[#075E54] border-[#9AE6B4]'
                                    : 'bg-white text-gray-500 border-gray-200 hover:bg-gray-100'
                                }`}
                              >
                                {trig.active && <Check className="h-3 w-3" />}
                                {trig.label}
                              </button>
                            ))}
                          </div>

                          {/* Catalog / Automation Tags if present */}
                          {(groupMeta?.category_names?.length > 0 ||
                            groupMeta?.brand_names?.length > 0 ||
                            groupMeta?.description) && (
                            <div className="pt-1.5 border-t border-gray-200/70 space-y-0.5 text-[11px] text-gray-600">
                              {groupMeta?.description && <p>{groupMeta.description}</p>}
                              {(groupMeta?.category_names?.length > 0 || groupMeta?.brand_names?.length > 0) && (
                                <p>
                                  <strong>Catalog Stock Sync:</strong>{' '}
                                  {[...(groupMeta.category_names || []), ...(groupMeta.brand_names || [])].join(', ')}
                                </p>
                              )}
                            </div>
                          )}
                        </div>

                        {/* Inline Edit Panel */}
                        {isEditing && (
                          <div className="border-t border-blue-100 bg-blue-50/50 p-3.5 rounded-b-xl space-y-3">
                            <div className="flex items-center justify-between">
                              <span className="text-xs font-semibold text-blue-950">
                                Edit Group &amp; Invite Link
                              </span>
                              <button
                                type="button"
                                onClick={() => setEditingLinkId(null)}
                                className="text-xs text-blue-700 hover:underline"
                              >
                                Cancel
                              </button>
                            </div>
                            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                              <Input
                                label="Group Name *"
                                value={editForm.name}
                                onChange={(e) => setEditForm((f) => ({ ...f, name: e.target.value }))}
                                placeholder="e.g. Bills Lucky Asta"
                              />
                              <Select
                                label="Purpose"
                                value={editForm.tag}
                                onChange={(e) => setEditForm((f) => ({ ...f, tag: e.target.value }))}
                              >
                                {tagOptions.map((opt) => (
                                  <option key={opt.value} value={opt.value}>
                                    {opt.label}
                                  </option>
                                ))}
                              </Select>
                            </div>
                            <Input
                              label="WhatsApp Invite Link"
                              value={editForm.group_link}
                              onChange={(e) => setEditForm((f) => ({ ...f, group_link: e.target.value }))}
                              placeholder="https://chat.whatsapp.com/..."
                            />
                            <div className="flex justify-end gap-2">
                              <Button
                                type="button"
                                variant="outline"
                                size="sm"
                                onClick={() => setEditingLinkId(null)}
                                disabled={editLinkMutation.isPending}
                              >
                                Cancel
                              </Button>
                              <Button
                                type="button"
                                size="sm"
                                className="!bg-[#00A884] hover:!bg-[#008f70] !text-white"
                                disabled={!editForm.name.trim() || editLinkMutation.isPending}
                                onClick={() => editLinkMutation.mutate(lnk)}
                              >
                                {editLinkMutation.isPending ? 'Saving…' : 'Save Changes'}
                              </Button>
                            </div>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            {/* Add / Link Group Card (Right Column on Desktop) */}
            <div className="lg:col-span-5 lg:sticky lg:top-0 rounded-xl bg-white border border-gray-200/90 shadow-sm overflow-hidden">
              {/* Segmented Mode Tabs */}
              <div className="flex border-b border-gray-200 bg-gray-50/80 p-1 gap-1">
                <button
                  type="button"
                  onClick={() => setAddMode('existing')}
                  className={`flex-1 py-2 px-3 rounded-lg text-xs font-semibold transition-colors ${
                    addMode === 'existing'
                      ? 'bg-white text-[#075E54] shadow-sm border border-gray-200/70'
                      : 'text-gray-600 hover:text-gray-900'
                  }`}
                >
                  Link Existing Group
                </button>
                <button
                  type="button"
                  onClick={() => setAddMode('new')}
                  className={`flex-1 py-2 px-3 rounded-lg text-xs font-semibold transition-colors inline-flex items-center justify-center gap-1 ${
                    addMode === 'new'
                      ? 'bg-white text-[#075E54] shadow-sm border border-gray-200/70'
                      : 'text-gray-600 hover:text-gray-900'
                  }`}
                >
                  <Plus className="h-3.5 w-3.5" />
                  Create New / Paste Link
                </button>
              </div>

              {addMode === 'existing' ? (
                <div className="p-4 space-y-3">
                  {/* Tag Filter Pills */}
                  <div className="flex flex-wrap gap-1.5">
                    <button
                      type="button"
                      onClick={() => setPickerTagFilter('all')}
                      className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium border transition-colors ${
                        pickerTagFilter === 'all'
                          ? 'bg-[#075E54] text-white border-[#075E54]'
                          : 'bg-gray-50 text-gray-600 border-gray-200 hover:bg-gray-100'
                      }`}
                    >
                      All ({wabaGroupsList.length})
                    </button>
                    {tagOptions.map((opt) => {
                      const count = wabaGroupsList.filter((g: any) => g.tag === opt.value).length;
                      if (count === 0) return null;
                      const active = pickerTagFilter === opt.value;
                      return (
                        <button
                          key={opt.value}
                          type="button"
                          onClick={() => setPickerTagFilter(active ? 'all' : opt.value)}
                          className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium border transition-colors ${
                            active
                              ? 'bg-[#075E54] text-white border-[#075E54]'
                              : `${tagBadgeClass(opt.value)} opacity-85 hover:opacity-100`
                          }`}
                        >
                          {opt.label} ({count})
                        </button>
                      );
                    })}
                  </div>

                  {/* Search Input */}
                  <div className="relative">
                    <Search className="h-4 w-4 text-gray-400 absolute left-3 top-1/2 -translate-y-1/2" />
                    <input
                      type="text"
                      value={groupSearch}
                      onChange={(e) => setGroupSearch(e.target.value)}
                      placeholder="Search WhatsApp groups by name, purpose, or invite link..."
                      className="w-full rounded-lg border border-gray-200 bg-[#F0F2F5]/60 pl-9 pr-8 py-2 text-xs focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#00A884]/30 focus:border-[#00A884]"
                    />
                    {groupSearch && (
                      <button
                        type="button"
                        onClick={() => setGroupSearch('')}
                        className="absolute right-2.5 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>

                  {/* Scrollable Group Picker */}
                  <div className="max-h-[45vh] overflow-y-auto rounded-lg border border-gray-200 divide-y divide-gray-100">
                    {filteredExistingGroups.length === 0 ? (
                      <div className="p-4 text-center text-xs text-gray-500">
                        No matching groups.{' '}
                        <button
                          type="button"
                          onClick={() => {
                            setNewGroup((g) => ({ ...g, name: groupSearch }));
                            setAddMode('new');
                          }}
                          className="font-semibold text-[#008069] hover:underline"
                        >
                          Create &ldquo;{groupSearch || 'New Group'}&rdquo; →
                        </button>
                      </div>
                    ) : (
                      filteredExistingGroups.map((g: any) => {
                        const isSelected = String(g.id) === selectedGroupId;
                        const alreadyLinked = linkedGroupIds.has(g.id);
                        const isRenamingThis = renamingGroupId === g.id;
                        const toggleSelectGroup = () => {
                          if (isRenamingThis) return;
                          if (isSelected) {
                            setSelectedGroupId('');
                            setAttachInviteLink('');
                            return;
                          }
                          setSelectedGroupId(String(g.id));
                          if (g.tag) setSelectedTags([g.tag]);
                          setAttachInviteLink('');
                        };
                        return (
                          <div
                            key={g.id}
                            role="button"
                            tabIndex={0}
                            onClick={toggleSelectGroup}
                            onKeyDown={(e) => {
                              if (e.key === 'Enter' || e.key === ' ') {
                                e.preventDefault();
                                toggleSelectGroup();
                              }
                            }}
                            className={`w-full px-3 py-2.5 flex items-center justify-between gap-2 text-left transition-colors cursor-pointer ${
                              isSelected ? 'bg-[#E7FCE8]' : 'hover:bg-gray-50'
                            }`}
                          >
                            <div className="flex items-center gap-2.5 min-w-0 flex-1">
                              <div
                                className={`h-7 w-7 rounded-full flex items-center justify-center text-[10px] font-bold flex-shrink-0 ${
                                  isSelected
                                    ? 'bg-[#00A884] text-white'
                                    : 'bg-gray-100 text-gray-600'
                                }`}
                              >
                                {isSelected ? <Check className="h-3.5 w-3.5" /> : getInitials(g.name)}
                              </div>
                              <div className="min-w-0 flex-1">
                                {isRenamingThis ? (
                                  <div
                                    className="flex items-center gap-1 mb-1"
                                    onClick={(e) => e.stopPropagation()}
                                  >
                                    <input
                                      type="text"
                                      value={renameValue}
                                      onChange={(e) => setRenameValue(e.target.value)}
                                      onKeyDown={(e) => {
                                        e.stopPropagation();
                                        if (e.key === 'Enter' && renameValue.trim()) {
                                          e.preventDefault();
                                          renameGroupMutation.mutate({
                                            groupId: g.id,
                                            name: renameValue,
                                          });
                                        } else if (e.key === 'Escape') {
                                          setRenamingGroupId(null);
                                        }
                                      }}
                                      placeholder="Group name"
                                      autoFocus
                                      className="flex-1 min-w-0 rounded border border-[#00A884] bg-white px-2 py-0.5 text-xs font-semibold text-gray-900 focus:outline-none focus:ring-2 focus:ring-[#00A884]/30"
                                    />
                                    <button
                                      type="button"
                                      disabled={!renameValue.trim() || renameGroupMutation.isPending}
                                      onClick={(e) => {
                                        e.stopPropagation();
                                        renameGroupMutation.mutate({
                                          groupId: g.id,
                                          name: renameValue,
                                        });
                                      }}
                                      className="p-1 rounded bg-[#00A884] text-white hover:bg-[#008f70] disabled:opacity-50"
                                      title="Save group name"
                                    >
                                      <Check className="h-3 w-3" />
                                    </button>
                                    <button
                                      type="button"
                                      onClick={(e) => {
                                        e.stopPropagation();
                                        setRenamingGroupId(null);
                                      }}
                                      className="p-1 rounded bg-gray-100 text-gray-600 hover:bg-gray-200"
                                      title="Cancel"
                                    >
                                      <X className="h-3 w-3" />
                                    </button>
                                  </div>
                                ) : (
                                  <div className="flex items-center gap-1.5">
                                    <span className="text-xs font-semibold text-gray-900 truncate">
                                      {g.name}
                                    </span>
                                    {alreadyLinked && (
                                      <span className="rounded bg-gray-100 px-1.5 py-0.5 text-[10px] font-medium text-gray-600">
                                        Linked
                                      </span>
                                    )}
                                  </div>
                                )}
                                <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] text-gray-500">
                                  <span
                                    className={`rounded-full px-2 py-0.5 text-[10px] font-semibold border ${tagBadgeClass(g.tag)}`}
                                  >
                                    {tagLabel(g.tag)}
                                  </span>
                                  <span className={g.group_jid ? 'text-[#008069]' : 'text-amber-600'}>
                                    {g.group_jid ? 'Verified' : 'Unverified'}
                                  </span>
                                  <span>•</span>
                                  <span>{g.customers_count ?? 0} cust.</span>
                                  {g.group_link ? (
                                    <>
                                      <span>•</span>
                                      <span className="text-[#008069]">Has Link</span>
                                    </>
                                  ) : (
                                    <>
                                      <span>•</span>
                                      <span className="text-gray-400">No Link</span>
                                    </>
                                  )}
                                </div>
                              </div>
                            </div>
                            <div className="flex items-center gap-1 flex-shrink-0">
                              {!isRenamingThis && (
                                <>
                                  <button
                                    type="button"
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      setRenamingGroupId(g.id);
                                      setRenameValue(g.name || '');
                                    }}
                                    className="p-1 rounded text-gray-400 hover:text-[#008069] hover:bg-gray-100 transition-colors"
                                    title="Edit group name"
                                  >
                                    <Edit3 className="h-3.5 w-3.5" />
                                  </button>
                                  <button
                                    type="button"
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      setDeletingGroup(g);
                                    }}
                                    className="p-1 rounded text-gray-400 hover:text-red-600 hover:bg-red-50 transition-colors"
                                    title="Delete group permanently"
                                  >
                                    <Trash2 className="h-3.5 w-3.5" />
                                  </button>
                                </>
                              )}
                              {isSelected && (
                                <span className="inline-flex items-center gap-1 rounded-full bg-white/90 px-2 py-0.5 text-[10px] font-semibold text-[#075E54] border border-[#9AE6B4] flex-shrink-0">
                                  Selected <X className="h-3 w-3" />
                                </span>
                              )}
                            </div>
                          </div>
                        );
                      })
                    )}
                  </div>

                  {/* Optional Quick-Attach Invite Link if selected group has none */}
                  {selectedGroupObj && !selectedGroupObj.group_link && (
                    <Input
                      label="Attach WhatsApp Invite Link (optional)"
                      value={attachInviteLink}
                      onChange={(e) => setAttachInviteLink(e.target.value)}
                      placeholder="https://chat.whatsapp.com/..."
                    />
                  )}

                  <div className="space-y-2.5">
                    <div>
                      <div className="flex items-center justify-between mb-1.5">
                        <label className="block text-xs font-medium text-gray-700">
                          Tags / Purposes (select 1 or more)
                        </label>
                        <button
                          type="button"
                          onClick={() => {
                            if (!editingPurposes) {
                              const nextDraft: Record<string, { label: string; description: string }> = {};
                              tagOptions.forEach((o) => {
                                nextDraft[o.value] = { label: o.label, description: o.description };
                              });
                              setPurposeDraft(nextDraft);
                            }
                            setEditingPurposes((v) => !v);
                          }}
                          className="text-[11px] font-medium text-[#008069] hover:underline inline-flex items-center gap-1"
                        >
                          <Edit3 className="h-3 w-3" />
                          {editingPurposes ? 'Close Editor' : 'Edit Names / + Add'}
                        </button>
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {tagOptions.map((opt) => {
                          const checked = selectedTags.includes(opt.value);
                          return (
                            <button
                              key={opt.value}
                              type="button"
                              onClick={() =>
                                setSelectedTags((prev) =>
                                  prev.includes(opt.value)
                                    ? prev.length > 1
                                      ? prev.filter((t) => t !== opt.value)
                                      : prev
                                    : [...prev, opt.value],
                                )
                              }
                              className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-semibold border transition-all ${
                                checked
                                  ? 'bg-[#075E54] text-white border-[#075E54] shadow-sm'
                                  : `${tagBadgeClass(opt.value)} opacity-80 hover:opacity-100`
                              }`}
                            >
                              {checked && <Check className="h-3 w-3" />}
                              {opt.label}
                            </button>
                          );
                        })}
                      </div>
                      {selectedTags.length === 1 && tagDescription(selectedTags[0]) && (
                        <p className="mt-1.5 text-[11px] text-gray-500">{tagDescription(selectedTags[0])}</p>
                      )}
                    </div>
                    <Button
                      type="button"
                      size="sm"
                      className="!bg-[#00A884] hover:!bg-[#008f70] !text-white w-full"
                      disabled={!selectedGroupId || selectedTags.length === 0 || linkMutation.isPending}
                      onClick={async () => {
                        for (let i = 0; i < selectedTags.length; i++) {
                          const tagVal = selectedTags[i];
                          await linkMutation.mutateAsync({
                            customer_id: customer.id,
                            waba_group_id: Number(selectedGroupId),
                            tag: tagVal,
                            notify_on_checkin:
                              tagVal === 'attendance_checkin' || tagVal === 'mt_group',
                            notify_on_invoice:
                              tagVal === 'credit_invoice' || tagVal === 'mt_group' || tagVal === 'ledger',
                            notify_on_reminder: tagVal === 'payment_reminder',
                            attachLink: i === 0 ? attachInviteLink : undefined,
                          });
                        }
                      }}
                    >
                      {linkMutation.isPending
                        ? 'Linking…'
                        : selectedTags.length > 1
                        ? `Link Group with ${selectedTags.length} Tags`
                        : 'Link Selected Group'}
                    </Button>
                  </div>
                </div>
              ) : (
                <div className="p-4 space-y-3">
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <Input
                      label="WhatsApp Invite Link"
                      value={newGroup.group_link}
                      onChange={(e) => setNewGroup((g) => ({ ...g, group_link: e.target.value }))}
                      placeholder="https://chat.whatsapp.com/..."
                    />
                    <Input
                      label="Group Name *"
                      value={newGroup.name}
                      onChange={(e) => setNewGroup((g) => ({ ...g, name: e.target.value }))}
                      placeholder="e.g. Bills Lucky Asta"
                    />
                  </div>

                  {matchedNewLinkGroup && (
                    <div className="rounded-lg bg-[#E7FCE8] border border-[#B9F3C6] px-3 py-2 text-xs text-[#075E54]">
                      Matches existing group <strong>{matchedNewLinkGroup.name}</strong> — will link it directly.
                    </div>
                  )}

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 items-end">
                    <div>
                      <div className="flex items-center justify-between mb-1">
                        <label className="block text-xs font-medium text-gray-700">Purpose</label>
                        <button
                          type="button"
                          onClick={() => {
                            if (!editingPurposes) {
                              const nextDraft: Record<string, { label: string; description: string }> = {};
                              tagOptions.forEach((o) => {
                                nextDraft[o.value] = { label: o.label, description: o.description };
                              });
                              setPurposeDraft(nextDraft);
                            }
                            setEditingPurposes((v) => !v);
                          }}
                          className="text-[11px] font-medium text-[#008069] hover:underline inline-flex items-center gap-1"
                        >
                          <Edit3 className="h-3 w-3" />
                          {editingPurposes ? 'Close Editor' : 'Edit Names'}
                        </button>
                      </div>
                      <Select
                        value={newGroup.tag}
                        onChange={(e) => setNewGroup((g) => ({ ...g, tag: e.target.value }))}
                      >
                        {tagOptions.map((opt) => (
                          <option key={opt.value} value={opt.value}>
                            {opt.label}
                          </option>
                        ))}
                      </Select>
                      {tagDescription(newGroup.tag) && (
                        <p className="mt-1 text-[11px] text-gray-500">{tagDescription(newGroup.tag)}</p>
                      )}
                    </div>
                    <Button
                      type="button"
                      size="sm"
                      className="!bg-[#00A884] hover:!bg-[#008f70] !text-white"
                      disabled={
                        (!newGroup.name.trim() && !matchedNewLinkGroup) || createAndLinkMutation.isPending
                      }
                      onClick={() => createAndLinkMutation.mutate()}
                    >
                      {createAndLinkMutation.isPending
                        ? 'Saving…'
                        : matchedNewLinkGroup
                        ? 'Link Existing Group'
                        : 'Create & Link'}
                    </Button>
                  </div>
                </div>
              )}

              {/* Inline Purpose Menu Names & Descriptions Editor */}
              {editingPurposes && (
                <div className="border-t border-gray-200 bg-gray-50 p-4 space-y-3">
                  <div className="flex items-center justify-between">
                    <div>
                      <h5 className="text-xs font-semibold text-gray-900">Customize Purpose Menu Names</h5>
                      <p className="text-[11px] text-gray-500">
                        Edit the display name and helper text for each option.
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => {
                        const defaults: Record<string, { label: string; description: string }> = {};
                        DEFAULT_TAG_OPTIONS.forEach((o) => {
                          defaults[o.value] = { label: o.label, description: o.description };
                        });
                        setPurposeDraft(defaults);
                      }}
                      className="text-[11px] font-medium text-gray-600 hover:text-gray-900 hover:underline"
                    >
                      Reset Defaults
                    </button>
                  </div>

                  <div className="space-y-2.5 max-h-64 overflow-y-auto pr-1">
                    {Object.entries(purposeDraft).map(([key, entry]) => {
                      const isBuiltIn = defaultKeys.has(key);
                      const fallback = DEFAULT_TAG_OPTIONS.find((o) => o.value === key);
                      return (
                        <div key={key} className="rounded-lg bg-white border border-gray-200 p-2.5 space-y-1.5">
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-[10px] font-mono uppercase text-gray-400">{key}</span>
                            {!isBuiltIn && (
                              <button
                                type="button"
                                onClick={() =>
                                  setPurposeDraft((d) => {
                                    const copy = { ...d };
                                    delete copy[key];
                                    return copy;
                                  })
                                }
                                className="text-red-500 hover:text-red-700 p-0.5"
                                title="Remove custom purpose"
                              >
                                <Trash2 className="h-3 w-3" />
                              </button>
                            )}
                          </div>
                          <input
                            type="text"
                            value={entry.label}
                            onChange={(e) =>
                              setPurposeDraft((d) => ({
                                ...d,
                                [key]: { ...entry, label: e.target.value },
                              }))
                            }
                            placeholder={fallback?.label || 'Purpose name'}
                            className="w-full rounded border border-gray-200 px-2.5 py-1 text-xs font-medium text-gray-900 focus:outline-none focus:ring-1 focus:ring-[#00A884] focus:border-[#00A884]"
                          />
                          <input
                            type="text"
                            value={entry.description}
                            onChange={(e) =>
                              setPurposeDraft((d) => ({
                                ...d,
                                [key]: { ...entry, description: e.target.value },
                              }))
                            }
                            placeholder={fallback?.description || 'Helper description (optional)'}
                            className="w-full rounded border border-gray-200 px-2.5 py-1 text-[11px] text-gray-600 focus:outline-none focus:ring-1 focus:ring-[#00A884] focus:border-[#00A884]"
                          />
                        </div>
                      );
                    })}
                  </div>

                  {/* Add New Custom Purpose */}
                  <div className="rounded-lg border border-dashed border-[#00A884]/50 bg-[#E7FCE8]/40 p-2.5 space-y-2">
                    <div className="text-[11px] font-semibold text-[#075E54]">+ Add New Purpose</div>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                      <input
                        type="text"
                        value={newPurposeName}
                        onChange={(e) => setNewPurposeName(e.target.value)}
                        placeholder="Purpose name (e.g. Dispatch Updates)"
                        className="w-full rounded border border-gray-200 bg-white px-2.5 py-1.5 text-xs focus:outline-none focus:ring-1 focus:ring-[#00A884] focus:border-[#00A884]"
                      />
                      <input
                        type="text"
                        value={newPurposeDesc}
                        onChange={(e) => setNewPurposeDesc(e.target.value)}
                        placeholder="Short description (optional)"
                        className="w-full rounded border border-gray-200 bg-white px-2.5 py-1.5 text-xs focus:outline-none focus:ring-1 focus:ring-[#00A884] focus:border-[#00A884]"
                      />
                    </div>
                    <div className="flex justify-end">
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        disabled={!newPurposeName.trim()}
                        onClick={() => {
                          const label = newPurposeName.trim();
                          if (!label) return;
                          const slug =
                            label
                              .toLowerCase()
                              .replace(/[^a-z0-9]+/g, '_')
                              .replace(/^_+|_+$/g, '')
                              .slice(0, 48) || `custom_${Date.now()}`;
                          const key = purposeDraft[slug] ? `${slug}_${Date.now().toString().slice(-4)}` : slug;
                          setPurposeDraft((d) => ({
                            ...d,
                            [key]: { label, description: newPurposeDesc.trim() },
                          }));
                          setNewPurposeName('');
                          setNewPurposeDesc('');
                        }}
                        className="bg-white"
                      >
                        <Plus className="h-3.5 w-3.5 mr-1" />
                        Add to List
                      </Button>
                    </div>
                  </div>

                  <div className="flex justify-end gap-2">
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => setEditingPurposes(false)}
                      disabled={savePurposeLabelsMutation.isPending}
                    >
                      Cancel
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      className="!bg-[#00A884] hover:!bg-[#008f70] !text-white"
                      disabled={savePurposeLabelsMutation.isPending}
                      onClick={() => savePurposeLabelsMutation.mutate(purposeDraft)}
                    >
                      {savePurposeLabelsMutation.isPending ? 'Saving…' : 'Save Menu Names'}
                    </Button>
                  </div>
                </div>
              )}
            </div>
            </div>
          </div>
        </div>
      </div>

      {deletingGroup && (
        <div
          className="fixed inset-0 z-[60] flex items-center justify-center bg-black/50 p-4"
          onClick={() => !deleteGroupMutation.isPending && setDeletingGroup(null)}
        >
          <div
            className="w-full max-w-lg rounded-2xl bg-white shadow-2xl border border-red-200 overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="bg-red-50 border-b border-red-100 px-5 py-3.5 flex items-center justify-between">
              <div className="flex items-center gap-2 text-red-900">
                <AlertTriangle className="h-5 w-5 text-red-600 flex-shrink-0" />
                <div>
                  <h3 className="text-sm font-bold">Delete WhatsApp Group?</h3>
                  <p className="text-xs text-red-700">
                    Review everything affected before permanently deleting.
                  </p>
                </div>
              </div>
              <button
                type="button"
                disabled={deleteGroupMutation.isPending}
                onClick={() => setDeletingGroup(null)}
                className="p-1 rounded-lg text-red-600 hover:bg-red-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="p-5 space-y-4 text-xs">
              <div className="rounded-xl bg-gray-50 border border-gray-200 p-3 space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-bold text-sm text-gray-900">{deletingGroup.name}</span>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-semibold border ${tagBadgeClass(deletingGroup.tag)}`}
                  >
                    {tagLabel(deletingGroup.tag)}
                  </span>
                </div>
                {deletingGroup.group_link && (
                  <p className="text-[11px] text-gray-500 break-all">{deletingGroup.group_link}</p>
                )}
              </div>

              <div className="space-y-1.5">
                <div className="font-semibold text-gray-800 flex items-center justify-between">
                  <span>Affected Customer Links</span>
                  {!loadingAffected && (
                    <span className="rounded-full bg-red-100 text-red-800 px-2 py-0.5 text-[10px] font-bold">
                      {deletingAffectedLinks.length} link(s)
                    </span>
                  )}
                </div>

                {loadingAffected ? (
                  <p className="text-gray-500 py-2">Checking affected customers…</p>
                ) : deletingAffectedLinks.length === 0 ? (
                  <div className="rounded-lg bg-emerald-50 border border-emerald-200 px-3 py-2 text-emerald-800">
                    No customers are currently linked to this group. Safe to delete.
                  </div>
                ) : (
                  <div className="max-h-44 overflow-y-auto rounded-lg border border-red-200 divide-y divide-red-100 bg-red-50/30">
                    {deletingAffectedLinks.map((lnk: any) => (
                      <div key={lnk.id} className="px-3 py-2 flex items-center justify-between gap-2">
                        <span className="font-medium text-gray-900 truncate">
                          {lnk.customer_name || `Customer #${lnk.customer}`}
                        </span>
                        <div className="flex items-center gap-1.5 flex-shrink-0">
                          <span
                            className={`rounded-full px-2 py-0.5 text-[10px] font-semibold border ${tagBadgeClass(lnk.tag)}`}
                          >
                            {tagLabel(lnk.tag)}
                          </span>
                          {lnk.is_active === false && (
                            <span className="rounded bg-gray-100 px-1.5 py-0.5 text-[10px] text-gray-600">
                              Paused
                            </span>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {(deletingGroup.category_names?.length > 0 || deletingGroup.brand_names?.length > 0) && (
                <div className="rounded-lg bg-amber-50 border border-amber-200 px-3 py-2 text-amber-900">
                  <strong>Affected 10 AM Stock Sync:</strong>{' '}
                  {[...(deletingGroup.category_names || []), ...(deletingGroup.brand_names || [])].join(', ')}
                </div>
              )}

              <p className="text-[11px] text-gray-500">
                Deleting this group permanently removes it and stops all automated messages to its linked
                customers. Past dispatch history logs are kept.
              </p>

              <div className="flex justify-end gap-2 pt-1">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={deleteGroupMutation.isPending}
                  onClick={() => setDeletingGroup(null)}
                >
                  Cancel
                </Button>
                <Button
                  type="button"
                  size="sm"
                  className="!bg-red-600 hover:!bg-red-700 !text-white"
                  disabled={deleteGroupMutation.isPending || loadingAffected}
                  onClick={() => deleteGroupMutation.mutate(deletingGroup.id)}
                >
                  {deleteGroupMutation.isPending ? 'Deleting…' : 'Delete Group Permanently'}
                </Button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
