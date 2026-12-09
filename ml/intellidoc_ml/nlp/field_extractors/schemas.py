"""Field schemas per doc type, with label synonyms used by the anchor-based extractor."""

from __future__ import annotations

from dataclasses import dataclass, field

from intellidoc_ml.contracts import DOC_TYPES, FieldSchema


@dataclass(frozen=True)
class FieldSpec:
    key: str
    label: str
    type: str  # string | number | date | money | line_items
    required: bool = False
    anchors: tuple[str, ...] = ()  # regex label synonyms, most specific first
    entity: str | None = None  # entity label expected in the value
    extra: dict[str, str] = field(default_factory=dict)

    def schema(self) -> FieldSchema:
        return FieldSchema(key=self.key, label=self.label, type=self.type, required=self.required)


S, N, D, M, L = "string", "number", "date", "money", "line_items"
F = FieldSpec

_INVOICE = [
    F(
        "invoice_number",
        "Invoice number",
        S,
        True,
        (r"invoice\s*(?:number|no\.?|num\.?|#)", r"inv\.?\s*(?:no\.?|#)", r"bill\s*(?:no\.?|number|#)"),
        "INVOICE_NO",
    ),
    F(
        "invoice_date",
        "Invoice date",
        D,
        True,
        (r"invoice\s*date", r"date\s*of\s*issue", r"billing\s*date", r"issue\s*date", r"date"),
        "DATE",
    ),
    F("due_date", "Due date", D, False, (r"due\s*date", r"payment\s*due", r"due\s*by", r"due"), "DATE"),
    F("vendor_name", "Vendor", S, True, (r"vendor", r"supplier", r"bill\s*from", r"from"), "ORG"),
    F("customer_name", "Customer", S, False, (r"bill(?:ed)?\s*to", r"sold\s*to", r"customer"), "ORG"),
    F(
        "po_number",
        "PO number",
        S,
        False,
        (r"p\.?\s?o\.?\s*(?:number|no\.?|#)", r"purchase\s*order", r"order\s*ref"),
        "PO_NO",
    ),
    F(
        "subtotal",
        "Subtotal",
        M,
        False,
        (r"sub[\s-]?total", r"net\s*amount", r"total\s*excl\.?\s*tax", r"total\s*before\s*tax"),
        "MONEY",
    ),
    F("tax_amount", "Tax", M, False, (r"vat\b[^:]*", r"tax\b[^:]*", r"gst\b[^:]*", r"sales\s*tax"), "MONEY"),
    F(
        "invoice_total",
        "Total",
        M,
        True,
        (
            r"total\s*due",
            r"amount\s*due",
            r"balance\s*due",
            r"grand\s*total",
            r"invoice\s*total",
            r"total\s*amount",
            r"total",
        ),
        "MONEY",
    ),
    F("currency", "Currency", S, False),
    F("iban", "IBAN", S, False, (r"iban",), "IBAN"),
    F("swift", "SWIFT/BIC", S, False, (r"swift(?:/bic)?", r"bic"), "SWIFT"),
    F(
        "vendor_tax_id",
        "Vendor tax ID",
        S,
        False,
        (r"vat\s*(?:reg\.?\s*)?(?:no\.?|number|id)", r"gstin", r"tax\s*id", r"ein"),
        "VAT",
    ),
    F("line_items", "Line items", L),
]
_RECEIPT = [
    F("merchant_name", "Merchant", S, True, (), "ORG"),
    F(
        "receipt_number",
        "Receipt number",
        S,
        False,
        (r"receipt\s*(?:#|no\.?|number)", r"trans(?:action)?\s*(?:#|no\.?)?", r"ticket", r"order\s*#", r"txn"),
    ),
    F("transaction_date", "Date", D, True, (r"date",), "DATE"),
    F("subtotal", "Subtotal", M, False, (r"sub[\s-]?total",), "MONEY"),
    F("tax_amount", "Tax", M, False, (r"sales\s*tax", r"tax", r"vat"), "MONEY"),
    F("total", "Total", M, True, (r"total", r"amount\s*paid", r"balance"), "MONEY"),
    F("currency", "Currency", S, False),
    F("payment_method", "Payment method", S, False),
    F("card_last4", "Card last 4", S, False),
    F("line_items", "Items", L),
]
_PO = [
    F(
        "po_number",
        "PO number",
        S,
        True,
        (r"p\.?\s?o\.?\s*(?:number|no\.?|#)", r"purchase\s*order\s*(?:number|no\.?|#)", r"order\s*(?:number|no\.?)"),
        "PO_NO",
    ),
    F("order_date", "Order date", D, True, (r"order\s*date", r"po\s*date", r"date"), "DATE"),
    F(
        "delivery_date",
        "Delivery date",
        D,
        False,
        (r"delivery\s*date", r"ship\s*by", r"required\s*by", r"expected\s*delivery"),
        "DATE",
    ),
    F("buyer_name", "Buyer", S, True, (r"buyer", r"bill\s*to"), "ORG"),
    F("vendor_name", "Vendor", S, True, (r"vendor", r"supplier"), "ORG"),
    F("ship_to", "Ship to", S, False, (r"ship\s*to", r"deliver\s*to", r"delivery\s*address")),
    F("subtotal", "Subtotal", M, False, (r"sub[\s-]?total",), "MONEY"),
    F("tax_amount", "Tax", M, False, (r"tax\b[^:]*", r"vat\b[^:]*"), "MONEY"),
    F("total", "Total", M, True, (r"order\s*total", r"po\s*total", r"grand\s*total", r"total"), "MONEY"),
    F("currency", "Currency", S, False),
    F("line_items", "Line items", L),
]
_BANK = [
    F("bank_name", "Bank", S, True, (), "ORG"),
    F(
        "account_holder",
        "Account holder",
        S,
        True,
        (r"account\s*holder", r"account\s*name", r"customer\s*name"),
        "PERSON",
    ),
    F("account_number", "Account number", S, True, (r"account\s*(?:number|no\.?)", r"a/c\s*no\.?"), "ACCOUNT_NO"),
    F("iban", "IBAN", S, False, (r"iban",), "IBAN"),
    F("statement_period_start", "Period start", D, False, (r"statement\s*period", r"period"), "DATE"),
    F("statement_period_end", "Period end", D, False, (r"statement\s*period", r"period"), "DATE"),
    F(
        "opening_balance",
        "Opening balance",
        M,
        True,
        (r"opening\s*balance", r"balance\s*brought\s*forward", r"previous\s*balance", r"beginning\s*balance"),
        "MONEY",
    ),
    F("total_credits", "Total credits", M, False, (r"total\s*credits", r"total\s*deposits", r"credits"), "MONEY"),
    F("total_debits", "Total debits", M, False, (r"total\s*debits", r"total\s*withdrawals", r"debits"), "MONEY"),
    F(
        "closing_balance",
        "Closing balance",
        M,
        True,
        (r"closing\s*balance", r"balance\s*carried\s*forward", r"ending\s*balance", r"available\s*balance"),
        "MONEY",
    ),
    F("currency", "Currency", S, False),
    F("transactions", "Transactions", L),
]
_CONTRACT = [
    F("title", "Title", S, True),
    F("party_a", "Party A", S, True, (), "ORG"),
    F("party_b", "Party B", S, True, (), "ORG"),
    F("effective_date", "Effective date", D, True, (r"effective\s*date",), "DATE"),
    F("term", "Term", S, False),
    F("auto_renewal", "Auto-renewal", S, False),
    F("renewal_notice_period", "Renewal notice period", S, False),
    F("termination_notice", "Termination clause", S, False),
    F("liability_cap", "Liability", S, False),
    F("governing_law", "Governing law", S, False),
    F("contract_value", "Contract value", M, False, (), "MONEY"),
]
_ID = [
    F("full_name", "Full name", S, True, (r"full\s*name", r"name", r"surname", r"holder"), "PERSON"),
    F(
        "document_number",
        "Document number",
        S,
        True,
        (r"(?:license|licence|passport|document|id|card)\s*(?:no\.?|number|#)",),
        "ID_NO",
    ),
    F("document_type", "Document type", S, False),
    F("date_of_birth", "Date of birth", D, False, (r"date\s*of\s*birth", r"dob", r"birth\s*date"), "DATE"),
    F("issue_date", "Issue date", D, False, (r"issue\s*date", r"date\s*of\s*issue", r"iss"), "DATE"),
    F(
        "expiry_date",
        "Expiry date",
        D,
        True,
        (r"expiry\s*date", r"date\s*of\s*expiry", r"expiration\s*date", r"expires", r"exp"),
        "DATE",
    ),
    F("nationality", "Nationality", S, False, (r"nationality", r"country")),
    F("address", "Address", S, False, (r"address",)),
]
_CLAIM = [
    F("claim_number", "Claim number", S, True, (r"claim\s*(?:number|no\.?|#)", r"reference"), "CLAIM_NO"),
    F("policy_number", "Policy number", S, True, (r"policy\s*(?:number|no\.?|#)",), "POLICY_NO"),
    F(
        "claimant_name",
        "Claimant",
        S,
        True,
        (r"claimant\s*name", r"claimant", r"policyholder", r"insured\s*name"),
        "PERSON",
    ),
    F(
        "incident_date",
        "Incident date",
        D,
        True,
        (r"date\s*of\s*(?:incident|loss|accident)", r"incident\s*date", r"accident\s*date"),
        "DATE",
    ),
    F("claim_date", "Claim date", D, False, (r"date\s*of\s*claim", r"claim\s*date"), "DATE"),
    F("claim_amount", "Claim amount", M, True, (r"claim\s*amount", r"amount\s*claimed", r"estimated\s*loss"), "MONEY"),
    F("currency", "Currency", S, False),
    F(
        "description",
        "Description",
        S,
        False,
        (r"description\s*of\s*(?:loss|incident)", r"details\s*of\s*claim", r"what\s*happened"),
    ),
]
_LETTER = [
    F("letter_date", "Date", D, False, (), "DATE"),
    F("sender", "Sender", S, False, (), "ORG"),
    F("recipient", "Recipient", S, False, (), "PERSON"),
    F("subject", "Subject", S, False, (r"subject", r"re")),
    F("signatory", "Signed by", S, False, (), "PERSON"),
]
_GENERIC = [
    F("title", "Title", S, False),
    F("document_date", "Date", D, False, (), "DATE"),
    F("organization", "Organization", S, False, (), "ORG"),
    F("total_amount", "Amount", M, False, (r"total", r"amount"), "MONEY"),
]

SPECS: dict[str, list[FieldSpec]] = {
    "invoice": _INVOICE,
    "receipt": _RECEIPT,
    "purchase_order": _PO,
    "bank_statement": _BANK,
    "contract": _CONTRACT,
    "id_document": _ID,
    "insurance_claim": _CLAIM,
    "letter": _LETTER,
    "other": _GENERIC,
}
assert set(SPECS) == set(DOC_TYPES)


def field_schemas() -> dict[str, list[FieldSchema]]:
    return {dt: [s.schema() for s in specs] for dt, specs in SPECS.items()}
