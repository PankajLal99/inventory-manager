import { useState, useEffect, useMemo } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { customersApi, wabaApi } from '../../lib/api';
import { formatNumber } from '../../lib/utils';
import { getMobileNumberError, normalizeMobileNumber } from '../../lib/validation';
import Table, { TableRow, TableCell } from '../../components/ui/Table';
import Button from '../../components/ui/Button';
import Input from '../../components/ui/Input';
import Select from '../../components/ui/Select';
import Textarea from '../../components/ui/Textarea';
import Badge from '../../components/ui/Badge';
import Modal from '../../components/ui/Modal';
import PageHeader from '../../components/ui/PageHeader';
import Card from '../../components/ui/Card';
import EmojiFilterBar from '../../components/ui/EmojiFilterBar';
import LoadingState from '../../components/ui/LoadingState';
import EmptyState from '../../components/ui/EmptyState';
import ErrorState from '../../components/ui/ErrorState';
import { Users, Plus, Edit, Trash2, Search, X, Filter, TrendingUp, DollarSign, ArrowRight, MessageSquare, Link2, RefreshCw } from 'lucide-react';
import { toast } from '../../lib/toast';
import { useNavigate } from 'react-router-dom';

export default function Customers() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const [search, setSearch] = useState(searchParams.get('search') || '');
  const [statusFilter, setStatusFilter] = useState(searchParams.get('is_active') || '');
  const [customerGroupFilter, setCustomerGroupFilter] = useState(searchParams.get('customer_group') || '');
  const [emojiFilter, setEmojiFilter] = useState(searchParams.get('emoji') || '');
  const [showForm, setShowForm] = useState(false);
  const [editingCustomer, setEditingCustomer] = useState<number | null>(null);
  const [editingHasCreditCustomer, setEditingHasCreditCustomer] = useState(false);
  const [syncToCreditLedger, setSyncToCreditLedger] = useState(true);
  const [showCreateGroup, setShowCreateGroup] = useState(false);
  const [newGroupData, setNewGroupData] = useState({
    name: '',
    description: '',
    discount_percentage: '0',
  });
  const [formData, setFormData] = useState({
    name: '',
    phone: '',
    email: '',
    address: '',
    customer_group: '',
    credit_limit: '',
    is_active: true,
  });
  const [nameSearchQuery, setNameSearchQuery] = useState('');
  const [debouncedNameSearch, setDebouncedNameSearch] = useState('');
  const [customerToDelete, setCustomerToDelete] = useState<{ id: number; name: string } | null>(null);
  const [wabaModalCustomer, setWabaModalCustomer] = useState<any | null>(null);
  const [selectedWabaGroupId, setSelectedWabaGroupId] = useState('');
  const [wabaLinkTag, setWabaLinkTag] = useState('attendance_checkin');
  const [notifyCheckin, setNotifyCheckin] = useState(true);
  const [notifyInvoice, setNotifyInvoice] = useState(false);
  const [notifyReminder, setNotifyReminder] = useState(false);
  const [showNewWabaGroup, setShowNewWabaGroup] = useState(false);
  const [editingWabaLink, setEditingWabaLink] = useState<any | null>(null);
  const [editWabaLinkForm, setEditWabaLinkForm] = useState({ name: '', group_link: '' });
  const [newWabaGroup, setNewWabaGroup] = useState({
    name: '',
    group_link: '',
    group_jid: '',
    tag: 'attendance_checkin',
    auto_send_attendance: false,
  });
  const queryClient = useQueryClient();

  // Debounce name search
  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedNameSearch(nameSearchQuery);
    }, 500);
    return () => clearTimeout(timer);
  }, [nameSearchQuery]);
  useEffect(() => {
    const urlSearch = searchParams.get('search') || '';
    const urlStatus = searchParams.get('is_active') || '';
    const urlGroup = searchParams.get('customer_group') || '';
    const urlEmoji = searchParams.get('emoji') || '';

    if (urlSearch !== search) setSearch(urlSearch);
    if (urlStatus !== statusFilter) setStatusFilter(urlStatus);
    if (urlGroup !== customerGroupFilter) setCustomerGroupFilter(urlGroup);
    if (urlEmoji !== emojiFilter) setEmojiFilter(urlEmoji);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Update URL params when filters change
  useEffect(() => {
    const params = new URLSearchParams();
    if (search) params.set('search', search);
    if (statusFilter) params.set('is_active', statusFilter);
    if (customerGroupFilter) params.set('customer_group', customerGroupFilter);
    if (emojiFilter) params.set('emoji', emojiFilter);
    setSearchParams(params, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search, statusFilter, customerGroupFilter, emojiFilter]);

  // Fetch customer groups for dropdown
  const { data: customerGroupsData } = useQuery({
    queryKey: ['customer-groups'],
    queryFn: async () => {
      const response = await customersApi.groups.list();
      return response.data;
    },
    retry: false,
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

  const linkWabaMutation = useMutation({
    mutationFn: (payload: any) => wabaApi.customerLinks.upsert(payload),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['customers'] });
      toast('WhatsApp group linked to customer', 'success');
      if (wabaModalCustomer) {
        const fresh = await customersApi.get(wabaModalCustomer.id);
        setWabaModalCustomer(fresh.data);
      }
    },
    onError: (err: any) => toast(err?.response?.data?.detail || 'Failed to link WhatsApp group', 'error'),
  });

  const unlinkWabaMutation = useMutation({
    mutationFn: (linkId: number) => wabaApi.customerLinks.delete(linkId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['customers'] });
      toast('WhatsApp group unlinked', 'success');
      if (wabaModalCustomer) {
        const fresh = await customersApi.get(wabaModalCustomer.id);
        setWabaModalCustomer(fresh.data);
      }
    },
    onError: () => toast('Failed to unlink group', 'error'),
  });

  const editWabaLinkMutation = useMutation({
    mutationFn: async () => {
      if (!editingWabaLink || !wabaModalCustomer) return null;
      const nextName = editWabaLinkForm.name.trim();
      const nextLink = editWabaLinkForm.group_link.trim();
      if (!nextName) throw new Error('Group name is required');

      // 1. Auto-unlink the previous group link from this customer
      await wabaApi.customerLinks.delete(editingWabaLink.id);

      // 2. Reuse matching existing group by invite code/link, or create a new group
      const linkCodeMatch = nextLink.match(/chat\.whatsapp\.com\/([A-Za-z0-9]+)/);
      const linkCode = linkCodeMatch ? linkCodeMatch[1] : nextLink;
      const existingGrp = nextLink
        ? wabaGroupsList.find(
            (g: any) => linkCode && String(g.group_link || '').toLowerCase().includes(linkCode.toLowerCase()),
          )
        : wabaGroupsList.find((g: any) => g.id === editingWabaLink.waba_group_id && g.name === nextName);

      const targetGrp = existingGrp
        ? existingGrp
        : (
            await wabaApi.groups.create({
              name: nextName,
              group_link: nextLink,
              tag: editingWabaLink.tag || 'credit_invoice',
            })
          ).data;

      // 3. Link the new/updated group to this customer preserving tag & notification flags
      await wabaApi.customerLinks.upsert({
        customer_id: wabaModalCustomer.id,
        waba_group_id: targetGrp.id,
        tag: editingWabaLink.tag,
        notify_on_checkin: editingWabaLink.notify_on_checkin,
        notify_on_invoice: editingWabaLink.notify_on_invoice,
        notify_on_reminder: editingWabaLink.notify_on_reminder,
      });
      return targetGrp;
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['waba-groups'] });
      await queryClient.invalidateQueries({ queryKey: ['customers'] });
      setEditingWabaLink(null);
      setEditWabaLinkForm({ name: '', group_link: '' });
      toast('Old group unlinked and new group linked', 'success');
      if (wabaModalCustomer) {
        const fresh = await customersApi.get(wabaModalCustomer.id);
        setWabaModalCustomer(fresh.data);
      }
    },
    onError: (err: any) => {
      const d = err?.response?.data;
      const msg = d?.detail || d?.group_link?.[0] || d?.group_jid?.[0] || err?.message || 'Failed to update group link';
      toast(msg, 'error');
    },
  });

  const createAndLinkWabaGroupMutation = useMutation({
    mutationFn: async () => {
      const linkTrimmed = newWabaGroup.group_link.trim();
      const jidTrimmed = newWabaGroup.group_jid.trim();
      const linkCodeMatch = linkTrimmed.match(/chat\.whatsapp\.com\/([A-Za-z0-9]+)/);
      const linkCode = linkCodeMatch ? linkCodeMatch[1] : linkTrimmed;

      const existingGrp = wabaGroupsList.find((g: any) => {
        if (jidTrimmed && String(g.group_jid || '').trim() === jidTrimmed) return true;
        if (linkCode && String(g.group_link || '').toLowerCase().includes(linkCode.toLowerCase())) return true;
        return false;
      });

      const targetGrp = existingGrp
        ? existingGrp
        : (await wabaApi.groups.create({
            name: newWabaGroup.name.trim(),
            group_link: linkTrimmed,
            group_jid: jidTrimmed,
            tag: newWabaGroup.tag,
            auto_send_attendance: newWabaGroup.auto_send_attendance,
          })).data;

      if (wabaModalCustomer && targetGrp?.id) {
        await wabaApi.customerLinks.upsert({
          customer_id: wabaModalCustomer.id,
          waba_group_id: targetGrp.id,
          tag: newWabaGroup.tag,
          notify_on_checkin: newWabaGroup.tag === 'attendance_checkin' || newWabaGroup.tag === 'mt_group' || newWabaGroup.tag === 'salary',
          notify_on_invoice: newWabaGroup.tag === 'credit_invoice' || newWabaGroup.tag === 'mt_group',
          notify_on_reminder: newWabaGroup.tag === 'payment_reminder',
        });
      }
      return { ...targetGrp, _reused: Boolean(existingGrp) };
    },
    onSuccess: async (createdGrp: any) => {
      await queryClient.invalidateQueries({ queryKey: ['waba-groups'] });
      await queryClient.invalidateQueries({ queryKey: ['customers'] });
      const hadLink = Boolean(newWabaGroup.group_link.trim());
      setShowNewWabaGroup(false);
      setNewWabaGroup({ name: '', group_link: '', group_jid: '', tag: 'credit_invoice', auto_send_attendance: false });
      if (hadLink && !createdGrp?.group_jid) {
        toast('Group linked, but our WhatsApp number is not added to this group yet. Please add our number to the group.', 'error');
      } else if (createdGrp?._reused) {
        toast(`Linked existing group "${createdGrp.name}" to customer`, 'success');
      } else {
        toast('WhatsApp group created & verified', 'success');
      }
      if (wabaModalCustomer) {
        const fresh = await customersApi.get(wabaModalCustomer.id);
        setWabaModalCustomer(fresh.data);
      }
    },
    onError: (err: any) => {
      const d = err?.response?.data;
      const msg = d?.detail || d?.group_link?.[0] || d?.group_jid?.[0] || 'Failed to create WhatsApp group';
      toast(msg, 'error');
    },
  });

  const syncMtMutation = useMutation({
    mutationFn: () => wabaApi.syncMtEmployees(),
    onSuccess: async (res: any) => {
      await queryClient.invalidateQueries({ queryKey: ['customers'] });
      await queryClient.invalidateQueries({ queryKey: ['salary-book'] });
      toast(`MT Employees synced (${res.data?.total_linked ?? 0} linked)`, 'success');
    },
    onError: () => toast('Failed syncing MT Employees', 'error'),
  });

  const { data, isLoading, error } = useQuery({
    queryKey: ['customers', search, emojiFilter, statusFilter, customerGroupFilter],
    queryFn: async () => {
      const params: Record<string, string | number> = { search, exclude_group_name: 'REPAIR' };
      if (emojiFilter) params.emoji = emojiFilter;
      if (statusFilter) params.is_active = statusFilter;
      if (customerGroupFilter) params.customer_group = customerGroupFilter;
      const response = await customersApi.list(params);
      return response.data;
    },
    retry: false,
    placeholderData: (previousData, previousQuery) =>
      previousQuery?.queryKey[3] === statusFilter && previousQuery?.queryKey[4] === customerGroupFilter
        ? previousData
        : undefined,
  });

  const filteredCustomers = useMemo(
    () => !data ? [] : Array.isArray(data) ? data : (data.results || data.data || []),
    [data]
  );

  // Fetch existing customers for name search in modal
  const { data: existingCustomersData } = useQuery({
    queryKey: ['customers-search', debouncedNameSearch],
    queryFn: async () => {
      if (!debouncedNameSearch) return [];
      const response = await customersApi.list({ search: debouncedNameSearch });
      return response.data;
    },
    enabled: !!debouncedNameSearch && showForm && !editingCustomer, // Only run when creating new customer and typed name
  });

  const existingCustomers = useMemo(() => {
    if (!existingCustomersData) return [];
    const list = Array.isArray(existingCustomersData) ? existingCustomersData : (existingCustomersData.results || existingCustomersData.data || []);
    // Filter out exact match to show "Already exists" warning differently if needed, 
    // but request asked to "show existing names like a customer search"
    return list;
  }, [existingCustomersData]);

  const createMutation = useMutation({
    mutationFn: (data: any) => customersApi.create(data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['customers'] });
      setShowForm(false);
      resetForm();
    },
    onError: (error: any) => {
      toast(error?.response?.data?.message || 'Failed to create customer', 'error');
    },
  });

  const updateMutation = useMutation({
    mutationFn: ({ id, data }: { id: number; data: any }) => customersApi.update(id, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['customers'] });
      setShowForm(false);
      setEditingCustomer(null);
      resetForm();
    },
    onError: (error: any) => {
      toast(error?.response?.data?.message || 'Failed to update customer', 'error');
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (id: number) => customersApi.delete(id),
    onSuccess: (_data, deletedId) => {
      setCustomerToDelete(null);
      // Optimistically remove the deleted customer from all customer list caches so the UI updates immediately
      queryClient.setQueriesData({ queryKey: ['customers'] }, (old: any) => {
        if (!old) return old;
        const list = Array.isArray(old) ? old : (old.results ?? old.data ?? []);
        const filtered = list.filter((c: any) => c.id !== deletedId);
        if (Array.isArray(old)) return filtered;
        if (old.results) return { ...old, results: filtered };
        if (old.data) return { ...old, data: filtered };
        return old;
      });
      queryClient.invalidateQueries({ queryKey: ['customers'] });
      queryClient.invalidateQueries({ queryKey: ['all-customers'] });
      toast('Customer deleted successfully', 'success');
    },
    onError: (error: any) => {
      toast(error?.response?.data?.message || 'Failed to delete customer', 'error');
    },
  });

  const createGroupMutation = useMutation({
    mutationFn: (data: any) => customersApi.groups.create(data),
    onSuccess: (response) => {
      queryClient.invalidateQueries({ queryKey: ['customer-groups'] });
      const newGroup = response.data;
      setFormData({ ...formData, customer_group: newGroup.id.toString() });
      setShowCreateGroup(false);
      setNewGroupData({ name: '', description: '', discount_percentage: '0' });
    },
    onError: (error: any) => {
      toast(error?.response?.data?.message || 'Failed to create customer group', 'error');
    },
  });

  const resetForm = () => {
    setFormData({
      name: '',
      phone: '',
      email: '',
      address: '',
      customer_group: '',
      credit_limit: '',
      is_active: true,
    });
    setEditingCustomer(null);
    setShowCreateGroup(false);
    setEditingCustomer(null);
    setShowCreateGroup(false);
    setNewGroupData({ name: '', description: '', discount_percentage: '0' });
    setNameSearchQuery('');
    setDebouncedNameSearch('');
  };

  const handleEdit = (customer: any) => {
    setEditingCustomer(customer.id);
    setEditingHasCreditCustomer(Boolean(customer.has_credit_customer));
    setSyncToCreditLedger(true);
    setFormData({
      name: customer.name || '',
      phone: customer.phone || '',
      email: customer.email || '',
      address: customer.address || '',
      customer_group: customer.customer_group?.toString() || '',
      credit_limit: customer.credit_limit?.toString() || '',
      is_active: customer.is_active !== false,
    });
    setShowForm(true);
  };

  const handleDeleteClick = (customer: any) => {
    setCustomerToDelete({ id: customer.id, name: customer.name || 'this customer' });
  };

  const handleConfirmDelete = () => {
    if (customerToDelete) {
      deleteMutation.mutate(customerToDelete.id);
    }
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const phoneError = getMobileNumberError(formData.phone);
    if (phoneError) {
      toast(phoneError, 'error');
      return;
    }
    const submitData: any = {
      name: formData.name.trim(),
      is_active: formData.is_active,
    };

    if (formData.phone?.trim()) submitData.phone = normalizeMobileNumber(formData.phone);
    if (formData.email?.trim()) submitData.email = formData.email.trim();
    if (formData.address?.trim()) submitData.address = formData.address.trim();
    if (formData.customer_group) submitData.customer_group = parseInt(formData.customer_group);
    if (formData.credit_limit) submitData.credit_limit = parseFloat(formData.credit_limit);

    if (editingCustomer) {
      submitData.sync_to_credit_ledger = syncToCreditLedger;
      updateMutation.mutate({ id: editingCustomer, data: submitData });
    } else {
      createMutation.mutate(submitData);
    }
  };

  const customerGroups = (() => {
    if (!customerGroupsData) return [];
    if (Array.isArray(customerGroupsData.results)) return customerGroupsData.results;
    if (Array.isArray(customerGroupsData.data)) return customerGroupsData.data;
    if (Array.isArray(customerGroupsData)) return customerGroupsData;
    return [];
  })();

  // Calculate totals including Personal Ledger entries (credit_balance already includes both)
  const totals = useMemo(() => {
    if (!filteredCustomers || filteredCustomers.length === 0) {
      return {
        totalCreditBalance: 0,
        totalCreditLimit: 0,
        totalCustomers: 0,
      };
    }

    const totalCreditBalance = filteredCustomers.reduce(
      (sum: number, customer: any) => sum + parseFloat(customer.credit_balance || 0),
      0
    );

    const totalCreditLimit = filteredCustomers.reduce(
      (sum: number, customer: any) => sum + parseFloat(customer.credit_limit || 0),
      0
    );

    return {
      totalCreditBalance,
      totalCreditLimit,
      totalCustomers: filteredCustomers.length,
    };
  }, [filteredCustomers]);

  if (isLoading) {
    return <LoadingState message="Loading customers..." />;
  }

  if (error) {
    return (
      <ErrorState
        message="Error loading customers. Please try again."
        onRetry={() => queryClient.invalidateQueries({ queryKey: ['customers'] })}
      />
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Customers"
        subtitle="Manage your customer database"
        icon={Users}
        action={
          <div className="flex flex-wrap gap-2">
            <Button
              variant="outline"
              onClick={() => syncMtMutation.mutate()}
              disabled={syncMtMutation.isPending}
              className="flex items-center gap-2"
              title="Sync MTSHOP group customers 1:1 with Salary Book employees"
            >
              <RefreshCw className={`h-4 w-4 ${syncMtMutation.isPending ? 'animate-spin' : ''}`} />
              Sync MT Employees
            </Button>
            <Button
              variant="outline"
              onClick={() => navigate('/personal-customers')}
              className="flex items-center gap-2"
            >
              Personal Customers
              <ArrowRight className="h-4 w-4" />
            </Button>
            <Button onClick={() => { resetForm(); setShowForm(true); }}>
              <Plus className="h-4 w-4 mr-2 inline" />
              Add Customer
            </Button>
          </div>
        }
      />

      {/* Summary Cards */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        <Card>
          <div className="flex items-center justify-between">
            <div>
              <p className="text-sm text-gray-600">Total Credit Balance</p>
              <p className="text-2xl font-bold text-gray-900 mt-1">
                ₹{formatNumber(totals.totalCreditBalance)}
              </p>
              <p className="text-xs text-gray-500 mt-1">
                Includes Regular & Personal Ledger
              </p>
            </div>
            <div className="p-3 bg-blue-100 rounded-lg">
              <DollarSign className="h-8 w-8 text-blue-600" />
            </div>
          </div>
        </Card>

        <Card>
          <div className="flex items-center justify-between">
            <div>
              <p className="text-sm text-gray-600">Total Credit Limit</p>
              <p className="text-2xl font-bold text-gray-900 mt-1">
                ₹{formatNumber(totals.totalCreditLimit)}
              </p>
            </div>
            <div className="p-3 bg-green-100 rounded-lg">
              <TrendingUp className="h-8 w-8 text-green-600" />
            </div>
          </div>
        </Card>

        <Card>
          <div className="flex items-center justify-between">
            <div>
              <p className="text-sm text-gray-600">Total Customers</p>
              <p className="text-2xl font-bold text-gray-900 mt-1">
                {totals.totalCustomers}
              </p>
            </div>
            <div className="p-3 bg-purple-100 rounded-lg">
              <Users className="h-8 w-8 text-purple-600" />
            </div>
          </div>
        </Card>
      </div>

      {/* Filters */}
      <Card>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div className="relative">
            <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 h-4 w-4 text-gray-400" />
            <Input
              placeholder="Search customers..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="pl-10"
            />
          </div>
          <Select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            icon={<Filter className="h-4 w-4" />}
          >
            <option value="">All Status</option>
            <option value="true">Active</option>
            <option value="false">Inactive</option>
          </Select>
          <Select
            value={customerGroupFilter}
            onChange={(e) => setCustomerGroupFilter(e.target.value)}
            icon={<Filter className="h-4 w-4" />}
          >
            <option value="">All Groups</option>
            {customerGroups.map((group: any) => (
              <option key={group.id} value={group.id.toString()}>{group.name}</option>
            ))}
          </Select>
        </div>
        <div className="mt-3 pt-3 border-t border-gray-100">
          <EmojiFilterBar value={emojiFilter} onChange={setEmojiFilter} />
        </div>
      </Card>

      {filteredCustomers.length === 0 ? (
        <Card>
          <EmptyState
            icon={Users}
            title="No customers found"
            message="Get started by adding your first customer"
            action={
              <Button onClick={() => { resetForm(); setShowForm(true); }}>
                <Plus className="h-4 w-4 mr-2 inline" />
                Add Customer
              </Button>
            }
          />
        </Card>
      ) : (
        <>
          {/* Desktop Table View */}
          <div className="hidden md:block">
            <Table headers={[
              'Name',
              'Phone',
              'Email',
              'Group',
              { label: 'Credit Balance', align: 'right' },
              'Status',
              { label: 'Actions', align: 'right' }
            ]}>
              {filteredCustomers.map((customer: any) => (
                <TableRow key={customer.id}>
                  <TableCell>
                    <div className="font-medium text-gray-900">{customer.name}</div>
                    {customer.salary_book_employee_code && (
                      <span className="mt-0.5 inline-flex items-center rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700 border border-emerald-200 mr-1">
                        Salary Book: {customer.salary_book_employee_code}
                      </span>
                    )}
                    {Array.isArray(customer.waba_group_links) && customer.waba_group_links.map((lnk: any) => (
                      <span
                        key={lnk.id}
                        className={`mt-0.5 inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-medium border mr-1 ${
                          lnk.is_active === false
                            ? 'bg-gray-100 text-gray-500 border-gray-300 line-through'
                            : 'bg-blue-50 text-blue-700 border-blue-200'
                        }`}
                      >
                        WABA: {lnk.name} · {lnk.tag}
                      </span>
                    ))}
                  </TableCell>
                  <TableCell>
                    <span className="text-gray-600">{customer.phone || '-'}</span>
                  </TableCell>
                  <TableCell>
                    <span className="text-gray-600">{customer.email || '-'}</span>
                  </TableCell>
                  <TableCell>
                    <span className="text-gray-600">
                      {customer.customer_group_name || customer.customer_group?.name || '-'}
                    </span>
                  </TableCell>
                  <TableCell align="right">
                    <span className="font-medium text-gray-900">
                      ₹{formatNumber(customer.credit_balance || 0)}
                    </span>
                  </TableCell>
                  <TableCell>
                    <Badge variant={customer.is_active !== false ? 'success' : 'default'}>
                      {customer.is_active !== false ? 'Active' : 'Inactive'}
                    </Badge>
                  </TableCell>
                  <TableCell align="right">
                    <div className="flex items-center justify-end gap-3">
                      <button
                        onClick={() => setWabaModalCustomer(customer)}
                        className="text-emerald-600 hover:text-emerald-900 transition-colors"
                        title="Manage WhatsApp Groups (WABA)"
                      >
                        <MessageSquare className="h-4 w-4" />
                      </button>
                      <button
                        onClick={() => handleEdit(customer)}
                        className="text-blue-600 hover:text-blue-900 transition-colors"
                        title="Edit"
                      >
                        <Edit className="h-4 w-4" />
                      </button>
                      <button
                        onClick={() => handleDeleteClick(customer)}
                        className="text-red-600 hover:text-red-900 transition-colors"
                        title="Delete"
                        disabled={deleteMutation.isPending}
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </Table>
          </div>
          {/* Mobile Card View */}
          <div className="md:hidden space-y-3">
            {filteredCustomers.map((customer: any) => (
              <div key={customer.id} className="bg-white border border-gray-200 rounded-lg shadow-sm hover:shadow-md transition-shadow">
                <div className="p-4">
                  <div className="flex justify-between items-start mb-3">
                    <div className="flex-1 min-w-0 pr-3">
                      <div className="flex items-center gap-2 mb-1">
                        <Users className="h-4 w-4 text-blue-600 flex-shrink-0" />
                        <h4 className="font-semibold text-gray-900 text-base">{customer.name}</h4>
                      </div>
                      <Badge variant={customer.is_active !== false ? 'success' : 'default'} className="inline-flex">
                        {customer.is_active !== false ? 'Active' : 'Inactive'}
                      </Badge>
                    </div>
                    <div className="flex-shrink-0 flex items-center gap-2">
                      <button
                        onClick={() => setWabaModalCustomer(customer)}
                        className="text-emerald-600 hover:text-emerald-900 transition-colors p-2 hover:bg-emerald-50 rounded-lg"
                        title="WhatsApp Groups"
                      >
                        <MessageSquare className="h-4 w-4" />
                      </button>
                      <button
                        onClick={() => handleEdit(customer)}
                        className="text-blue-600 hover:text-blue-900 transition-colors p-2 hover:bg-blue-50 rounded-lg"
                        title="Edit"
                      >
                        <Edit className="h-4 w-4" />
                      </button>
                      <button
                        onClick={() => handleDeleteClick(customer)}
                        className="text-red-600 hover:text-red-900 transition-colors p-2 hover:bg-red-50 rounded-lg"
                        title="Delete"
                        disabled={deleteMutation.isPending}
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                  </div>
                  <div className="pt-3 border-t border-gray-100 space-y-2">
                    {customer.phone && (
                      <div className="flex items-center gap-2">
                        <span className="text-xs font-medium text-gray-500 uppercase tracking-wide w-20 flex-shrink-0">Phone</span>
                        <span className="text-sm text-gray-900">{customer.phone}</span>
                      </div>
                    )}
                    {customer.email && (
                      <div className="flex items-center gap-2">
                        <span className="text-xs font-medium text-gray-500 uppercase tracking-wide w-20 flex-shrink-0">Email</span>
                        <span className="text-sm text-gray-900 truncate">{customer.email}</span>
                      </div>
                    )}
                    {(customer.customer_group_name || customer.customer_group?.name) && (
                      <div className="flex items-center gap-2">
                        <span className="text-xs font-medium text-gray-500 uppercase tracking-wide w-20 flex-shrink-0">Group</span>
                        <span className="text-sm text-gray-900">{customer.customer_group_name || customer.customer_group?.name}</span>
                      </div>
                    )}
                    <div className="flex items-center justify-between pt-2 border-t border-gray-100">
                      <span className="text-xs font-medium text-gray-500 uppercase tracking-wide">Credit Balance</span>
                      <span className="text-base font-bold text-gray-900">₹{formatNumber(customer.credit_balance || 0)}</span>
                    </div>
                  </div>
                </div>
              </div>
            ))}
          </div>
        </>
      )}

      {showForm && (
        <Modal
          isOpen={showForm}
          onClose={() => { setShowForm(false); resetForm(); }}
          title={editingCustomer ? 'Edit Customer' : 'Add Customer'}
          size="lg"
        >
          <form onSubmit={handleSubmit} className="space-y-5">
            <div>
              <Input
                label="Name"
                value={formData.name}
                onChange={(e) => {
                  setFormData({ ...formData, name: e.target.value });
                  if (!editingCustomer) setNameSearchQuery(e.target.value);
                }}
                required
                placeholder="Enter customer name"
              />
              {!editingCustomer && existingCustomers.length > 0 && (
                <div className="mt-2 p-3 bg-yellow-50 border border-yellow-200 rounded-md">
                  <p className="text-xs font-semibold text-yellow-800 mb-2">Similar existing customers found:</p>
                  <ul className="space-y-1">
                    {existingCustomers.slice(0, 5).map((c: any) => (
                      <li key={c.id} className="text-xs text-yellow-700 flex items-center gap-2">
                        <Users className="h-3 w-3" />
                        <span>{c.name}</span>
                        {c.phone && <span className="text-yellow-600">({c.phone})</span>}
                      </li>
                    ))}
                  </ul>
                  {existingCustomers.some((c: any) => c.name.toLowerCase() === formData.name.toLowerCase().trim()) && (
                    <p className="text-xs font-bold text-red-600 mt-2">
                      Warning: A customer with this exact name already exists. Names must be unique.
                    </p>
                  )}
                </div>
              )}
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
              <Input
                label="Phone"
                type="tel"
                inputMode="tel"
                value={formData.phone}
                onChange={(e) => setFormData({ ...formData, phone: e.target.value })}
                placeholder="Enter phone number"
                error={formData.phone.trim() ? (getMobileNumberError(formData.phone) || undefined) : undefined}
              />
              <Input
                label="Email"
                type="email"
                value={formData.email}
                onChange={(e) => setFormData({ ...formData, email: e.target.value })}
                placeholder="Enter email address"
              />
            </div>
            {editingCustomer && editingHasCreditCustomer && (
              <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 space-y-1.5 text-xs text-amber-950">
                <p className="font-medium">
                  This customer also exists in your Credit Ledger.
                </p>
                <label className="flex items-center gap-2 cursor-pointer font-medium text-gray-800">
                  <input
                    type="checkbox"
                    checked={syncToCreditLedger}
                    onChange={(e) => setSyncToCreditLedger(e.target.checked)}
                    className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                  />
                  <span>Also sync name &amp; profile changes to Credit Ledger</span>
                </label>
              </div>
            )}
            <Textarea
              label="Address"
              rows={3}
              value={formData.address}
              onChange={(e) => setFormData({ ...formData, address: e.target.value })}
              placeholder="Enter customer address"
            />
            <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
              <div>
                <div className="flex items-center justify-between mb-1.5">
                  <label className="block text-sm font-medium text-gray-700">
                    Customer Group
                  </label>
                  {!showCreateGroup && (
                    <button
                      type="button"
                      onClick={() => setShowCreateGroup(true)}
                      className="text-xs text-blue-600 hover:text-blue-700 font-medium"
                    >
                      + Create New
                    </button>
                  )}
                </div>
                {showCreateGroup ? (
                  <div className="space-y-3 p-4 border border-blue-200 bg-blue-50 rounded-lg">
                    <div className="flex items-center justify-between">
                      <h4 className="text-sm font-semibold text-gray-900">Create New Group</h4>
                      <button
                        type="button"
                        onClick={() => {
                          setShowCreateGroup(false);
                          setNewGroupData({ name: '', description: '', discount_percentage: '0' });
                        }}
                        className="text-gray-400 hover:text-gray-600"
                      >
                        <X className="h-4 w-4" />
                      </button>
                    </div>
                    <Input
                      label="Group Name"
                      value={newGroupData.name}
                      onChange={(e) => setNewGroupData({ ...newGroupData, name: e.target.value })}
                      placeholder="Enter group name"
                      required
                    />
                    <Textarea
                      label="Description"
                      rows={2}
                      value={newGroupData.description}
                      onChange={(e) => setNewGroupData({ ...newGroupData, description: e.target.value })}
                      placeholder="Optional description"
                    />
                    <Input
                      label="Discount Percentage"
                      type="number"
                      step="0.01"
                      min="0"
                      max="100"
                      value={newGroupData.discount_percentage}
                      onChange={(e) => setNewGroupData({ ...newGroupData, discount_percentage: e.target.value })}
                      placeholder="0.00"
                    />
                    <div className="flex gap-2 pt-2">
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => {
                          setShowCreateGroup(false);
                          setNewGroupData({ name: '', description: '', discount_percentage: '0' });
                        }}
                        className="flex-1"
                      >
                        Cancel
                      </Button>
                      <Button
                        type="button"
                        size="sm"
                        onClick={() => {
                          if (!newGroupData.name.trim()) {
                            toast('Please enter a group name', 'error');
                            return;
                          }
                          createGroupMutation.mutate({
                            name: newGroupData.name.trim(),
                            description: newGroupData.description.trim() || '',
                            discount_percentage: parseFloat(newGroupData.discount_percentage) || 0,
                            is_active: true,
                          });
                        }}
                        disabled={createGroupMutation.isPending}
                        className="flex-1"
                      >
                        {createGroupMutation.isPending ? 'Creating...' : 'Create Group'}
                      </Button>
                    </div>
                  </div>
                ) : (
                  <Select
                    value={formData.customer_group}
                    onChange={(e) => setFormData({ ...formData, customer_group: e.target.value })}
                  >
                    <option value="">None</option>
                    {customerGroups.map((group: any) => (
                      <option key={group.id} value={group.id}>
                        {group.name}
                      </option>
                    ))}
                  </Select>
                )}
              </div>
              <Input
                label="Credit Limit"
                type="number"
                step="0.01"
                value={formData.credit_limit}
                onChange={(e) => setFormData({ ...formData, credit_limit: e.target.value })}
                placeholder="0.00"
              />
            </div>
            <div className="flex items-center">
              <input
                type="checkbox"
                id="is_active"
                checked={formData.is_active}
                onChange={(e) => setFormData({ ...formData, is_active: e.target.checked })}
                className="h-4 w-4 text-blue-600 focus:ring-blue-500 border-gray-300 rounded"
              />
              <label htmlFor="is_active" className="ml-2 text-sm font-medium text-gray-700">
                Active
              </label>
            </div>
            <div className="flex justify-end space-x-3 pt-4 border-t border-gray-200">
              <Button
                type="button"
                variant="outline"
                onClick={() => { setShowForm(false); resetForm(); }}
              >
                Cancel
              </Button>
              <Button
                type="submit"
                disabled={createMutation.isPending || updateMutation.isPending}
              >
                {(createMutation.isPending || updateMutation.isPending) ? 'Saving...' : 'Save Customer'}
              </Button>
            </div>
          </form>
        </Modal>
      )}

      {customerToDelete && (
        <Modal
          isOpen={!!customerToDelete}
          onClose={() => setCustomerToDelete(null)}
          title="Delete customer?"
          size="md"
        >
          <div className="space-y-4">
            <p className="text-gray-700">
              You are about to delete <strong>{customerToDelete.name}</strong>. This action cannot be undone.
            </p>
            <div className="rounded-lg bg-amber-50 border border-amber-200 p-4 text-sm text-amber-900">
              <p className="font-semibold mb-2">Impact of deleting this customer:</p>
              <ul className="list-disc list-inside space-y-1">
                <li>All ledger entries for this customer will be permanently removed</li>
                <li>Credit balance and transaction history will be lost</li>
                <li>Invoices already created for this customer will remain, but the customer link may be cleared or show as deleted</li>
                <li>This customer will no longer appear in customer lists, ledger, or reports</li>
              </ul>
            </div>
            <p className="text-gray-600 text-sm">
              Consider deactivating the customer instead if you want to keep history but hide them from active lists.
            </p>
            <div className="flex justify-end gap-3 pt-4 border-t border-gray-200">
              <Button
                type="button"
                variant="outline"
                onClick={() => setCustomerToDelete(null)}
              >
                Cancel
              </Button>
              <Button
                type="button"
                variant="danger"
                onClick={handleConfirmDelete}
                disabled={deleteMutation.isPending}
              >
                {deleteMutation.isPending ? 'Deleting...' : 'Delete customer'}
              </Button>
            </div>
          </div>
        </Modal>
      )}

      {wabaModalCustomer && (
        <Modal
          isOpen={!!wabaModalCustomer}
          onClose={() => { setWabaModalCustomer(null); setShowNewWabaGroup(false); setEditingWabaLink(null); }}
          title={`WhatsApp Groups — ${wabaModalCustomer.name}`}
          size="lg"
        >
          {(() => {
            const TAG_OPTIONS = [
              { value: 'credit_invoice', label: 'Bills & Ledger' },
              { value: 'attendance_checkin', label: 'Attendance Check-In' },
              { value: 'salary', label: 'Staff Salary' },
              { value: 'mt_group', label: 'MT Group (Shop Boys / Pending)' },
              { value: 'payment_reminder', label: 'Payment Reminders' },
              { value: 'general', label: 'General' },
            ];
            const tagLabel = (t: string) => TAG_OPTIONS.find((o) => o.value === t)?.label || t;
            return (
          <div className="space-y-5">
            {wabaModalCustomer.salary_book_employee_code && (
              <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs text-emerald-900 flex items-center justify-between">
                <span>
                  Linked Salary Book Employee: <strong>{wabaModalCustomer.salary_book_employee_code}</strong>
                </span>
                <button
                  type="button"
                  onClick={() => navigate(`/salary-book/employees/${wabaModalCustomer.salary_book_employee_id}`)}
                  className="font-semibold text-emerald-700 hover:underline"
                >
                  Open Salary Book →
                </button>
              </div>
            )}

            <div>
              <h4 className="text-sm font-semibold text-gray-900 mb-2">
                Linked Groups ({(wabaModalCustomer.waba_group_links || []).length})
              </h4>
              {(!wabaModalCustomer.waba_group_links || wabaModalCustomer.waba_group_links.length === 0) ? (
                <p className="text-xs text-gray-500 rounded-lg border border-gray-200 bg-gray-50 p-3">
                  No WhatsApp groups linked yet. Choose or create one below.
                </p>
              ) : (
                <div className="divide-y divide-gray-100 rounded-lg border border-gray-200">
                  {wabaModalCustomer.waba_group_links.map((lnk: any) => (
                    <div key={lnk.id} className="p-3 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs">
                      <div className="space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-semibold text-gray-900">{lnk.name}</span>
                          <span className="rounded-full bg-blue-50 px-2.5 py-0.5 text-[11px] font-medium text-blue-700 border border-blue-200">
                            {tagLabel(lnk.tag)}
                          </span>
                          {lnk.group_jid ? (
                            <span
                              className="rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700 border border-emerald-200"
                              title={lnk.group_jid}
                            >
                              ID Verified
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
                        {lnk.group_link && (
                          <a href={lnk.group_link} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-blue-600 hover:underline">
                            <Link2 className="h-3 w-3" /> {lnk.group_link}
                          </a>
                        )}
                      </div>
                      <div className="flex items-center gap-2">
                        {!lnk.group_jid && (
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            onClick={async () => {
                              try {
                                const res = await wabaApi.groups.checkMembership(lnk.waba_group_id);
                                if (res.data?.is_member && res.data?.group_jid) {
                                  toast(`Verified! Group ID extracted: ${res.data.group_jid}`, 'success');
                                  await queryClient.invalidateQueries({ queryKey: ['customers'] });
                                  await queryClient.invalidateQueries({ queryKey: ['waba-groups'] });
                                  const fresh = await customersApi.get(wabaModalCustomer.id);
                                  setWabaModalCustomer(fresh.data);
                                } else {
                                  toast(res.data?.message || 'Our WhatsApp number is not added to this group yet.', 'error');
                                }
                              } catch (e: any) {
                                toast(e?.response?.data?.detail || 'Could not check group membership', 'error');
                              }
                            }}
                          >
                            Verify Group
                          </Button>
                        )}
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          onClick={() => {
                            setEditingWabaLink(lnk);
                            setEditWabaLinkForm({
                              name: lnk.name || '',
                              group_link: lnk.group_link || '',
                            });
                          }}
                        >
                          Edit
                        </Button>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          onClick={() =>
                            linkWabaMutation.mutate({
                              customer_id: wabaModalCustomer.id,
                              waba_group_id: lnk.waba_group_id,
                              tag: lnk.tag,
                              notify_on_checkin: lnk.notify_on_checkin,
                              notify_on_invoice: lnk.notify_on_invoice,
                              notify_on_reminder: lnk.notify_on_reminder,
                              is_active: lnk.is_active === false,
                            })
                          }
                          disabled={linkWabaMutation.isPending}
                        >
                          {lnk.is_active === false ? 'Resume' : 'Pause'}
                        </Button>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          onClick={() => unlinkWabaMutation.mutate(lnk.id)}
                          disabled={unlinkWabaMutation.isPending}
                        >
                          Remove
                        </Button>
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {editingWabaLink && (
                <div className="mt-3 rounded-lg border border-blue-200 bg-blue-50/70 p-3.5 space-y-3">
                  <div className="flex items-center justify-between">
                    <h5 className="text-xs font-semibold text-blue-900">
                      Edit Group — {editingWabaLink.name} (auto-unlinks old group)
                    </h5>
                    <button
                      type="button"
                      onClick={() => setEditingWabaLink(null)}
                      className="text-xs text-blue-700 hover:underline"
                    >
                      Cancel
                    </button>
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <Input
                      label="Group Name *"
                      value={editWabaLinkForm.name}
                      onChange={(e) => setEditWabaLinkForm({ ...editWabaLinkForm, name: e.target.value })}
                      placeholder="e.g. Bills Lucky Asta"
                    />
                    <Input
                      label="WhatsApp Invite Link"
                      value={editWabaLinkForm.group_link}
                      onChange={(e) => setEditWabaLinkForm({ ...editWabaLinkForm, group_link: e.target.value })}
                      placeholder="https://chat.whatsapp.com/..."
                    />
                  </div>
                  <div className="flex justify-end gap-2">
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => setEditingWabaLink(null)}
                      disabled={editWabaLinkMutation.isPending}
                    >
                      Cancel
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      disabled={!editWabaLinkForm.name.trim() || editWabaLinkMutation.isPending}
                      onClick={() => editWabaLinkMutation.mutate()}
                    >
                      {editWabaLinkMutation.isPending ? 'Saving…' : 'Save & Re-link'}
                    </Button>
                  </div>
                </div>
              )}
            </div>

            <div className="rounded-lg border border-gray-200 bg-gray-50/70 p-4 space-y-3">
              <div className="flex items-center justify-between">
                <h4 className="text-sm font-semibold text-gray-900">
                  {showNewWabaGroup ? 'Create New WhatsApp Group' : 'Link a WhatsApp Group'}
                </h4>
                <button
                  type="button"
                  onClick={() => setShowNewWabaGroup((v) => !v)}
                  className="text-xs font-semibold text-blue-600 hover:underline"
                >
                  {showNewWabaGroup ? '← Choose Existing Group' : '+ Create New Group'}
                </button>
              </div>

              {showNewWabaGroup ? (
                <div className="space-y-3">
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <Input
                      label="Group Name *"
                      value={newWabaGroup.name}
                      onChange={(e) => setNewWabaGroup({ ...newWabaGroup, name: e.target.value })}
                      placeholder="e.g. Bills Lucky Asta"
                    />
                    <Input
                      label="WhatsApp Invite Link"
                      value={newWabaGroup.group_link}
                      onChange={(e) => setNewWabaGroup({ ...newWabaGroup, group_link: e.target.value })}
                      placeholder="https://chat.whatsapp.com/..."
                    />
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 items-end">
                    <Select
                      label="Purpose"
                      value={newWabaGroup.tag}
                      onChange={(e) => setNewWabaGroup({ ...newWabaGroup, tag: e.target.value })}
                    >
                      {TAG_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>{opt.label}</option>
                      ))}
                    </Select>
                    <Button
                      type="button"
                      size="sm"
                      disabled={!newWabaGroup.name.trim() || createAndLinkWabaGroupMutation.isPending}
                      onClick={() => createAndLinkWabaGroupMutation.mutate()}
                    >
                      {createAndLinkWabaGroupMutation.isPending ? 'Saving…' : 'Create & Link'}
                    </Button>
                  </div>
                </div>
              ) : (
                <div className="space-y-3">
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <Select
                      label="WhatsApp Group"
                      value={selectedWabaGroupId}
                      onChange={(e) => {
                        const gid = e.target.value;
                        setSelectedWabaGroupId(gid);
                        const grp = wabaGroupsList.find((g: any) => String(g.id) === gid);
                        if (grp?.tag) {
                          const val = grp.tag;
                          setWabaLinkTag(val);
                          setNotifyCheckin(val === 'attendance_checkin' || val === 'mt_group' || val === 'salary');
                          setNotifyInvoice(val === 'credit_invoice' || val === 'mt_group');
                          setNotifyReminder(val === 'payment_reminder');
                        }
                      }}
                    >
                      <option value="">Choose a group…</option>
                      {wabaGroupsList.map((g: any) => (
                        <option key={g.id} value={g.id}>
                          {g.name} ({tagLabel(g.tag)})
                        </option>
                      ))}
                    </Select>
                    <Select
                      label="Purpose"
                      value={wabaLinkTag}
                      onChange={(e) => {
                        const val = e.target.value;
                        setWabaLinkTag(val);
                        setNotifyCheckin(val === 'attendance_checkin' || val === 'mt_group' || val === 'salary');
                        setNotifyInvoice(val === 'credit_invoice' || val === 'mt_group');
                        setNotifyReminder(val === 'payment_reminder');
                      }}
                    >
                      {TAG_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>{opt.label}</option>
                      ))}
                    </Select>
                  </div>
                  <Button
                    type="button"
                    size="sm"
                    disabled={!selectedWabaGroupId || linkWabaMutation.isPending}
                    onClick={() =>
                      linkWabaMutation.mutate({
                        customer_id: wabaModalCustomer.id,
                        waba_group_id: Number(selectedWabaGroupId),
                        tag: wabaLinkTag,
                        notify_on_checkin: notifyCheckin,
                        notify_on_invoice: notifyInvoice,
                        notify_on_reminder: notifyReminder,
                      })
                    }
                  >
                    {linkWabaMutation.isPending ? 'Linking…' : 'Link Group'}
                  </Button>
                </div>
              )}
            </div>
          </div>
            );
          })()}
        </Modal>
      )}
    </div>
  );
}
