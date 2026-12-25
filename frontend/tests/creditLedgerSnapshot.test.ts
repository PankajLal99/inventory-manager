import { describe, it, expect } from 'vitest'
import {
  buildCreditLedgerSnapshotPageHtmlList,
  chunkLedgerRowsByDays,
  chunkLedgerRowsForExport,
  ledgerExportSplitExplain,
  ledgerSnapshotPageCount,
} from '../src/pages/credit/creditLedgerSnapshot'

function row(id: number, date: string) {
  return { id, created_at: `${date}T12:00:00` }
}

describe('chunkLedgerRowsByDays', () => {
  it('returns one empty page when there are no rows', () => {
    expect(chunkLedgerRowsByDays([])).toEqual([[]])
  })

  it('keeps entries within 15 days on one page', () => {
    const rows = [row(1, '2026-08-11'), row(2, '2026-07-28')]
    expect(chunkLedgerRowsByDays(rows, 15)).toHaveLength(1)
  })

  it('starts a new page after 15 calendar days in serial order', () => {
    const rows = [row(1, '2026-07-27'), row(2, '2026-08-11')]
    const pages = chunkLedgerRowsByDays(rows, 15)
    expect(pages).toHaveLength(2)
    expect(pages[0].map((r) => r.id)).toEqual([1])
    expect(pages[1].map((r) => r.id)).toEqual([2])
  })

  it('keeps serial order across 15-day windows (latest created at the end)', () => {
    const rows = [
      row(1, '2026-07-05'),
      row(2, '2026-07-20'),
      row(3, '2026-08-01'),
      row(4, '2026-08-11'),
    ]
    const pages = chunkLedgerRowsByDays(rows, 15)
    expect(pages[0].map((r) => r.id)).toEqual([1])
    expect(pages[1].map((r) => r.id)).toEqual([2, 3])
    expect(pages[2].map((r) => r.id)).toEqual([4])
  })
})

describe('chunkLedgerRowsForExport', () => {
  it('splits by a custom row count in serial order', () => {
    const rows = [row(4, '2026-08-08'), row(3, '2026-08-09'), row(2, '2026-08-10'), row(1, '2026-08-11')]
    const split = { useRows: true, useDays: false, rowsPerPage: 2, daysPerPage: 15 }
    const pages = chunkLedgerRowsForExport(rows, split)
    expect(pages).toHaveLength(2)
    expect(pages[0].map((r) => r.id)).toEqual([1, 2])
    expect(pages[1].map((r) => r.id)).toEqual([3, 4])
    expect(ledgerSnapshotPageCount(rows, split)).toBe(2)
  })

  it('splits by a custom day window from each page start', () => {
    const rows = [row(1, '2026-08-05'), row(2, '2026-08-10'), row(3, '2026-08-11')]
    const pages = chunkLedgerRowsForExport(rows, {
      useRows: false,
      useDays: true,
      rowsPerPage: 40,
      daysPerPage: 2,
    })
    // Aug 5 is its own 2-day page; Aug 10–11 fit on the next page.
    expect(pages.map((part) => part.map((r) => r.id))).toEqual([[1], [2, 3]])
  })

  it('keeps 3 far-apart rows on 1 image when rows take priority over days', () => {
    const rows = [row(1, '2026-07-24'), row(2, '2026-08-08'), row(3, '2026-08-11')]
    const split = { useRows: true, useDays: true, rowsPerPage: 15, daysPerPage: 10 }
    expect(ledgerSnapshotPageCount(rows, split)).toBe(1)
    const explain = ledgerExportSplitExplain(rows, split)
    expect(explain).toContain('1 image')
    expect(explain).toContain('Rows (15) take priority over days (10)')
  })

  it('still splits by days when rows is off', () => {
    const rows = [
      row(1, '2026-08-01'),
      row(2, '2026-08-05'),
      row(3, '2026-08-12'),
      row(4, '2026-08-20'),
    ]
    const pages = chunkLedgerRowsForExport(rows, {
      useRows: false,
      useDays: true,
      rowsPerPage: 15,
      daysPerPage: 10,
    })
    expect(pages.map((part) => part.map((r) => r.id))).toEqual([[1, 2], [3, 4]])
  })

  it('still splits a busy 10-day window at 15 rows', () => {
    const rows = Array.from({ length: 20 }, (_, i) => row(i + 1, '2026-08-01'))
    const pages = chunkLedgerRowsForExport(rows, {
      useRows: true,
      useDays: true,
      rowsPerPage: 15,
      daysPerPage: 10,
    })
    expect(pages).toHaveLength(2)
    expect(pages[0]).toHaveLength(15)
    expect(pages[1]).toHaveLength(5)
  })

  it('makes 25 images when 25 rows are 1 per day', () => {
    const rows = Array.from({ length: 25 }, (_, i) => {
      const d = new Date(2026, 7, 11)
      d.setDate(d.getDate() - i)
      const iso = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
      return row(i + 1, iso)
    })
    const pages = chunkLedgerRowsForExport(rows, {
      useRows: true,
      useDays: true,
      rowsPerPage: 1,
      daysPerPage: 1,
    })
    expect(pages).toHaveLength(25)
    expect(pages.every((part) => part.length === 1)).toBe(true)
  })
})

describe('buildCreditLedgerSnapshotPageHtmlList', () => {
  it('prepends balance brought forward on continued pages', () => {
    const statement = {
      customer: { name: 'Test Customer' },
      opening_balance: '0',
      opening_side: 'Dr',
      closing_balance: '300',
      closing_side: 'Dr',
      total_debit: '500',
      total_credit: '200',
      rows: [
        {
          id: 1,
          created_at: '2026-08-01T10:00:00',
          particulars: 'Dr Sales',
          debit: '100',
          credit: '0',
          running_balance: '100',
          balance_side: 'Dr',
        },
        {
          id: 2,
          created_at: '2026-08-02T10:00:00',
          particulars: 'Dr Sales',
          debit: '200',
          credit: '0',
          running_balance: '300',
          balance_side: 'Dr',
        },
        {
          id: 3,
          created_at: '2026-08-03T10:00:00',
          particulars: 'Cr UPI',
          debit: '0',
          credit: '50',
          running_balance: '250',
          balance_side: 'Dr',
        },
      ],
    }
    const pages = buildCreditLedgerSnapshotPageHtmlList(statement, {
      useRows: true,
      useDays: false,
      rowsPerPage: 2,
      daysPerPage: 15,
    })
    expect(pages).toHaveLength(2)
    expect(pages[0]).toContain('Lines 1–2')
    expect(pages[0]).not.toContain('Balance Carried Forward')
    expect(pages[1]).toContain('Balance Carried Forward')
    expect(pages[1]).toContain('300.00 Dr')
    expect(pages[1]).toContain('Lines 3–3')
  })

  it('keeps a latest-created backdated entry on the last screenshot page', () => {
    const statement = {
      customer: { name: 'Test Customer' },
      opening_balance: '0',
      opening_side: 'Dr',
      closing_balance: '250',
      closing_side: 'Dr',
      total_debit: '300',
      total_credit: '50',
      rows: [
        {
          id: 1,
          created_at: '2026-08-10T10:00:00',
          particulars: 'Dr Sales',
          debit: '100',
          credit: '0',
          running_balance: '100',
          balance_side: 'Dr',
        },
        {
          id: 2,
          created_at: '2026-08-11T10:00:00',
          particulars: 'Dr Sales 2',
          debit: '200',
          credit: '0',
          running_balance: '300',
          balance_side: 'Dr',
        },
        {
          id: 3,
          created_at: '2026-08-05T10:00:00',
          particulars: 'Cr Backdated Payment',
          debit: '0',
          credit: '50',
          running_balance: '250',
          balance_side: 'Dr',
        },
      ],
    }
    const pages = buildCreditLedgerSnapshotPageHtmlList(statement, {
      useRows: true,
      useDays: false,
      rowsPerPage: 2,
      daysPerPage: 15,
    })
    expect(pages).toHaveLength(2)
    expect(pages[1]).toContain('Balance Carried Forward')
    expect(pages[1]).toContain('Cr Backdated Payment')
    expect(pages[0]).toContain('Lines 1–2')
    expect(pages[1]).toContain('Lines 3–3')
  })

  it('recomputes running balances in sorted display order even if input rows had mismatched balances', () => {
    const statement = {
      customer: { name: 'Manish Traders' },
      opening_balance: '242405',
      opening_side: 'Dr',
      closing_balance: '261464',
      closing_side: 'Dr',
      total_debit: '84163',
      total_credit: '65104',
      rows: [
        {
          id: 2,
          created_at: '2026-11-30T10:00:00',
          particulars: 'Dr Sales',
          debit: '4440',
          credit: '0',
          running_balance: '235753',
          balance_side: 'Dr',
        },
        {
          id: 1,
          created_at: '2026-12-02T10:00:00',
          particulars: 'Cr Return',
          debit: '0',
          credit: '11092',
          running_balance: '231313',
          balance_side: 'Dr',
        },
      ],
    }
    const pages = buildCreditLedgerSnapshotPageHtmlList(statement, {
      useRows: true,
      useDays: false,
      rowsPerPage: 20,
      daysPerPage: 15,
    })
    expect(pages).toHaveLength(1)
    // id 1 (Cr Return 11092): 242405 - 11092 = 231313.00 Dr
    expect(pages[0]).toContain('2,31,313.00 Dr')
    // id 2 (Dr Sales 4440): 231313 + 4440 = 235753.00 Dr
    expect(pages[0]).toContain('2,35,753.00 Dr')
  })

  it('includes all same-day entries on onlyLatestPage across a row-count page break', () => {
    const rows = [
      ...Array.from({ length: 12 }, (_, i) => ({
        id: i + 1,
        created_at: `2026-12-22T${String(9 + Math.floor(i / 2)).padStart(2, '0')}:${i % 2 === 0 ? '00' : '30'}:00Z`,
        event_at: `2026-12-22T${String(9 + Math.floor(i / 2)).padStart(2, '0')}:${i % 2 === 0 ? '00' : '30'}:00Z`,
        particulars: `Prev ${i + 1}`,
        debit: '100',
        credit: '0',
      })),
      {
        id: 13,
        created_at: '2026-12-25T08:31:00Z',
        event_at: '2026-12-25T08:31:00Z',
        particulars: 'Cr Return 5390',
        debit: '0',
        credit: '5390',
      },
      {
        id: 14,
        created_at: '2026-12-25T08:38:00Z',
        event_at: '2026-12-25T08:38:00Z',
        particulars: 'Cr Return 1660',
        debit: '0',
        credit: '1660',
      },
      {
        id: 15,
        created_at: '2026-12-25T10:20:00Z',
        event_at: '2026-12-25T10:20:00Z',
        particulars: 'Cr Void Sale (POS)',
        debit: '0',
        credit: '1560',
      },
      {
        id: 16,
        created_at: '2026-12-25T10:33:00Z',
        event_at: '2026-12-25T10:33:00Z',
        particulars: 'Dr Sales (POS)',
        debit: '24300',
        credit: '0',
      },
    ]

    const pages = buildCreditLedgerSnapshotPageHtmlList(
      { customer: { name: 'CHOTA SHUBHAM' }, opening_balance: '0', opening_side: 'Dr', rows },
      { useRows: true, useDays: false, rowsPerPage: 15, daysPerPage: 15 },
      { onlyLatestPage: true }
    )
    expect(pages).toHaveLength(1)
    expect(pages[0]).toContain('Lines 13–16')
    expect(pages[0]).toContain('Balance Carried Forward')
    expect(pages[0]).toContain('Cr Return 5390')
    expect(pages[0]).toContain('Cr Return 1660')
    expect(pages[0]).toContain('Cr Void Sale (POS)')
    expect(pages[0]).toContain('1,560.00')
    expect(pages[0]).toContain('Dr Sales (POS)')
    expect(pages[0]).toContain('24,300.00')
    expect(pages[0]).not.toContain('Prev 12')
  })
})
