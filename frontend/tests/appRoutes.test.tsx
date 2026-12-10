import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Outlet } from 'react-router-dom';
import App from '../src/App';

vi.mock('../src/lib/auth', () => ({
  auth: {
    isMainAuthenticated: () => true,
    isCreditAuthenticated: () => false,
    isSalaryBookAuthenticated: () => false,
    getUser: () => ({ groups: ['Admin'] }),
  },
}));
vi.mock('../src/components/layout/Layout', () => ({ default: () => <Outlet /> }));
vi.mock('../src/pages/pos/POS', () => ({ default: () => <div>POS page</div> }));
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
    expect(await screen.findByText('POS page')).toBeTruthy();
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
});
