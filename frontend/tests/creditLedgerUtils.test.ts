import { describe, it, expect } from 'vitest'
import {
  compareLedgerStatementRows,
  formatDurationYearsMonths,
  ledgerEventTimeMs,
  recalculateLedgerRunningBalances,
} from '../src/pages/credit/creditLedgerUtils'

describe('formatDurationYearsMonths', () => {
  it('keeps short spans as days', () => {
    expect(formatDurationYearsMonths(1)).toBe('1 day')
    expect(formatDurationYearsMonths(29)).toBe('29 days')
  })

  it('formats months under a year', () => {
    expect(formatDurationYearsMonths(45)).toBe('1 month 15 days')
    expect(formatDurationYearsMonths(60)).toBe('2 months')
  })

  it('formats long spans as years then months', () => {
    expect(formatDurationYearsMonths(2003)).toBe('5 years 5 months')
  })
})

describe('ledgerEventTimeMs', () => {
  it('reads 10/06/2026 as 10 June, not 6 October', () => {
    const june = ledgerEventTimeMs('10/06/2026 2:36 PM')
    const july = ledgerEventTimeMs('28/07/2026 11:28 PM')
    expect(june).toBe(new Date(2026, 5, 10, 14, 36).getTime())
    expect(july).toBe(new Date(2026, 6, 28, 23, 28).getTime())
    expect(june).toBeLessThan(july)
  })

  it('prefers event_at_ms over date strings', () => {
    expect(
      ledgerEventTimeMs({
        event_at_ms: 1000,
        created_at: '10/06/2026 2:36 PM',
      })
    ).toBe(1000)
  })
})

describe('compareLedgerStatementRows', () => {
  it('sorts serial-wise by entry id ascending so latest created entry is at the bottom', () => {
    const rows = [
      { id: 3, particulars: 'Backdated Payment', created_at: '24/07/2026 11:28 PM' },
      { id: 1, particulars: 'Dr Sales 1', created_at: '10/06/2026 2:36 PM' },
      { id: 4, particulars: 'Dr Sales 3', created_at: '29/07/2026 5:23 PM' },
      { id: 2, particulars: 'Dr Sales 2', created_at: '26/07/2026 7:16 PM' },
      { id: 5, particulars: 'Cr UPI (Backdated)', created_at: '24/07/2026 10:00 PM' },
    ]
    const sorted = [...rows].sort(compareLedgerStatementRows).map((r) => r.particulars)
    expect(sorted).toEqual([
      'Dr Sales 1',
      'Dr Sales 2',
      'Backdated Payment',
      'Dr Sales 3',
      'Cr UPI (Backdated)',
    ])
  })
})

describe('recalculateLedgerRunningBalances', () => {
  it('recomputes running_balance and balance_side in sorted order from opening balance', () => {
    const rows = [
      { id: 1, debit: '100', credit: '0', running_balance: '999', balance_side: 'Cr' },
      { id: 2, debit: '0', credit: '150', running_balance: '999', balance_side: 'Dr' },
      { id: 3, debit: '75', credit: '0', running_balance: '999', balance_side: 'Cr' },
    ]
    const out = recalculateLedgerRunningBalances(rows, '20', 'Dr')
    expect(out.map((r) => `${r.running_balance} ${r.balance_side}`)).toEqual([
      '120.00 Dr',
      '30.00 Cr',
      '45.00 Dr',
    ])
  })
})
