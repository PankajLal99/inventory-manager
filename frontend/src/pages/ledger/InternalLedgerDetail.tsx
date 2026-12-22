import { useParams, useNavigate, useSearchParams } from 'react-router-dom';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useState, useMemo, useEffect } from 'react';
import { customersApi } from '../../lib/api';
import { auth } from '../../lib/auth';
import { DateRangePreset, formatAmountINR, formatAppDate, toLocalDateString, dateStringWithCurrentTimeISO, amountForInput } from '../../lib/utils';
import Button from '../../components/ui/Button';
import Input from '../../components/ui/Input';
import DatePicker from '../../components/ui/DatePicker';
import DateRangeSelector from '../../components/ui/DateRangeSelector';
import Select from '../../components/ui/Select';
import Modal from '../../components/ui/Modal';
import { toast } from '../../lib/toast';
import {
  ArrowLeft, FileText, FileSpreadsheet, FileText as FileTextIcon,
  Printer, Filter, X, Calendar, Search, Plus, Minus, Pencil, Trash2
} from 'lucide-react';
import * as XLSX from 'xlsx';
import jsPDF from 'jspdf';
import 'jspdf-autotable';
import { format } from 'date-fns';

export default function InternalLedgerDetail() {
  const { customerId } = useParams<{ customerId: string }>();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const internalLedgerListPath = (() => {
    const query = searchParams.toString();
    return query ? `/internal-ledger?${query}` : '/internal-ledger';
  })();

  const [filters, setFilters] = useState({
    dateFrom: '',
    dateTo: '',
    entryType: '',
    search: '',
  });
  const [showFilters, setShowFilters] = useState(false);
  const [datePreset, setDatePreset] = useState<DateRangePreset>('custom');
  const [showEntryForm, setShowEntryForm] = useState(false);
  const [entryType, setEntryType] = useState<'credit' | 'debit'>('credit');
  const [entryPaymentMode, setEntryPaymentMode] = useState<'' | 'cash' | 'upi' | 'mix'>('');
  const [entryCashAmount, setEntryCashAmount] = useState('');
  const [entryUpiAmount, setEntryUpiAmount] = useState('');
  const [entryData, setEntryData] = useState({
    amount: '',
    description: '',
    date: toLocalDateString(new Date())
  });
  const [editingEntry, setEditingEntry] = useState<any>(null);
  const [editEntryData, setEditEntryData] = useState({ amount: '', description: '', date: '', entryType: 'credit' as 'credit' | 'debit', paymentMode: '' as '' | 'cash' | 'upi' | 'mix' });
  const [deletingEntryId, setDeletingEntryId] = useState<number | null>(null);
  const [user, setUser] = useState<any>(null);
  const queryClient = useQueryClient();

  useEffect(() => {
    const loadUser = async () => { try { await auth.loadUser(); setUser(auth.getUser()); } catch (e) {} };
    loadUser();
  }, []);
  const isAdmin = user?.is_admin || user?.is_superuser || user?.is_staff || (user?.groups && user.groups.includes('Admin'));

  // Use Customer API only (Shop Boys are Customers in MTSHOP group)
  const { data: customerData } = useQuery({
    queryKey: ['customer', customerId],
    queryFn: () => customersApi.get(parseInt(customerId || '0')),
    enabled: !!customerId,
    retry: false,
  });


  const { data: ledgerDetail, isLoading } = useQuery({
    queryKey: ['internal-ledger-customer-detail', customerId, filters.dateFrom, filters.dateTo, filters.entryType, filters.search],
    queryFn: () => {
      const params: any = {};
      if (filters.dateFrom) params.date_from = filters.dateFrom;
      if (filters.dateTo) params.date_to = filters.dateTo;
      if (filters.entryType) params.entry_type = filters.entryType;
      if (filters.search) params.search = filters.search;
      return customersApi.internalLedger.customerDetail(parseInt(customerId || '0'), params);
    },
    enabled: !!customerId,
    retry: false,
  });

  const customer = customerData?.data;
  const allEntries = ledgerDetail?.data?.entries || [];
  const finalBalance = ledgerDetail?.data?.final_balance || '0.00';

  const createEntryMutation = useMutation({
    mutationFn: (data: any) => customersApi.internalLedger.entries.create(data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['internal-ledger-customer-detail', customerId] });
      queryClient.invalidateQueries({ queryKey: ['customer', customerId] });
      queryClient.invalidateQueries({ queryKey: ['internal-ledger-summary'] });
      setShowEntryForm(false);
      setEntryData({ amount: '', description: '', date: toLocalDateString(new Date()) });
      toast('Shop boys ledger entry created successfully', 'success');
    },
    onError: (error: any) => {
      toast(error?.response?.data?.error || 'Failed to create shop boys ledger entry', 'error');
    },
  });

  const updateEntryMutation = useMutation({
    mutationFn: ({ id, data }: { id: number; data: any }) => customersApi.internalLedger.entries.update(id, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['internal-ledger-customer-detail', customerId] });
      queryClient.invalidateQueries({ queryKey: ['customer', customerId] });
      queryClient.invalidateQueries({ queryKey: ['internal-ledger-summary'] });
      setEditingEntry(null);
      setEditEntryData({ amount: '', description: '', date: '', entryType: 'credit', paymentMode: '' });
      toast('Entry updated successfully', 'success');
    },
    onError: (error: any) => { toast(error?.response?.data?.error || 'Failed to update entry', 'error'); },
  });

  const deleteEntryMutation = useMutation({
    mutationFn: (id: number) => customersApi.internalLedger.entries.delete(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['internal-ledger-customer-detail', customerId] });
      queryClient.invalidateQueries({ queryKey: ['customer', customerId] });
      queryClient.invalidateQueries({ queryKey: ['internal-ledger-summary'] });
      setDeletingEntryId(null);
      toast('Entry removed successfully', 'success');
    },
    onError: (error: any) => { toast(error?.response?.data?.error || 'Failed to remove entry', 'error'); setDeletingEntryId(null); },
  });

  const handleCreateEntry = (type: 'credit' | 'debit') => {
    setEntryType(type);
    setEntryPaymentMode('');
    setEntryCashAmount('');
    setEntryUpiAmount('');
    setShowEntryForm(true);
  };

  const handleSubmitEntry = (e: React.FormEvent) => {
    e.preventDefault();
    if (!customer) {
      toast('Customer not found', 'error');
      return;
    }
    if (!entryData.amount || parseFloat(entryData.amount) <= 0) {
      toast('Please enter a valid amount', 'error');
      return;
    }

    createEntryMutation.mutate({
      customer: customer.id,
      entry_type: entryType,
      amount: parseFloat(entryData.amount),
      description: (entryData.description || '').trim(),
      payment_mode: entryPaymentMode || undefined,
      cash_amount: entryPaymentMode === 'mix' && entryCashAmount ? parseFloat(entryCashAmount) : undefined,
      upi_amount: entryPaymentMode === 'mix' && entryUpiAmount ? parseFloat(entryUpiAmount) : undefined,
      created_at: entryData.date ? dateStringWithCurrentTimeISO(entryData.date) : undefined,
    });
  };

  const filteredEntries = useMemo(() => {
    return [...allEntries].sort((a, b) =>
      new Date(b.created_at).getTime() - new Date(a.created_at).getTime()
    );
  }, [allEntries]);

  const handleExportExcel = () => {
    const data = filteredEntries.map((entry: any) => ({
      'Date': formatAppDate(entry.created_at, { empty: '' }),
      'Type': entry.entry_type.toUpperCase(),
      'Description': entry.description || '-',
      'Invoice': entry.invoice_number || '-',
      'Debit': entry.entry_type === 'debit' ? formatAmountINR(entry.amount || 0) : '-',
      'Credit': entry.entry_type === 'credit' ? formatAmountINR(entry.amount || 0) : '-',
      'Balance': formatAmountINR(entry.running_balance || 0),
    }));

    const ws = XLSX.utils.json_to_sheet(data);
    const wb = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(wb, ws, 'Ledger Statement');

    const fileName = `internal_ledger_${customer?.name || 'customer'}_${format(new Date(), 'yyyy-MM-dd')}.xlsx`;
    XLSX.writeFile(wb, fileName);
  };

  const handleExportPDF = () => {
    const doc = new jsPDF();

    // Add title
    doc.setFontSize(18);
    doc.text(`${customer?.name || 'Customer'} Internal Ledger Statement`, 14, 20);

    // Add customer info
    doc.setFontSize(10);
    doc.text(`Customer: ${customer?.name || 'N/A'}`, 14, 30);
    if (customer?.phone) {
      doc.text(`Phone: ${customer.phone}`, 14, 36);
    }

    // Add date range if filtered
    if (filters.dateFrom || filters.dateTo) {
      doc.text(
        `Date Range: ${filters.dateFrom || 'Start'} to ${filters.dateTo || 'End'}`,
        14,
        42
      );
    }

    // Add final balance
    doc.setFontSize(12);
    doc.text(
      `Current Balance: ₹${formatAmountINR(finalBalance)}`,
      14,
      50
    );

    // Prepare table data
    const tableData = filteredEntries.map((entry: any) => [
      formatAppDate(entry.created_at, { empty: '' }),
      entry.entry_type.toUpperCase(),
      entry.description || '-',
      entry.invoice_number || '-',
      entry.entry_type === 'debit' ? `₹${formatAmountINR(entry.amount || 0)}` : '-',
      entry.entry_type === 'credit' ? `₹${formatAmountINR(entry.amount || 0)}` : '-',
      `₹${formatAmountINR(entry.running_balance || 0)}`,
    ]);

    (doc as any).autoTable({
      head: [['Date', 'Type', 'Description', 'Invoice', 'Debit', 'Credit', 'Balance']],
      body: tableData,
      startY: 55,
      styles: { fontSize: 8 },
      headStyles: { fillColor: [59, 130, 246] },
    });

    const fileName = `internal_ledger_${customer?.name || 'customer'}_${format(new Date(), 'yyyy-MM-dd')}.pdf`;
    doc.save(fileName);
  };

  const handlePrint = () => {
    const printWindow = window.open('', '_blank');
    if (!printWindow) return;

    const printContent = `
      <!DOCTYPE html>
      <html>
        <head>
          <title>${customer?.name || 'Customer'} Internal Ledger Statement</title>
          <style>
            body { font-family: Arial, sans-serif; margin: 20px; }
            h1 { color: #1f2937; margin-bottom: 10px; }
            .info { color: #6b7280; margin-bottom: 20px; }
            .balance { font-size: 18px; font-weight: bold; margin: 20px 0; }
            .balance.positive { color: #059669; }
            .balance.negative { color: #dc2626; }
            table { width: 100%; border-collapse: collapse; margin-top: 20px; }
            th { background-color: #3b82f6; color: white; padding: 12px; text-align: left; }
            td { padding: 10px; border-bottom: 1px solid #e5e7eb; }
            tr:hover { background-color: #f9fafb; }
            .credit { color: #059669; }
            .debit { color: #dc2626; }
            @media print {
              body { margin: 0; }
              .no-print { display: none; }
            }
          </style>
        </head>
        <body>
          <h1>${customer?.name || 'Customer'} Internal Ledger Statement</h1>
          <div class="info">
            ${customer?.phone ? `<p><strong>Phone:</strong> ${customer.phone}</p>` : ''}
            ${filters.dateFrom || filters.dateTo ?
        `<p><strong>Date Range:</strong> ${filters.dateFrom || 'Start'} to ${filters.dateTo || 'End'}</p>` : ''}
            <p><strong>Total Entries:</strong> ${filteredEntries.length}</p>
          </div>
          <div class="balance ${parseFloat(finalBalance) >= 0 ? 'positive' : 'negative'}">
            Current Balance: ₹${formatAmountINR(finalBalance)}
          </div>
          <table>
            <thead>
              <tr>
                <th>Date</th>
                <th>Type</th>
                <th>Description</th>
                <th>Invoice</th>
                <th>Debit</th>
                <th>Credit</th>
                <th>Balance</th>
              </tr>
            </thead>
            <tbody>
              ${filteredEntries.map((entry: any) => `
                <tr>
                  <td>${formatAppDate(entry.created_at, { empty: '' })}</td>
                  <td>${entry.entry_type.toUpperCase()}</td>
                  <td>${entry.description || '-'}</td>
                  <td>${entry.invoice_number || '-'}</td>
                  <td class="debit">${entry.entry_type === 'debit' ? `₹${formatAmountINR(entry.amount || 0)}` : '-'}</td>
                  <td class="credit">${entry.entry_type === 'credit' ? `₹${formatAmountINR(entry.amount || 0)}` : '-'}</td>
                  <td>₹${formatAmountINR(entry.running_balance || 0)}</td>
                </tr>
              `).join('')}
            </tbody>
          </table>
        </body>
      </html>
    `;

    printWindow.document.write(printContent);
    printWindow.document.close();
    printWindow.print();
  };

  const handleResetFilters = () => {
    setFilters({
      dateFrom: '',
      dateTo: '',
      entryType: '',
      search: '',
    });
    setDatePreset('custom');
  };

  const hasActiveFilters = filters.entryType || filters.search || filters.dateFrom || filters.dateTo;

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-4">
          <Button
            variant="outline"
            onClick={() => {
              if (window.history.length > 1) {
                navigate(-1);
                return;
              }
              navigate(internalLedgerListPath);
            }}
            size="sm"
          >
            <ArrowLeft className="h-4 w-4 mr-2" />
            Back
          </Button>
          <div>
            <h1 className="text-3xl font-bold text-gray-900">
              {customer?.name || 'Customer'} Shop Boys Ledger
            </h1>
            {customer?.phone && (
              <p className="text-sm text-gray-600 mt-1">Phone: {customer.phone}</p>
            )}
          </div>
        </div>
      </div>

      {/* Balance Summary */}
      <div className="bg-white rounded-2xl shadow p-6">
        <div className="flex items-center justify-between">
          <div>
            <p className="text-sm text-gray-600">Current Balance</p>
            <p className={`text-3xl font-bold mt-1 ${parseFloat(finalBalance) >= 0 ? 'text-green-600' : 'text-red-600'
              }`}>
              ₹{formatAmountINR(finalBalance)}
            </p>
          </div>
          <div className="flex gap-2">
            <Button
              onClick={() => handleCreateEntry('credit')}
              className="bg-green-600 hover:bg-green-700"
            >
              <Plus className="h-4 w-4 mr-2" />
              Credit (+)
            </Button>
            <Button
              onClick={() => handleCreateEntry('debit')}
              variant="outline"
              className="border-red-300 text-red-600 hover:bg-red-50"
            >
              <Minus className="h-4 w-4 mr-2" />
              Debit (-)
            </Button>
          </div>
        </div>
      </div>

      {/* Statement Table */}
      <div className="bg-white rounded-2xl shadow p-6">
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-xl font-semibold">Statement</h2>
          <div className="flex gap-2">
            <Button
              variant="outline"
              onClick={() => setShowFilters(!showFilters)}
              className="flex items-center gap-2"
            >
              <Filter className="h-4 w-4" />
              Filters
              {hasActiveFilters && (
                <span className="bg-blue-600 text-white rounded-full w-5 h-5 flex items-center justify-center text-xs">
                  {[filters.entryType, filters.search, filters.dateFrom, filters.dateTo].filter(Boolean).length}
                </span>
              )}
            </Button>
            <Button
              variant="outline"
              onClick={handleExportExcel}
              className="flex items-center gap-2"
            >
              <FileSpreadsheet className="h-4 w-4" />
              Excel
            </Button>
            <Button
              variant="outline"
              onClick={handleExportPDF}
              className="flex items-center gap-2"
            >
              <FileTextIcon className="h-4 w-4" />
              PDF
            </Button>
            <Button
              variant="outline"
              onClick={handlePrint}
              className="flex items-center gap-2"
            >
              <Printer className="h-4 w-4" />
              Print
            </Button>
          </div>
        </div>

        {/* Filters Panel */}
        {showFilters && (
          <div className="border-t pt-4 mt-4 space-y-4">
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
              <div className="lg:col-span-2">
                <label className="block text-sm font-medium text-gray-700 mb-1.5">
                  <Calendar className="h-4 w-4 inline mr-1" />
                  Date Range
                </label>
                <DateRangeSelector
                  preset={datePreset}
                  value={{ startDate: filters.dateFrom, endDate: filters.dateTo }}
                  onChange={({ preset, range }) => {
                    setDatePreset(preset);
                    setFilters({ ...filters, dateFrom: range.startDate, dateTo: range.endDate });
                  }}
                />
              </div>
              <div>
                <Select
                  label="Entry Type"
                  value={filters.entryType}
                  onChange={(e) => setFilters({ ...filters, entryType: e.target.value })}
                >
                  <option value="">All Types</option>
                  <option value="credit">Credit</option>
                  <option value="debit">Debit</option>
                </Select>
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1.5">
                  <Search className="h-4 w-4 inline mr-1" />
                  Search
                </label>
                <Input
                  placeholder="Search description, invoice..."
                  value={filters.search}
                  onChange={(e) => setFilters({ ...filters, search: e.target.value })}
                />
              </div>
            </div>
            <div className="flex justify-end gap-2">
              <Button
                variant="outline"
                onClick={handleResetFilters}
                className="flex items-center gap-2"
              >
                <X className="h-4 w-4" />
                Reset Filters
              </Button>
            </div>
          </div>
        )}

        {isLoading ? (
          <div className="text-center py-8 text-gray-500">Loading...</div>
        ) : filteredEntries && filteredEntries.length > 0 ? (
          <div className="overflow-x-auto mt-6">
            <table className="w-full">
              <thead>
                <tr className="border-b bg-gray-50">
                  <th className="text-left py-3 px-4 font-semibold text-gray-700">Date</th>
                  <th className="text-left py-3 px-4 font-semibold text-gray-700">Type</th>
                  <th className="text-left py-3 px-4 font-semibold text-gray-700">Description</th>
                  <th className="text-left py-3 px-2 font-semibold text-gray-700">Inv#</th>
                  <th className="text-right py-3 px-4 font-semibold text-gray-700">Debit</th>
                  <th className="text-right py-3 px-4 font-semibold text-gray-700">Credit</th>
                  <th className="text-right py-3 px-4 font-semibold text-gray-700">Balance</th>
                  {isAdmin && <th className="text-right py-3 px-4 font-semibold text-gray-700">Actions</th>}
                </tr>
              </thead>
              <tbody>
                {filteredEntries.map((entry: any) => (
                  <tr key={entry.id} className="border-b hover:bg-gray-50 transition-colors">
                    <td className="py-3 px-4 text-gray-700">
                      {formatAppDate(entry.created_at, { empty: '' })}
                    </td>
                    <td className="py-3 px-4">
                      <span className={`px-3 py-1 rounded-full text-xs font-semibold ${entry.entry_type === 'credit'
                          ? 'bg-green-100 text-green-800'
                          : 'bg-red-100 text-red-800'
                        }`}>
                        {entry.entry_type.toUpperCase()}
                      </span>
                    </td>
                    <td className="py-3 px-4 text-gray-700">{entry.description || '-'}</td>
                    <td className="py-3 px-2">
                      {entry.invoice_number ? (
                        <button
                          type="button"
                          onClick={() => navigate(`/invoices/${entry.invoice}`)}
                          className="text-blue-600 hover:underline text-xs font-medium"
                          title={entry.invoice_number}
                        >
                          {entry.invoice_number}
                        </button>
                      ) : (
                        <span className="text-gray-400 text-xs">-</span>
                      )}
                    </td>
                    <td className="py-3 px-4 text-right text-red-600 font-medium">
                      {entry.entry_type === 'debit' ? `₹${formatAmountINR(entry.amount || 0)}` : '-'}
                    </td>
                    <td className="py-3 px-4 text-right text-green-600 font-medium">
                      {entry.entry_type === 'credit' ? `₹${formatAmountINR(entry.amount || 0)}` : '-'}
                    </td>
                    <td className="py-3 px-4 text-right font-semibold text-gray-900">
                      ₹{formatAmountINR(entry.running_balance || 0)}
                    </td>
                    {isAdmin && (
                      <td className="py-3 px-4 text-right">
                        <div className="flex items-center justify-end gap-1">
                          <button type="button" onClick={() => { const descUpper = String(entry.description || '').toUpperCase(); const inferredMode: '' | 'cash' | 'upi' | 'mix' = descUpper.includes('[UPI]') ? 'upi' : descUpper.includes('[MIX') ? 'mix' : descUpper.includes('[CASH]') ? 'cash' : ''; setEditingEntry(entry); setEditEntryData({ amount: amountForInput(entry.amount), description: entry.description || '', date: entry.created_at ? toLocalDateString(entry.created_at) : '', entryType: (entry.entry_type || 'credit') as 'credit' | 'debit', paymentMode: inferredMode }); }} className="p-2 text-gray-500 hover:text-blue-600 rounded" title="Edit"><Pencil className="h-4 w-4" /></button>
                          <button type="button" onClick={() => setDeletingEntryId(entry.id)} className="p-2 text-gray-500 hover:text-red-600 rounded" title="Remove"><Trash2 className="h-4 w-4" /></button>
                        </div>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="mt-4 text-sm text-gray-600">
              Showing <strong>{filteredEntries.length}</strong> of <strong>{allEntries.length}</strong> entries
            </div>
          </div>
        ) : (
          <div className="text-center py-12 text-gray-500">
            <FileText className="h-12 w-12 mx-auto mb-2 text-gray-300" />
            <p>No shop boys ledger entries for this customer</p>
            {hasActiveFilters && (
              <p className="text-sm mt-2">Try adjusting your filters</p>
            )}
          </div>
        )}
      </div>

      {/* Edit Entry Modal (Admin only) */}
      <Modal isOpen={!!editingEntry} onClose={() => { setEditingEntry(null); setEditEntryData({ amount: '', description: '', date: '', entryType: 'credit', paymentMode: '' }); }} title="Edit Entry">
        {editingEntry && (
          <form onSubmit={(e) => { e.preventDefault(); if (!editEntryData.amount || parseFloat(editEntryData.amount) <= 0) { toast('Please enter a valid amount', 'error'); return; } updateEntryMutation.mutate({ id: editingEntry.id, data: { entry_type: editEntryData.entryType, amount: parseFloat(editEntryData.amount), description: (editEntryData.description || '').trim(), payment_mode: editEntryData.paymentMode || undefined, created_at: editEntryData.date ? dateStringWithCurrentTimeISO(editEntryData.date) : undefined } }); }} className="space-y-4">
            <div><label className="block text-sm font-medium text-gray-700 mb-2">Date</label><DatePicker value={editEntryData.date} onChange={(date) => setEditEntryData({ ...editEntryData, date })} required /></div>
            <div><label className="block text-sm font-medium text-gray-700 mb-2">Entry Type</label><Select value={editEntryData.entryType} onChange={(e) => setEditEntryData({ ...editEntryData, entryType: e.target.value as 'credit' | 'debit' })}><option value="credit">Credit</option><option value="debit">Debit</option></Select></div>
            <div><label className="block text-sm font-medium text-gray-700 mb-2">Payment Mode</label><Select value={editEntryData.paymentMode} onChange={(e) => setEditEntryData({ ...editEntryData, paymentMode: e.target.value as '' | 'cash' | 'upi' | 'mix' })}><option value="">Regular / Credit</option><option value="cash">Cash</option><option value="upi">UPI</option><option value="mix">Mix (Cash + UPI)</option></Select></div>
            <div><label className="block text-sm font-medium text-gray-700 mb-2">Amount</label><Input type="number" step="0.01" value={editEntryData.amount} onChange={(e) => setEditEntryData({ ...editEntryData, amount: e.target.value })} required /></div>
            <div><label className="block text-sm font-medium text-gray-700 mb-2">Description</label><textarea className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500" rows={3} value={editEntryData.description} onChange={(e) => setEditEntryData({ ...editEntryData, description: e.target.value })} /></div>
            <div className="flex gap-2 justify-end"><Button type="button" variant="outline" onClick={() => { setEditingEntry(null); setEditEntryData({ amount: '', description: '', date: '', entryType: 'credit', paymentMode: '' }); }}>Cancel</Button><Button type="submit" disabled={updateEntryMutation.isPending}>{updateEntryMutation.isPending ? 'Saving...' : 'Save'}</Button></div>
          </form>
        )}
      </Modal>
      {/* Delete Entry Confirmation (Admin only) */}
      <Modal isOpen={deletingEntryId !== null} onClose={() => setDeletingEntryId(null)} title="Remove entry?">
        <p className="text-gray-600 mb-4">This will remove the entry and adjust the balance. This cannot be undone.</p>
        <div className="flex gap-2 justify-end"><Button variant="outline" onClick={() => setDeletingEntryId(null)}>Cancel</Button><Button className="bg-red-600 hover:bg-red-700" disabled={deleteEntryMutation.isPending} onClick={() => deletingEntryId !== null && deleteEntryMutation.mutate(deletingEntryId)}>{deleteEntryMutation.isPending ? 'Removing...' : 'Remove'}</Button></div>
      </Modal>
      {/* Entry Form Modal */}
      <Modal
        isOpen={showEntryForm}
        onClose={() => {
          setShowEntryForm(false);
          setEntryData({ amount: '', description: '', date: toLocalDateString(new Date()) });
        }}
        title={entryType === 'credit' ? 'Add Credit Entry' : 'Add Debit Entry'}
      >
        <form onSubmit={handleSubmitEntry} className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-2">
              Customer
            </label>
            <Input
              value={customer?.name || ''}
              disabled
              className="bg-gray-100 cursor-not-allowed"
            />
            {customer?.phone && (
              <p className="text-xs text-gray-500 mt-1">Phone: {customer.phone}</p>
            )}
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 mb-2">
              Entry Type
            </label>
            <Select
              value={entryType}
              onChange={(e) => setEntryType(e.target.value as 'credit' | 'debit')}
            >
              <option value="credit">Credit (+)</option>
              <option value="debit">Debit (-)</option>
            </Select>
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 mb-2">
              Payment Mode
            </label>
            <Select
              value={entryPaymentMode}
              onChange={(e) => {
                setEntryPaymentMode(e.target.value as '' | 'cash' | 'upi' | 'mix');
                setEntryCashAmount('');
                setEntryUpiAmount('');
              }}
            >
              <option value="">Regular / Credit</option>
              <option value="cash">Cash</option>
              <option value="upi">UPI</option>
              <option value="mix">Mix (Cash + UPI)</option>
            </Select>
          </div>

          {entryPaymentMode === 'mix' && (
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-gray-700 mb-1">Cash Amount</label>
                <Input
                  type="number"
                  step="0.01"
                  placeholder="Cash ₹"
                  value={entryCashAmount}
                  onChange={(e) => setEntryCashAmount(e.target.value)}
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-gray-700 mb-1">UPI Amount</label>
                <Input
                  type="number"
                  step="0.01"
                  placeholder="UPI ₹"
                  value={entryUpiAmount}
                  onChange={(e) => setEntryUpiAmount(e.target.value)}
                />
              </div>
            </div>
          )}

          <div>
            <label className="block text-sm font-medium text-gray-700 mb-2">
              Date
            </label>
            <DatePicker
              value={entryData.date}
              onChange={(date) => setEntryData({ ...entryData, date })}
              required
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 mb-2">
              Amount
            </label>
            <Input
              type="number"
              step="0.01"
              placeholder="Enter amount"
              value={entryData.amount}
              onChange={(e) => setEntryData({ ...entryData, amount: e.target.value })}
              required
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 mb-2">
              Description
            </label>
            <textarea
              className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500"
              rows={3}
              placeholder="Enter description"
              value={entryData.description}
              onChange={(e) => setEntryData({ ...entryData, description: e.target.value })}
            />
          </div>

          <div className="flex gap-2 justify-end">
            <Button
              type="button"
              variant="outline"
              onClick={() => {
                setShowEntryForm(false);
                setEntryData({ amount: '', description: '', date: toLocalDateString(new Date()) });
              }}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              disabled={createEntryMutation.isPending}
              className={entryType === 'credit' ? 'bg-green-600 hover:bg-green-700' : 'bg-red-600 hover:bg-red-700'}
            >
              {createEntryMutation.isPending ? 'Creating...' : `Create ${entryType === 'credit' ? 'Credit' : 'Debit'} Entry`}
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
