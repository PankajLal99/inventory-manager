import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CalendarHeart, Plus, Trash2 } from 'lucide-react';
import { salaryBookApi } from '../../lib/api';
import { toast } from '../../lib/toast';
import Input from '../../components/ui/Input';
import Textarea from '../../components/ui/Textarea';
import LoadingState from '../../components/ui/LoadingState';
import ErrorState from '../../components/ui/ErrorState';
import EmptyState from '../../components/ui/EmptyState';
import { PageHeader, SalaryButton, SectionCard } from './ui';
import { apiError } from './utils';

interface ShopHolidayItem {
  id: number;
  date: string;
  name: string;
  notes: string;
  created_by_name?: string;
}

export default function HolidaysPage() {
  const queryClient = useQueryClient();
  const currentYear = new Date().getFullYear();
  const [yearFilter, setYearFilter] = useState<string>(String(currentYear));
  const [date, setDate] = useState('');
  const [name, setName] = useState('');
  const [notes, setNotes] = useState('');

  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ['salary-book', 'holidays', yearFilter],
    queryFn: async () => {
      const params = yearFilter ? { year: Number(yearFilter) } : undefined;
      const res = await salaryBookApi.holidays.list(params);
      return (res.data?.results || []) as ShopHolidayItem[];
    },
  });

  const createMutation = useMutation({
    mutationFn: () =>
      salaryBookApi.holidays.create({
        date,
        name: name.trim() || 'Shop Holiday',
        notes: notes.trim(),
      }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['salary-book'] });
      toast('Paid shop holiday added', 'success');
      setDate('');
      setName('');
      setNotes('');
    },
    onError: (err: any) => {
      const dateErr = err?.response?.data?.date?.[0];
      toast(dateErr || apiError(err, 'Could not add holiday.'), 'error');
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (id: number) => salaryBookApi.holidays.remove(id),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['salary-book'] });
      toast('Holiday removed', 'success');
    },
    onError: (err: any) => toast(apiError(err, 'Could not remove holiday.'), 'error'),
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!date) {
      toast('Please select a holiday date', 'error');
      return;
    }
    createMutation.mutate();
  };

  if (isLoading) return <LoadingState message="Loading holidays..." />;
  if (isError) return <ErrorState message="Could not load holidays." onRetry={refetch} />;

  const holidays = data || [];
  const yearOptions = [currentYear - 1, currentYear, currentYear + 1];

  return (
    <div className="space-y-4 lg:max-w-4xl">
      <PageHeader
        title="Shop Holidays"
        subtitle="Dates added here are paid holidays for all employees (no salary deduction) and are exempted from consecutive late penalties."
      />

      <SectionCard
        title="Add Paid Holiday"
        description="Select a date when the shop is closed or observing a paid holiday."
      >
        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <Input
              label="Holiday Date"
              type="date"
              required
              value={date}
              onChange={(e) => setDate(e.target.value)}
            />
            <Input
              label="Holiday Name"
              placeholder="e.g. Diwali, Shop Closed, Sunday"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </div>
          <Textarea
            label="Notes (optional)"
            rows={2}
            placeholder="Any note about this holiday..."
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
          />
          <div className="flex justify-end">
            <SalaryButton type="submit" loading={createMutation.isPending}>
              <Plus className="h-4 w-4 mr-1.5 inline" />
              Add Paid Holiday
            </SalaryButton>
          </div>
        </form>
      </SectionCard>

      <SectionCard
        title="Configured Holidays"
        actions={
          <select
            value={yearFilter}
            onChange={(e) => setYearFilter(e.target.value)}
            className="text-sm border border-slate-300 rounded-lg px-2.5 py-1.5 bg-white text-slate-700"
          >
            <option value="">All years</option>
            {yearOptions.map((y) => (
              <option key={y} value={String(y)}>
                {y}
              </option>
            ))}
          </select>
        }
      >
        {holidays.length === 0 ? (
          <EmptyState
            icon={CalendarHeart}
            title="No shop holidays added"
            message="Add a date above to mark a paid holiday for your shop."
          />
        ) : (
          <div className="divide-y divide-slate-200">
            {holidays.map((h) => (
              <div
                key={h.id}
                className="py-3 flex items-center justify-between gap-4"
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="font-mono text-sm font-semibold text-slate-900">
                      {h.date}
                    </span>
                    <span className="text-sm font-medium text-slate-800">
                      {h.name || 'Shop Holiday'}
                    </span>
                    <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium bg-emerald-100 text-emerald-800">
                      Paid Holiday
                    </span>
                  </div>
                  {h.notes && (
                    <p className="text-xs text-slate-500 mt-0.5">{h.notes}</p>
                  )}
                </div>
                <button
                  type="button"
                  onClick={() => {
                    if (window.confirm(`Remove holiday on ${h.date}?`)) {
                      deleteMutation.mutate(h.id);
                    }
                  }}
                  disabled={deleteMutation.isPending}
                  className="p-2 rounded-lg text-red-600 hover:bg-red-50 transition-colors shrink-0"
                  title="Remove holiday"
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              </div>
            ))}
          </div>
        )}
      </SectionCard>
    </div>
  );
}
