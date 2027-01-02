import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AxiosHeaders, type AxiosResponse } from 'axios';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import Customers from '../src/pages/customers/Customers';
import { customersApi, wabaApi } from '../src/lib/api';

vi.mock('../src/lib/api', () => ({
  customersApi: { groups: { list: vi.fn() }, list: vi.fn() },
  wabaApi: { groups: { list: vi.fn() } },
}));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

function response<T>(data: T): AxiosResponse<T> {
  return { data, status: 200, statusText: 'OK', headers: {}, config: { headers: new AxiosHeaders() } };
}

it('requests customers once with repair groups excluded while groups load', async () => {
  let resolveGroups!: (value: AxiosResponse<{ results: { id: number; name: string }[] }>) => void;
  const groups = new Promise<AxiosResponse<{ results: { id: number; name: string }[] }>>((resolve) => {
    resolveGroups = resolve;
  });
  vi.mocked(customersApi.groups.list).mockReturnValue(groups);
  vi.mocked(customersApi.list).mockResolvedValue(response([]));
  vi.mocked(wabaApi.groups.list).mockResolvedValue(response({ results: [] }));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });

  render(<QueryClientProvider client={client}><MemoryRouter><Customers /></MemoryRouter></QueryClientProvider>);
  await waitFor(() => expect(customersApi.list).toHaveBeenCalledWith({
    search: '',
    exclude_group_name: 'REPAIR',
    limit: 'all',
  }));
  await act(async () => resolveGroups(response({ results: [{ id: 1, name: 'REPAIR' }] })));
  await waitFor(() => expect(customersApi.groups.list).toHaveBeenCalledTimes(1));
  expect(customersApi.list).toHaveBeenCalledTimes(1);
});

it('sends status and group filters to the customer endpoint', async () => {
  vi.mocked(customersApi.groups.list).mockResolvedValue(response([{ id: 2, name: 'Retail' }]));
  vi.mocked(customersApi.list).mockResolvedValue(response([]));
  vi.mocked(wabaApi.groups.list).mockResolvedValue(response({ results: [] }));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });

  render(<QueryClientProvider client={client}><MemoryRouter><Customers /></MemoryRouter></QueryClientProvider>);
  await screen.findByDisplayValue('All Status');
  fireEvent.change(screen.getByDisplayValue('All Status'), { target: { value: 'false' } });
  await waitFor(() => expect(customersApi.list).toHaveBeenLastCalledWith({
    search: '', exclude_group_name: 'REPAIR', limit: 'all', is_active: 'false',
  }));
  const groupSelect = await screen.findByDisplayValue('All Groups');
  fireEvent.change(groupSelect, { target: { value: '2' } });
  await waitFor(() => expect(customersApi.list).toHaveBeenLastCalledWith({
    search: '', exclude_group_name: 'REPAIR', limit: 'all', is_active: 'false', customer_group: '2',
  }));
});

it('does not show results from the previous status while the new filter loads', async () => {
  let resolveFiltered!: (value: AxiosResponse<unknown[]>) => void;
  const filtered = new Promise<AxiosResponse<unknown[]>>((resolve) => {
    resolveFiltered = resolve;
  });
  vi.mocked(customersApi.groups.list).mockResolvedValue(response([]));
  vi.mocked(customersApi.list)
    .mockResolvedValueOnce(response([{ id: 1, name: 'Active customer', is_active: true }]))
    .mockReturnValueOnce(filtered);
  vi.mocked(wabaApi.groups.list).mockResolvedValue(response({ results: [] }));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });

  render(<QueryClientProvider client={client}><MemoryRouter><Customers /></MemoryRouter></QueryClientProvider>);
  expect(await screen.findAllByText('Active customer')).toHaveLength(2);
  fireEvent.change(screen.getByDisplayValue('All Status'), { target: { value: 'false' } });
  await waitFor(() => expect(screen.queryByText('Active customer')).not.toBeInTheDocument());
  await act(async () => resolveFiltered(response([])));
});

it('debounces customer search input instead of filtering on every keystroke', async () => {
  vi.useFakeTimers();
  try {
    vi.mocked(customersApi.groups.list).mockResolvedValue(response([]));
    vi.mocked(customersApi.list).mockResolvedValue(response([]));
    vi.mocked(wabaApi.groups.list).mockResolvedValue(response({ results: [] }));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });

    render(<QueryClientProvider client={client}><MemoryRouter><Customers /></MemoryRouter></QueryClientProvider>);
    await act(async () => {
      await Promise.resolve();
    });
    expect(customersApi.list).toHaveBeenCalledTimes(1);

    const searchInput = screen.getByPlaceholderText('Search customers...');
    fireEvent.change(searchInput, { target: { value: 'A' } });
    fireEvent.change(searchInput, { target: { value: 'Al' } });
    fireEvent.change(searchInput, { target: { value: 'Ali' } });

    expect(customersApi.list).toHaveBeenCalledTimes(1);

    await act(async () => {
      vi.advanceTimersByTime(500);
      await Promise.resolve();
    });

    expect(customersApi.list).toHaveBeenCalledTimes(2);
    expect(customersApi.list).toHaveBeenLastCalledWith({
      search: 'Ali',
      exclude_group_name: 'REPAIR',
      limit: 'all',
    });
  } finally {
    vi.useRealTimers();
  }
});
