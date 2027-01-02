import { describe, expect, it } from 'vitest';
import {
  isTradeInModalComplete,
  posTradeInCreditOverage,
  posTradeInCreditTotal,
  type PosTradeInLine,
} from '../src/pages/pos/PosTradeInCartModal';

function line(id: string, acceptedCredit: number): PosTradeInLine {
  return {
    id,
    invoice_item_id: Number(id),
    source_invoice_id: 1,
    source_invoice_number: 'INV-1',
    product_name: 'Item',
    barcode: null,
    original_line_credit: 1000,
    accepted_credit: acceptedCredit,
    return_tag: 'returned',
  };
}

describe('POS trade-in credit limits', () => {
  it('sums all tagged trade-in credits', () => {
    expect(posTradeInCreditTotal([line('1', 350), line('2', 230)])).toBe(580);
  });

  it('reports credit above the current cart subtotal', () => {
    expect(posTradeInCreditOverage([line('1', 650)], 580)).toBe(70);
    expect(posTradeInCreditOverage([line('1', 580)], 580)).toBe(0);
  });

  it('reports combined overage without applying an aggregate cap while MT-16 is blocked', () => {
    expect(posTradeInCreditOverage([line('1', 350), line('2', 300)], 580)).toBe(70);
    expect(isTradeInModalComplete([line('1', 350), line('2', 300)], 580)).toBe(true);
  });

  it('limits each line to its original credit without resolving the aggregate policy', () => {
    expect(isTradeInModalComplete([line('1', 580)], 580)).toBe(true);
    expect(isTradeInModalComplete([line('1', 650)], 580)).toBe(true);
    expect(isTradeInModalComplete([line('1', 1001)], 580)).toBe(false);
  });
});
