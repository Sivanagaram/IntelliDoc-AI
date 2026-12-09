"""Generate the shared sample documents in ml/samples/ (deterministic).

Run:  ml/.venv/Scripts/python ml/samples/generate_samples.py
"""
from __future__ import annotations

import io
from collections.abc import Sequence
from pathlib import Path

import numpy as np
from reportlab.lib.pagesizes import A4, LETTER
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas

OUT = Path(__file__).resolve().parent


class Doc:
    def __init__(self, path: Path | io.BytesIO, pagesize: tuple[float, float] = LETTER) -> None:
        self.c = Canvas(path if isinstance(path, io.BytesIO) else str(path), pagesize=pagesize)
        self.w, self.h = pagesize
        self.y = self.h - 60

    def text(self, x: float, y: float, s: str, size: int = 10, bold: bool = False) -> None:
        self.c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        self.c.drawString(x, y, s)

    def right(self, x: float, y: float, s: str, size: int = 10, bold: bool = False) -> None:
        self.c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        self.c.drawRightString(x, y, s)

    def para(self, s: str, x: float = 60, size: int = 10, width_chars: int = 95, gap: float = 14) -> None:
        import textwrap

        for line in textwrap.wrap(s, width_chars):
            if self.y < 70:
                self.newpage()
            self.text(x, self.y, line, size)
            self.y -= gap
        self.y -= 6

    def newpage(self) -> None:
        self.c.showPage()
        self.y = self.h - 60

    def table(self, x_cols: Sequence[float], header: Sequence[str], rows: Sequence[Sequence[str]],
              align_right_from: int = 1) -> None:
        for i, hd in enumerate(header):
            (self.right if i >= align_right_from else self.text)(x_cols[i], self.y, hd, 10, True)
        self.c.line(x_cols[0], self.y - 4, self.w - 60, self.y - 4)
        self.y -= 18
        for row in rows:
            for i, cell in enumerate(row):
                (self.right if i >= align_right_from else self.text)(x_cols[i], self.y, cell, 10)
            self.y -= 16
        self.c.line(x_cols[0], self.y + 8, self.w - 60, self.y + 8)
        self.y -= 8

    def save(self) -> None:
        self.c.save()


def money(v: float) -> str:
    return f"{v:,.2f}"


def invoice(path: Path | io.BytesIO, *, vendor: list[str], number: str, date: str, due: str, po: str,
            customer: list[str], items: list[tuple[str, int, float]], tax_rate: float,
            total_override: float | None, iban: str, swift: str, bank: str, currency: str = "USD") -> None:
    d = Doc(path)
    d.text(60, d.y, vendor[0], 16, True)
    for i, ln in enumerate(vendor[1:]):
        d.text(60, d.y - 18 - i * 13, ln, 9)
    d.right(d.w - 60, d.y, "INVOICE", 22, True)
    d.y -= 100
    d.text(340, d.y, "Invoice Number:", 10, True)
    d.text(450, d.y, number)
    d.text(340, d.y - 15, "Invoice Date:", 10, True)
    d.text(450, d.y - 15, date)
    d.text(340, d.y - 30, "Due Date:", 10, True)
    d.text(450, d.y - 30, due)
    d.text(340, d.y - 45, "PO Number:", 10, True)
    d.text(450, d.y - 45, po)
    d.text(60, d.y, "Bill To:", 10, True)
    for i, ln in enumerate(customer):
        d.text(60, d.y - 15 - i * 13, ln, 10)
    d.y -= 95
    rows = []
    subtotal = 0.0
    for desc, qty, unit in items:
        amt = qty * unit
        subtotal += amt
        rows.append([desc, str(qty), money(unit), money(amt)])
    d.table([60, 360, 460, d.w - 60], ["Description", "Qty", "Unit Price", "Amount"], rows)
    tax = round(subtotal * tax_rate, 2)
    total = total_override if total_override is not None else subtotal + tax
    d.y -= 10
    for label, val, bold in (("Subtotal:", subtotal, False), (f"Tax ({tax_rate * 100:.0f}%):", tax, False),
                             (f"Total Due ({currency}):", total, True)):
        d.right(450, d.y, label, 11 if bold else 10, bold)
        d.right(d.w - 60, d.y, money(val), 11 if bold else 10, bold)
        d.y -= 16
    d.y -= 30
    d.text(60, d.y, "Payment Details", 11, True)
    d.y -= 16
    for ln in (f"Bank: {bank}", f"IBAN: {iban}", f"SWIFT/BIC: {swift}",
               f"Please quote invoice number {number} with your payment. Payment terms: Net 30 days."):
        d.text(60, d.y, ln, 10)
        d.y -= 14
    d.save()


NORTHWIND = ["Northwind Supplies Ltd", "221 Harbour Road, Bristol BS1 4DJ, United Kingdom",
             "billing@northwind-supplies.co.uk  |  +44 117 496 0123", "VAT Reg No: GB123456789"]


def make_invoices() -> None:
    customer = ["Contoso Manufacturing Inc.", "1800 Industrial Parkway", "Columbus, OH 43215, USA"]
    invoice(OUT / "01_invoice_clean.pdf", vendor=NORTHWIND, number="INV-2026-0042", date="November 3, 2026",
            due="December 3, 2026", po="PO-77812", customer=customer,
            items=[("Industrial safety gloves (box of 100)", 12, 38.50), ("Hi-vis vests, size L", 40, 9.75),
                   ("Steel-toe boots, assorted sizes", 15, 64.20), ("First aid refill kit", 6, 27.90)],
            tax_rate=0.10, total_override=None, iban="GB82 WEST 1234 5698 7654 32", swift="WESTGB2L",
            bank="Westminster Commercial Bank")
    invoice(OUT / "02_invoice_total_mismatch.pdf",
            vendor=["Acme Consulting Group LLC", "455 Market Street, Suite 900, San Francisco, CA 94105",
                    "accounts@acmeconsulting.example  |  (415) 555-0142", "EIN: 94-3216548"],
            number="AC-1093", date="October 20, 2026", due="November 19, 2026", po="PO-77650",
            customer=customer,
            items=[("Process improvement workshop (2 days)", 1, 2400.00), ("Strategy advisory hours", 12, 150.00)],
            tax_rate=0.10, total_override=5000.00, iban="DE89 3704 0044 0532 0130 00", swift="COBADEFFXXX",
            bank="Commerzbank AG")
    invoice(OUT / "03_invoice_duplicate_number.pdf", vendor=NORTHWIND, number="INV-2026-0042",
            date="November 18, 2026", due="December 18, 2026", po="PO-77812", customer=customer,
            items=[("Industrial safety gloves (box of 100)", 12, 38.50), ("Hi-vis vests, size L", 40, 9.75),
                   ("Ear defenders, SNR 30", 25, 18.40)],
            tax_rate=0.10, total_override=None, iban="GB33 BUKB 2020 1555 5555 55", swift="BUKBGB22",
            bank="Barclays Bank UK")


def make_contract() -> None:
    d = Doc(OUT / "04_contract_auto_renewal.pdf")
    d.text(60, d.y, "MASTER SERVICES AGREEMENT", 16, True)
    d.y -= 30
    d.para("This Master Services Agreement (the \"Agreement\") is entered into as of January 15, 2026 "
           "(the \"Effective Date\") by and between Contoso Manufacturing Inc., a Delaware corporation "
           "(\"Customer\"), and Brightline Data Services LLC, a New York limited liability company (\"Supplier\").")
    sections = [
        ("1. Services", "Supplier shall provide the data processing, hosting and support services described in "
         "each Statement of Work executed by the parties. Supplier shall perform the services in a professional "
         "manner consistent with industry standards."),
        ("2. Term and Renewal", "This Agreement shall commence on the Effective Date and continue for an initial "
         "term of twelve (12) months. Thereafter this Agreement shall automatically renew for successive one (1) "
         "year terms."),
        ("3. Fees and Payment", "Customer shall pay the fees set out in each Statement of Work. Invoices are payable "
         "within thirty (30) days of receipt. The annual fee for the initial term is USD 84,000.00."),
        ("4. Limitation of Liability", "Customer's liability under this Agreement shall be unlimited, and Customer "
         "shall indemnify Supplier without limitation against any and all claims, losses and damages arising "
         "from the use of the services."),
        ("5. Exclusivity", "During the term Customer shall procure data processing services exclusively from "
         "Supplier and shall not engage any other provider for similar services."),
        ("6. Confidentiality", "Each party shall keep confidential all non-public information received from the "
         "other party and use it only for the purposes of this Agreement."),
        ("7. Data Protection", "Supplier may transfer Customer personal data to its affiliates and subcontractors "
         "located outside the European Economic Area without prior notice to Customer."),
        ("8. Termination", "Either party may terminate this Agreement for material breach if the breach is not "
         "cured within thirty (30) days after written notice."),
        ("9. Governing Law", "This Agreement shall be governed by the laws of the State of New York."),
    ]
    for head, body in sections:
        if d.y < 140:
            d.newpage()
        d.text(60, d.y, head, 11, True)
        d.y -= 16
        d.para(body)
    if d.y < 160:
        d.newpage()
    d.y -= 20
    d.text(60, d.y, "Contoso Manufacturing Inc.", 10, True)
    d.text(330, d.y, "Brightline Data Services LLC", 10, True)
    d.text(60, d.y - 30, "By: Margaret Chen, Chief Financial Officer", 10)
    d.text(330, d.y - 30, "By: Daniel Okafor, Managing Director", 10)
    d.text(60, d.y - 45, "Date: January 15, 2026", 10)
    d.text(330, d.y - 45, "Date: January 15, 2026", 10)
    d.save()


def make_bank_statement() -> None:
    d = Doc(OUT / "05_bank_statement.pdf")
    d.text(60, d.y, "First Harbor Bank", 16, True)
    d.right(d.w - 60, d.y, "ACCOUNT STATEMENT", 14, True)
    d.y -= 20
    d.text(60, d.y, "48 Pier Avenue, Boston, MA 02110  |  www.firstharbor.example", 9)
    d.y -= 40
    info = [("Account Holder:", "Jordan A. Ramirez"), ("Account Number:", "004417829931"),
            ("IBAN:", "GB29 NWBK 6016 1331 9268 19"), ("Statement Period:", "October 1, 2026 to October 31, 2026")]
    for k, v in info:
        d.text(60, d.y, k, 10, True)
        d.text(180, d.y, v)
        d.y -= 15
    d.y -= 15
    opening = 12450.00
    txs = [("2026-10-02", "Salary - Contoso Manufacturing", 0.0, 6200.00),
           ("2026-10-04", "Rent payment - Harbor Lofts", 2350.00, 0.0),
           ("2026-10-09", "Grocery - Fresh Market", 186.42, 0.0),
           ("2026-10-12", "Utility - Eversource Electric", 128.77, 0.0),
           ("2026-10-15", "Transfer from savings", 0.0, 500.00),
           ("2026-10-21", "Card payment - Delta Air Lines", 642.30, 0.0),
           ("2026-10-27", "Insurance premium - Liberty Mutual", 219.00, 0.0),
           ("2026-10-30", "ATM withdrawal", 300.00, 0.0)]
    bal = opening
    rows = [["2026-10-01", "Opening balance", "", "", money(opening)]]
    for dt, desc, deb, cred in txs:
        bal += cred - deb
        rows.append([dt, desc, money(deb) if deb else "", money(cred) if cred else "", money(bal)])
    d.table([60, 140, 400, 470, d.w - 60], ["Date", "Description", "Debit", "Credit", "Balance"], rows,
            align_right_from=2)
    debits = sum(t[2] for t in txs)
    credits = sum(t[3] for t in txs)
    d.y -= 10
    for k, v in (("Opening Balance:", opening), ("Total Credits:", credits), ("Total Debits:", debits),
                 ("Closing Balance:", bal)):
        d.right(450, d.y, k, 10, True)
        d.right(d.w - 60, d.y, money(v), 10)
        d.y -= 15
    d.y -= 20
    d.para("For questions about this statement call 1-800-555-0199 or email support@firstharbor.example.", size=9)
    d.save()


def make_receipt() -> None:
    d = Doc(OUT / "06_receipt.pdf", pagesize=(80 * mm, 160 * mm))
    x, r = 12, 80 * mm - 12
    y = d.h - 30
    d.c.setFont("Helvetica-Bold", 11)
    d.c.drawCentredString(d.w / 2, y, "CORNER CAFE & BAKERY")
    d.c.setFont("Helvetica", 7)
    d.c.drawCentredString(d.w / 2, y - 11, "17 Elm Street, Portland, OR 97204")
    d.c.drawCentredString(d.w / 2, y - 20, "Tel (503) 555-0187")
    y -= 40
    d.text(x, y, "Receipt #: R-558213", 7)
    d.text(x, y - 10, "Date: 11/28/2026  08:42 AM", 7)
    y -= 26
    items = [("Cappuccino (L)", 2, 4.75), ("Almond croissant", 2, 3.90), ("Blueberry muffin", 1, 3.25),
             ("Orange juice", 1, 4.10)]
    sub = 0.0
    for desc, q, u in items:
        d.text(x, y, f"{q} x {desc}", 7)
        d.right(r, y, money(q * u), 7)
        sub += q * u
        y -= 10
    tax = round(sub * 0.0, 2)
    y -= 6
    for k, v in (("Subtotal", sub), ("Sales Tax", tax), ("TOTAL", sub + tax)):
        d.text(x, y, k, 8 if k == "TOTAL" else 7, k == "TOTAL")
        d.right(r, y, money(v), 8 if k == "TOTAL" else 7, k == "TOTAL")
        y -= 11
    y -= 6
    d.text(x, y, "Paid by VISA **** **** **** 4821", 7)
    d.text(x, y - 10, "Auth code: 083421", 7)
    d.c.setFont("Helvetica", 7)
    d.c.drawCentredString(d.w / 2, y - 30, "Thank you for visiting!")
    d.save()


def make_scanned_invoice() -> None:
    import pypdfium2 as pdfium
    from PIL import Image, ImageFilter

    buf = io.BytesIO()
    invoice(buf, vendor=["Bluebird Office Products Inc.", "9 Commerce Drive, Newark, NJ 07102",
                         "orders@bluebird-office.example  |  (973) 555-0164"],
            number="BB-55107", date="November 21, 2026", due="December 21, 2026", po="PO-78004",
            customer=["Contoso Manufacturing Inc.", "1800 Industrial Parkway", "Columbus, OH 43215, USA"],
            items=[("Copy paper A4, 80gsm (case)", 10, 42.00), ("Toner cartridge HP 26A", 4, 89.50),
                   ("Ergonomic office chair", 2, 249.00)],
            tax_rate=0.07, total_override=None, iban="NL91 ABNA 0417 1643 00", swift="ABNANL2A",
            bank="ABN AMRO Bank")
    pdf = pdfium.PdfDocument(buf.getvalue())
    img = pdf[0].render(scale=200 / 72).to_pil().convert("L")
    pdf.close()
    img = img.rotate(1.3, resample=Image.BICUBIC, expand=False, fillcolor=255)
    img = img.filter(ImageFilter.GaussianBlur(0.7))
    arr = np.asarray(img).astype(np.float32)
    rng = np.random.default_rng(7)
    arr = arr * 0.92 + 12 + rng.normal(0, 14, arr.shape)
    arr = np.clip(arr, 0, 255).astype(np.uint8)
    Image.fromarray(arr).convert("RGB").save(OUT / "07_invoice_scanned.jpg", quality=72)


def make_letter() -> None:
    import docx

    doc = docx.Document()
    for ln in ("Harborview Property Management", "300 Bay Street, Suite 12, Seattle, WA 98101",
               "Phone: (206) 555-0110  |  info@harborview.example", "", "December 1, 2026", "",
               "Ms. Priya Natarajan", "742 Evergreen Terrace, Apt 5B", "Seattle, WA 98109", ""):
        doc.add_paragraph(ln)
    doc.add_paragraph("Subject: Annual lease renewal and building maintenance schedule")
    doc.add_paragraph("Dear Ms. Natarajan,")
    doc.add_paragraph(
        "We are writing to inform you that your lease for Apartment 5B is due for renewal on February 1, 2027. "
        "We value you as a resident and would be pleased to offer a renewal for a further twelve months at the "
        "current monthly rent of $2,150.00.")
    doc.add_paragraph(
        "In addition, please note that the building elevators will undergo scheduled maintenance between "
        "January 12 and January 16, 2027. During this period one elevator will remain in service at all times.")
    doc.add_paragraph(
        "Kindly confirm whether you wish to renew your lease by replying to this letter or contacting our office "
        "before January 10, 2027. If you have any questions, do not hesitate to reach out.")
    doc.add_paragraph("Sincerely,")
    doc.add_paragraph("Thomas Whitaker")
    doc.add_paragraph("Resident Services Manager, Harborview Property Management")
    doc.save(str(OUT / "08_letter.docx"))


def make_purchase_order() -> None:
    d = Doc(OUT / "09_purchase_order.pdf")
    d.text(60, d.y, "Contoso Manufacturing Inc.", 16, True)
    d.right(d.w - 60, d.y, "PURCHASE ORDER", 18, True)
    d.y -= 18
    d.text(60, d.y, "1800 Industrial Parkway, Columbus, OH 43215  |  procurement@contoso.example", 9)
    d.y -= 40
    for k, v in (("PO Number:", "PO-78110"), ("Order Date:", "November 25, 2026"),
                 ("Delivery Date:", "December 15, 2026"), ("Vendor:", "Northwind Supplies Ltd"),
                 ("Ship To:", "Contoso Plant 2, 55 Foundry Road, Dayton, OH 45402")):
        d.text(60, d.y, k, 10, True)
        d.text(160, d.y, v)
        d.y -= 15
    d.y -= 15
    items = [("Industrial safety gloves (box of 100)", 20, 38.50), ("Safety goggles, anti-fog", 50, 7.80),
             ("Hard hat, Type II", 30, 24.60)]
    rows, sub = [], 0.0
    for desc, q, u in items:
        rows.append([desc, str(q), money(u), money(q * u)])
        sub += q * u
    d.table([60, 360, 460, d.w - 60], ["Description", "Qty", "Unit Price", "Amount"], rows)
    tax = round(sub * 0.0575, 2)
    for k, v in (("Subtotal:", sub), ("Tax (5.75%):", tax), ("Total:", sub + tax)):
        d.right(450, d.y, k, 10, True)
        d.right(d.w - 60, d.y, money(v), 10)
        d.y -= 15
    d.y -= 20
    d.para("Authorized by: Margaret Chen, Chief Financial Officer. Payment terms: Net 45. Please reference the "
           "PO number on all invoices and delivery notes.")
    d.save()


def make_insurance_claim() -> None:
    d = Doc(OUT / "10_insurance_claim.pdf", pagesize=A4)
    d.text(60, d.y, "Liberty Shield Insurance Company", 15, True)
    d.y -= 18
    d.text(60, d.y, "PROPERTY & CASUALTY CLAIM FORM", 12, True)
    d.y -= 35
    for k, v in (("Claim Number:", "CLM-2026-118734"), ("Policy Number:", "POL-HO-4471920"),
                 ("Claimant Name:", "Jordan A. Ramirez"), ("Date of Incident:", "November 9, 2026"),
                 ("Date of Claim:", "November 12, 2026"), ("Claimant Phone:", "(617) 555-0133"),
                 ("Claimant Email:", "jordan.ramirez@mailbox.example"), ("Claim Amount:", "USD 7,850.00")):
        d.text(60, d.y, k, 10, True)
        d.text(190, d.y, v)
        d.y -= 15
    d.y -= 15
    d.text(60, d.y, "Description of Loss", 11, True)
    d.y -= 16
    d.para("A burst water pipe in the upstairs bathroom caused water damage to the kitchen ceiling, cabinets and "
           "hardwood flooring. A licensed plumber repaired the pipe on November 10, 2026. Repair estimates from "
           "two contractors are attached.")
    d.para("I certify that the information provided in this claim is true and complete to the best of my knowledge.")
    d.text(60, d.y - 10, "Signature: Jordan A. Ramirez        Date: November 12, 2026", 10)
    d.save()


def make_id_document() -> None:
    d = Doc(OUT / "11_id_card_expired.pdf", pagesize=(86 * mm * 2, 54 * mm * 2))
    d.text(20, d.h - 30, "STATE OF OREGON", 12, True)
    d.text(20, d.h - 46, "DRIVER LICENSE", 10, True)
    y = d.h - 75
    for k, v in (("License No:", "D4417290"), ("Name:", "ALEXANDER J. MORGAN"),
                 ("Date of Birth:", "03/14/1985"), ("Issue Date:", "06/02/2018"), ("Expiry Date:", "06/02/2025"),
                 ("Address:", "1520 SW Park Ave, Portland, OR 97201"), ("Sex: M   Height: 5-11   Eyes: BRN", "")):
        d.text(20, y, k, 8, True)
        if v:
            d.text(100, y, v, 8)
        y -= 13
    d.save()


def main() -> None:
    make_invoices()
    make_contract()
    make_bank_statement()
    make_receipt()
    make_scanned_invoice()
    make_letter()
    make_purchase_order()
    make_insurance_claim()
    make_id_document()
    for p in sorted(OUT.iterdir()):
        if p.suffix in {".pdf", ".jpg", ".png", ".docx"}:
            print(f"{p.name:40s} {p.stat().st_size:>8d} bytes")


if __name__ == "__main__":
    main()
