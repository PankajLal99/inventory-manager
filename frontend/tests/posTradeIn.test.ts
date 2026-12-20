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

  it('checks the combined credit from multiple lines', () => {
    expect(posTradeInCreditOverage([line('1', 350), line('2', 300)], 580)).toBe(70);
    expect(isTradeInModalComplete([line('1', 350), line('2', 300)], 580)).toBe(false);
  });

  it('does not allow the trade-in modal to close with over-credit lines', () => {
    expect(isTradeInModalComplete([line('1', 580)], 580)).toBe(true);
    expect(isTradeInModalComplete([line('1', 650)], 580)).toBe(false);
  });
});
