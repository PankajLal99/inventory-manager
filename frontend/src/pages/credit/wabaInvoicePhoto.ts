import { wabaApi } from '../../lib/api';
import {
  buildCreditDocumentSnapshotBlobs,
  type CreditDocumentClipboardInput,
} from './creditDocumentClipboard';
import type { InvoiceExportSplit } from '../invoices/invoiceExportSettings';

export type SendInvoicePhotoResult = {
  ok: boolean;
  pages: number;
  dispatched: number;
};

/**
 * Render the SAME invoice "Photo" image(s) the Photo button produces (html2canvas, one PNG per
 * page) and upload them so IntraFlow posts them to the customer's linked WhatsApp group(s).
 * The server never re-renders the invoice, so what lands in WhatsApp is exactly what staff see.
 */
export async function sendInvoicePhotoToGroups(
  iframe: HTMLIFrameElement,
  invoiceId: number,
  input: CreditDocumentClipboardInput,
  opts: { split?: InvoiceExportSplit; force?: boolean } = {}
): Promise<SendInvoicePhotoResult> {
  const blobs = await buildCreditDocumentSnapshotBlobs(iframe, input, opts.split);
  if (!blobs.length) return { ok: false, pages: 0, dispatched: 0 };
  const res = await wabaApi.uploadInvoicePhoto(invoiceId, blobs, { force: opts.force });
  return {
    ok: true,
    pages: blobs.length,
    dispatched: Number(res.data?.dispatched_count || 0),
  };
}
