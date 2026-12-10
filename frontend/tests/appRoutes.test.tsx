import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Link, Outlet } from 'react-router-dom';
import { useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query';
import App from '../src/App';

const cartFetch = vi.fn(async () => 'fresh cart');
let queryClient: QueryClient;

vi.mock('../src/lib/auth', () => ({
  auth: {
    isMainAuthenticated: () => true,
    isCreditAuthenticated: () => false,
    isSalaryBookAuthenticated: () => false,
    getUser: () => ({ groups: ['Admin'] }),
  },
}));
vi.mock('../src/components/layout/Layout', () => ({
  default: () => <><Link to="/dashboard">Dashboard link</Link><Link to="/pos">POS link</Link><Outlet /></>,
}));
vi.mock('../src/pages/pos/POS', () => ({
  default: () => {
    queryClient = useQueryClient();
    const { data } = useQuery({ queryKey: ['test-cart'], queryFn: cartFetch, refetchOnMount: false });
    return <div>POS page {data}</div>;
  },
}));
vi.mock('../src/pages/dashboard/Dashboard', () => ({ default: () => <div>Dashboard page</div> }));
vi.mock('../src/pages/ledger/LedgerDetail', async () => {
  const { useParams } = await import('react-router-dom');
  return { default: () => <div>Ledger customer {useParams().customerId}</div> };
});

afterEach(cleanup);

describe('main app routes', () => {
  it.each(['/', '/pos'])('opens POS at %s', async (path) => {
    window.history.replaceState({}, '', path);
    render(<App />);
    expect(await screen.findByText(/POS page/)).toBeTruthy();
  });

  it('opens the dashboard only on its own route', async () => {
    window.history.replaceState({}, '', '/dashboard');
    render(<App />);
    expect(await screen.findByText('Dashboard page')).toBeTruthy();
  });

  it('preserves customer IDs in ledger links', async () => {
    window.history.replaceState({}, '', '/ledger/42');
    render(<App />);
    expect(await screen.findByText('Ledger customer 42')).toBeTruthy();
  });

  it('reloads cart data after leaving and returning to POS', async () => {
    cartFetch.mockClear();
    window.history.replaceState({}, '', '/pos');
    render(<App />);
    expect(await screen.findByText('POS page fresh cart')).toBeTruthy();
    fireEvent.click(screen.getByText('Dashboard link'));
    expect(await screen.findByText('Dashboard page')).toBeTruthy();
    await waitFor(() => expect(queryClient.getQueryData(['test-cart'])).toBeUndefined());
    fireEvent.click(screen.getByText('POS link'));
    expect(await screen.findByText('POS page fresh cart')).toBeTruthy();
    expect(cartFetch).toHaveBeenCalledTimes(2);
  });
});
