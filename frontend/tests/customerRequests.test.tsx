import { act, cleanup, render, waitFor } from '@testing-library/react';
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
  await waitFor(() => expect(customersApi.list).toHaveBeenCalledWith({ search: '', exclude_group_name: 'REPAIR' }));
  await act(async () => resolveGroups(response({ results: [{ id: 1, name: 'REPAIR' }] })));
  await waitFor(() => expect(customersApi.groups.list).toHaveBeenCalledTimes(1));
  expect(customersApi.list).toHaveBeenCalledTimes(1);
});
