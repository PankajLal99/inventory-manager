from django.urls import path
from .replacement_pos import (
    replacement_pos_cart_add_item,
    replacement_pos_cart_clear,
    replacement_pos_cart_detail,
    replacement_pos_cart_item_detail,
    replacement_pos_carts,
    replacement_pos_create,
    replacement_pos_finalize,
    replacement_pos_lookup,
)
from .views import (
    pos_session_list_create, pos_session_detail, pos_session_close,
    active_carts_overview,
    cart_list_create, cart_detail, cart_discard_otp, cart_resume_to_me, cart_items, cart_item_update, cart_item_remove_sku,
    cart_hold, cart_unhold, cart_checkout, bulk_barcodes_check_pos,
    invoice_list_create, invoice_detail, invoice_payments, invoice_void,
    invoice_checkout, invoice_edit, invoice_update, invoice_mark_credit, invoice_reopen_in_pos, invoice_return, invoice_exchange, invoice_items, invoice_item_detail, invoice_item_restore_barcode,
    return_list_create, return_detail, return_credit_note, return_refund,
    expense_list_create, expense_type_suggestions, expense_borrower_suggestions, expense_detail,
    invoice_tag_list_create, invoice_tag_detail,
    credit_note_list, credit_note_detail,
    replacement_check, replacement_create, replacement_update_tag,
    replacement_replace, replacement_return, replacement_defective, replacement_reserve_barcode,
    find_invoice_by_barcode, bulk_barcodes_check, process_replacement, search_invoices_by_number,
    replacement_credit_note,
    repair_invoices_list, repair_status_choices, repair_device_models, find_repair_invoice_by_barcode, update_repair_status, update_repair, generate_repair_label
)

urlpatterns = [
    # POSSession endpoints
    path('pos/sessions/', pos_session_list_create, name='pos-session-list-create'),
    path('pos/sessions/<int:pk>/', pos_session_detail, name='pos-session-detail'),
    path('pos/sessions/<int:pk>/close/', pos_session_close, name='pos-session-close'),
    
    # Cart endpoints
    path('pos/carts/', cart_list_create, name='cart-list-create'),
    path('pos/carts/overview/', active_carts_overview, name='active-carts-overview'),
    path('pos/carts/<int:pk>/resume-to-me/', cart_resume_to_me, name='cart-resume-to-me'),
    path('pos/carts/<int:pk>/', cart_detail, name='cart-detail'),
    path('pos/carts/<int:pk>/discard-otp/', cart_discard_otp, name='cart-discard-otp'),
    path('pos/carts/<int:pk>/items/', cart_items, name='cart-items'),
    path('pos/carts/<int:pk>/items/<int:item_id>/', cart_item_update, name='cart-item-update'),
    path('pos/carts/<int:pk>/items/<int:item_id>/remove-sku/', cart_item_remove_sku, name='cart-item-remove-sku'),
    path('pos/carts/<int:pk>/hold/', cart_hold, name='cart-hold'),
    path('pos/carts/<int:pk>/unhold/', cart_unhold, name='cart-unhold'),
    path('pos/carts/<int:pk>/checkout/', cart_checkout, name='cart-checkout'),
    path('pos/carts/bulk-barcodes-check/', bulk_barcodes_check_pos, name='cart-bulk-barcodes-check'),

    # Invoice endpoints
    path('pos/invoices/', invoice_list_create, name='invoice-list-create'),
    path('pos/invoices/<int:pk>/', invoice_detail, name='invoice-detail'),
    path('pos/invoices/<int:pk>/items/', invoice_items, name='invoice-items'),
    path('pos/invoices/<int:pk>/items/<int:item_id>/', invoice_item_detail, name='invoice-item-detail'),
    path('pos/invoices/<int:pk>/items/<int:item_id>/restore-barcode/', invoice_item_restore_barcode, name='invoice-item-restore-barcode'),
    path('pos/invoices/<int:pk>/payments/', invoice_payments, name='invoice-payments'),
    path('pos/invoices/<int:pk>/void/', invoice_void, name='invoice-void'),
    path('pos/invoices/<int:pk>/checkout/', invoice_checkout, name='invoice-checkout'),
    path('pos/invoices/<int:pk>/edit/', invoice_edit, name='invoice-edit'),
    path('pos/invoices/<int:pk>/update/', invoice_update, name='invoice-update'),
    path('pos/invoices/<int:pk>/mark-credit/', invoice_mark_credit, name='invoice-mark-credit'),
    path('pos/invoices/<int:pk>/reopen-in-pos/', invoice_reopen_in_pos, name='invoice-reopen-in-pos'),
    path('pos/invoices/<int:pk>/return/', invoice_return, name='invoice-return'),
    path('pos/invoices/<int:pk>/exchange/', invoice_exchange, name='invoice-exchange'),
    
    # Return endpoints
    path('returns/', return_list_create, name='return-list-create'),
    path('returns/<int:pk>/', return_detail, name='return-detail'),
    path('returns/<int:pk>/credit-note/', return_credit_note, name='return-credit-note'),
    path('returns/<int:pk>/refund/', return_refund, name='return-refund'),

    # Expense endpoints
    path('expenses/', expense_list_create, name='expense-list-create'),
    path('expenses/types/', expense_type_suggestions, name='expense-type-suggestions'),
    path('expenses/borrowers/', expense_borrower_suggestions, name='expense-borrower-suggestions'),
    path('expenses/<int:pk>/', expense_detail, name='expense-detail'),

    # Invoice tag endpoints
    path('invoice-tags/', invoice_tag_list_create, name='invoice-tag-list-create'),
    path('invoice-tags/<int:pk>/', invoice_tag_detail, name='invoice-tag-detail'),
    
    # Credit Note endpoints
    path('credit-notes/', credit_note_list, name='credit-note-list'),
    path('credit-notes/<int:pk>/', credit_note_detail, name='credit-note-detail'),
    
    # Replacement endpoints
    path('pos/replacement/check/', replacement_check, name='replacement-check'),
    path('pos/replacement/create/', replacement_create, name='replacement-create'),
    path('pos/replacement/reserve-barcode/', replacement_reserve_barcode, name='replacement-reserve-barcode'),
    path('pos/replacement/barcode/<int:barcode_id>/update-tag/', replacement_update_tag, name='replacement-update-tag'),
    path('pos/replacement/replace/', replacement_replace, name='replacement-replace'),
    path('pos/replacement/return/', replacement_return, name='replacement-return'),
    path('pos/replacement/defective/', replacement_defective, name='replacement-defective'),
    path('pos/replacement/find-invoice/', find_invoice_by_barcode, name='find-invoice-by-barcode'),
    path('pos/replacement/bulk-barcodes-check/', bulk_barcodes_check, name='bulk-barcodes-check'),
    path('pos/replacement/search-invoices/', search_invoices_by_number, name='search-invoices-by-number'),
    path('pos/replacement/<int:invoice_id>/process/', process_replacement, name='process-replacement'),
    path('pos/replacement/<int:invoice_id>/credit-note/', replacement_credit_note, name='replacement-credit-note'),

    path('pos/replacement-pos/lookup/', replacement_pos_lookup, name='replacement-pos-lookup'),
    path('pos/replacement-pos/create/', replacement_pos_create, name='replacement-pos-create'),
    path('pos/replacement-pos/<int:pk>/finalize/', replacement_pos_finalize, name='replacement-pos-finalize'),
    path('pos/replacement-pos/carts/', replacement_pos_carts, name='replacement-pos-carts'),
    path('pos/replacement-pos/carts/<int:cart_id>/', replacement_pos_cart_detail, name='replacement-pos-cart-detail'),
    path('pos/replacement-pos/carts/<int:cart_id>/add-item/', replacement_pos_cart_add_item, name='replacement-pos-cart-add-item'),
    path('pos/replacement-pos/carts/<int:cart_id>/items/<int:item_id>/', replacement_pos_cart_item_detail, name='replacement-pos-cart-item-detail'),
    path('pos/replacement-pos/carts/<int:cart_id>/clear/', replacement_pos_cart_clear, name='replacement-pos-cart-clear'),
    
    # Repair endpoints
    path('pos/repair/invoices/', repair_invoices_list, name='repair-invoices-list'),
    path('pos/repair/status-choices/', repair_status_choices, name='repair-status-choices'),
    path('pos/repair/device-models/', repair_device_models, name='repair-device-models'),
    path('pos/repair/invoices/find-by-barcode/', find_repair_invoice_by_barcode, name='find-repair-invoice-by-barcode'),
    path('pos/invoices/<int:pk>/update-repair-status/', update_repair_status, name='update-repair-status'),
    path('pos/invoices/<int:pk>/update-repair/', update_repair, name='update-repair'),
    path('pos/invoices/<int:pk>/generate-repair-label/', generate_repair_label, name='generate-repair-label'),
]
