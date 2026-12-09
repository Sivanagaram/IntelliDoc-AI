"""Synthetic document-text generator covering all DOC_TYPES (Faker + varied templates + OCR noise).

Each generator produces a plausible page text of a document type with randomised layout, field order,
label synonyms, optional sections and distractor content. ``ocr_noise`` then injects character-level
OCR confusions, dropped/merged tokens and line shuffles so the classifier does not overfit clean text.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from typing import Any

from intellidoc_ml.contracts import DOC_TYPES

CURRENCIES = [("USD", "$"), ("EUR", "€"), ("GBP", "£"), ("INR", "Rs."), ("CAD", "C$"), ("AUD", "A$")]
OCR_CONFUSIONS = {
    "o": ["0"],
    "O": ["0", "Q"],
    "l": ["1", "I"],
    "I": ["1", "l"],
    "i": ["1", "l"],
    "e": ["c"],
    "a": ["o"],
    "S": ["5"],
    "s": ["5"],
    "B": ["8"],
    "g": ["9"],
    "Z": ["2"],
    "rn": ["m"],
    "m": ["rn"],
    "0": ["O"],
    "1": ["l", "I"],
    "5": ["S"],
    "8": ["B"],
    ",": ["."],
    ".": [","],
}


LETTER_BODIES: dict[str, list[str]] = {
    "lease": [
        "We are writing to inform you that your lease is due for renewal on {date}.",
        "We would be pleased to offer you a renewal at the current monthly rent of {amount}.",
        "Please confirm whether you wish to renew by contacting our office.",
        "Scheduled maintenance of the building will take place in the coming weeks.",
    ],
    "complaint": [
        "I am writing to express my dissatisfaction with the service I received on {date}.",
        "Despite several calls, the issue has not been resolved.",
        "I would appreciate a prompt response and a full explanation.",
        "I trust that you will look into this matter urgently.",
    ],
    "offer": [
        "We are delighted to offer you the position of {name}'s assistant at {company}.",
        "Your starting date will be {date} and your annual salary will be {amount}.",
        "Please sign and return a copy of this letter to confirm your acceptance.",
        "We look forward to welcoming you to the team.",
    ],
    "reference": [
        "It is my pleasure to recommend {name}, who worked with us at {company}.",
        "During this time they consistently showed initiative, reliability and good judgment.",
        "I have no hesitation in recommending them for any role they apply for.",
        "Please feel free to contact me should you require further information.",
    ],
    "reminder": [
        "Our records show that the payment of {amount} due on {date} has not yet been received.",
        "If you have already made this payment, please disregard this letter.",
        "Otherwise, we kindly ask you to settle the outstanding balance within fourteen days.",
        "Please contact our accounts team if you have any questions.",
    ],
    "notice": [
        "Please be advised that our office in {city} will relocate on {date}.",
        "All correspondence should be sent to the new address from that date.",
        "There will be no interruption to the services we provide.",
        "Thank you for your continued support and understanding.",
    ],
    "thanks": [
        "Thank you very much for your kind hospitality during our visit to {city}.",
        "The meeting with your team on {date} was productive and informative.",
        "We look forward to continuing our cooperation with {company}.",
        "Please pass on our thanks to everyone involved.",
    ],
    "resignation": [
        "Please accept this letter as formal notice of my resignation from {company}.",
        "My last working day will be {date}.",
        "I am grateful for the opportunities I have had during my time here.",
        "I will do everything I can to ensure a smooth handover.",
    ],
}


class _Gen:
    def __init__(self, rng: random.Random, faker: Any) -> None:
        self.r = rng
        self.f = faker

    # ------------------------------------------------------------------ helpers
    def pick(self, xs: list[Any]) -> Any:
        return self.r.choice(xs)

    def chance(self, p: float) -> bool:
        return self.r.random() < p

    def date(self) -> str:
        d = self.f.date_between(start_date="-4y", end_date="+1y")
        fmt = self.pick(["%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%B %d, %Y", "%d %b %Y", "%d.%m.%Y", "%b %d, %Y"])
        return str(d.strftime(fmt))

    def money(self, lo: float = 5, hi: float = 20000, sym: str | None = None) -> str:
        v = round(self.r.uniform(lo, hi) if self.chance(0.6) else self.r.lognormvariate(5.5, 1.3), 2)
        s = f"{v:,.2f}"
        if sym is None:
            sym = self.pick(["", "$", "€", "£", "USD ", "EUR "])
        return f"{sym}{s}"

    def code(self, prefixes: list[str], digits: tuple[int, int] = (3, 8)) -> str:
        n = self.r.randint(*digits)
        sep = self.pick(["-", "", "/", "-"])
        year = self.pick(["", f"{self.r.randint(2019, 2027)}{sep}"])
        return f"{self.pick(prefixes)}{sep}{year}{self.r.randint(10 ** (n - 1), 10**n - 1)}"

    def address(self) -> str:
        return str(self.f.address()).replace("\n", ", ") if self.chance(0.5) else str(self.f.address())

    def kv(self, label: str, value: str) -> str:
        sep = self.pick([": ", ":  ", " ", "  ", " - ", ":\n"])
        return f"{label}{sep}{value}"

    def para(self, n: tuple[int, int] = (2, 5)) -> str:
        return " ".join(str(self.f.sentence(nb_words=self.r.randint(6, 18))) for _ in range(self.r.randint(*n)))

    def iban(self) -> str:
        cc = self.pick(["GB", "DE", "FR", "NL", "ES", "IT"])
        body = "".join(str(self.r.randint(0, 9)) for _ in range(self.r.randint(14, 22)))
        return f"{cc}{self.r.randint(10, 99)} {' '.join(body[i : i + 4] for i in range(0, len(body), 4))}"

    def items_table(self, money_sym: str, n: tuple[int, int] = (1, 10)) -> tuple[list[str], float]:
        header = self.pick(
            [
                "Description  Qty  Unit Price  Amount",
                "Item  Quantity  Rate  Total",
                "Product  Qty  Price  Line Total",
                "DESCRIPTION  QTY  UNIT COST  AMOUNT",
                "Service  Hours  Rate  Amount",
                "Item  Description  Qty  Total",
            ]
        )
        rows = [header]
        total = 0.0
        for _ in range(self.r.randint(*n)):
            q = self.r.randint(1, 50)
            u = round(self.r.uniform(1, 900), 2)
            total += q * u
            desc = self.pick(
                [
                    self.f.catch_phrase(),
                    self.f.bs().title(),
                    self.f.word().title()
                    + " "
                    + self.pick(["kit", "service", "license", "unit", "hours", "subscription", "parts"]),
                ]
            )
            rows.append(f"{desc}  {q}  {money_sym}{u:,.2f}  {money_sym}{q * u:,.2f}")
        return rows, total

    # ------------------------------------------------------------------ doc types
    def invoice(self) -> str:
        cur, sym = self.pick(CURRENCIES)
        vendor = self.f.company()
        lines = [self.pick([vendor, vendor.upper()]), self.address(), self.f.company_email()]
        if self.chance(0.5):
            lines.append(
                self.kv(
                    self.pick(["VAT No", "VAT Reg No", "GSTIN", "Tax ID", "EIN"]),
                    self.code(["GB", "DE", "", "29"], (8, 10)),
                )
            )
        lines.append(self.pick(["INVOICE", "Invoice", "TAX INVOICE", "Commercial Invoice", "Sales Invoice", "BILL"]))
        meta = [
            self.kv(
                self.pick(["Invoice Number", "Invoice No", "Invoice #", "Inv. No.", "Bill No"]),
                self.code(["INV", "IN", "", "BL", "A"]),
            ),
            self.kv(self.pick(["Invoice Date", "Date", "Date of Issue", "Billing Date"]), self.date()),
            self.kv(self.pick(["Due Date", "Payment Due", "Due"]), self.date()),
        ]
        if self.chance(0.5):
            meta.append(
                self.kv(self.pick(["PO Number", "Purchase Order", "PO #", "Order Ref"]), self.code(["PO", "P"]))
            )
        self.r.shuffle(meta)
        lines += meta
        lines.append(self.kv(self.pick(["Bill To", "Billed To", "Customer", "Sold To"]), self.f.company()))
        lines.append(self.address())
        rows, sub = self.items_table(sym)
        lines += rows
        tax = sub * self.pick([0, 0.05, 0.07, 0.1, 0.18, 0.2])
        lines.append(self.kv(self.pick(["Subtotal", "Sub-total", "Net Amount", "Total excl. tax"]), f"{sym}{sub:,.2f}"))
        lines.append(self.kv(self.pick(["Tax", "VAT", "GST", "Sales Tax", "VAT 20%"]), f"{sym}{tax:,.2f}"))
        lines.append(
            self.kv(
                self.pick(["Total", "Total Due", "Amount Due", "Balance Due", "Grand Total", "TOTAL"]),
                f"{sym}{sub + tax:,.2f} {cur}",
            )
        )
        if self.chance(0.7):
            lines.append(self.pick(["Payment Details", "Bank details", "Remit to", "Payment Information"]))
            lines.append(self.kv("IBAN", self.iban()))
            if self.chance(0.6):
                lines.append(self.kv(self.pick(["SWIFT", "BIC", "SWIFT/BIC"]), self.f.swift()))
        if self.chance(0.6):
            lines.append(
                self.pick(
                    [
                        "Payment terms: Net 30",
                        "Thank you for your business.",
                        "Please pay within 14 days.",
                        "Late payments are subject to a 1.5% monthly fee.",
                        self.para((1, 2)),
                    ]
                )
            )
        return "\n".join(lines)

    def receipt(self) -> str:
        cur, sym = self.pick(CURRENCIES)
        shop = self.pick(
            [
                self.f.company(),
                f"{self.f.last_name()}'s {self.pick(['Cafe', 'Market', 'Diner', 'Pharmacy', 'Store', 'Bakery', 'Grill', 'Gas Station'])}",
            ]
        )
        lines = [shop.upper() if self.chance(0.6) else shop, self.f.street_address(), self.f.city()]
        if self.chance(0.5):
            lines.append(f"Tel {self.f.phone_number()}")
        lines.append(
            self.pick(["RECEIPT", "Sales Receipt", "CASH RECEIPT", "Customer Copy", "Thank you", "TRANSACTION RECORD"])
        )
        lines.append(f"{self.date()} {self.f.time(pattern=self.pick(['%H:%M', '%I:%M %p', '%H:%M:%S']))}")
        if self.chance(0.6):
            lines.append(
                self.kv(
                    self.pick(["Receipt #", "Trans", "Ticket", "Order #", "Txn"]), str(self.r.randint(1000, 999999))
                )
            )
        sub = 0.0
        for _ in range(self.r.randint(1, 12)):
            p = round(self.r.uniform(0.5, 60), 2)
            q = self.r.randint(1, 4)
            sub += p * q
            item = self.pick(
                [
                    self.f.word().title(),
                    self.pick(
                        [
                            "Coffee",
                            "Latte",
                            "Bagel",
                            "Milk 1L",
                            "Bread",
                            "Fuel",
                            "Sandwich",
                            "Water",
                            "Aspirin",
                            "Salad",
                            "Soda",
                        ]
                    ),
                ]
            )
            lines.append(f"{q} x {item}  {sym}{p * q:.2f}" if self.chance(0.5) else f"{item}  {p * q:.2f}")
        tax = sub * self.pick([0, 0.05, 0.0825, 0.1])
        lines += [
            self.kv(self.pick(["Subtotal", "SUBTOTAL", "Sub Total"]), f"{sub:.2f}"),
            self.kv(self.pick(["Tax", "Sales Tax", "VAT", "TAX"]), f"{tax:.2f}"),
            self.kv(self.pick(["TOTAL", "Total", "Amount Paid", "BALANCE"]), f"{sym}{sub + tax:.2f}"),
        ]
        pay = self.pick(["VISA", "MASTERCARD", "AMEX", "DEBIT", "CASH", "Apple Pay"])
        if pay == "CASH":
            lines += [f"CASH {sym}{sub + tax + self.r.randint(0, 20):.2f}", "CHANGE " + f"{self.r.uniform(0, 20):.2f}"]
        else:
            lines.append(f"{pay} **** {self.r.randint(1000, 9999)}")
            if self.chance(0.5):
                lines.append(f"Auth code: {self.r.randint(100000, 999999)}")
        lines.append(
            self.pick(
                [
                    "Thank you for shopping with us!",
                    "Please come again",
                    "No refunds without receipt",
                    "Have a nice day",
                    "",
                ]
            )
        )
        return "\n".join(lines)

    def purchase_order(self) -> str:
        cur, sym = self.pick(CURRENCIES)
        buyer = self.f.company()
        lines = [
            buyer,
            self.address(),
            self.pick(["PURCHASE ORDER", "Purchase Order", "P.O.", "PURCHASE ORDER FORM", "Order Form"]),
        ]
        meta = [
            self.kv(
                self.pick(["PO Number", "PO No", "P.O. Number", "Order Number", "PO #"]), self.code(["PO", "P", "ORD"])
            ),
            self.kv(self.pick(["Order Date", "Date", "PO Date"]), self.date()),
            self.kv(self.pick(["Delivery Date", "Ship By", "Required By", "Expected Delivery"]), self.date()),
            self.kv(self.pick(["Vendor", "Supplier", "To"]), self.f.company()),
            self.kv(self.pick(["Ship To", "Deliver To", "Delivery Address"]), self.address()),
        ]
        self.r.shuffle(meta)
        lines += meta
        rows, sub = self.items_table(sym)
        lines += rows
        lines.append(self.kv(self.pick(["Subtotal", "Total", "Order Total", "PO Total"]), f"{sym}{sub:,.2f}"))
        lines.append(
            self.pick(
                [
                    f"Authorized by: {self.f.name()}",
                    f"Approved by {self.f.name()}, {self.f.job()}",
                    "Please reference the PO number on all invoices and shipping documents.",
                    f"Terms: Net {self.pick([30, 45, 60])}. Shipping: {self.pick(['FOB', 'CIF', 'DAP', 'EXW'])}",
                ]
            )
        )
        if self.chance(0.4):
            lines.append(self.para((1, 3)))
        return "\n".join(lines)

    def bank_statement(self) -> str:
        cur, sym = self.pick(CURRENCIES)
        bank = self.pick(
            [
                f"{self.f.last_name()} {self.pick(['Bank', 'Savings Bank', 'Credit Union', 'Trust'])}",
                f"First {self.f.city()} Bank",
                self.f.company() + " Bank",
            ]
        )
        lines = [
            bank,
            self.pick(
                [
                    "ACCOUNT STATEMENT",
                    "Bank Statement",
                    "Statement of Account",
                    "Monthly Statement",
                    "Checking Account Statement",
                ]
            ),
        ]
        meta = [
            self.kv(self.pick(["Account Holder", "Account Name", "Customer"]), self.f.name()),
            self.kv(self.pick(["Account Number", "Account No", "A/C No"]), str(self.r.randint(10**9, 10**12))),
            self.kv(
                self.pick(["Statement Period", "Period", "From"]),
                f"{self.date()} {self.pick(['to', '-', 'through'])} {self.date()}",
            ),
        ]
        if self.chance(0.6):
            meta.append(self.kv("IBAN", self.iban()))
        if self.chance(0.4):
            meta.append(
                self.kv(self.pick(["Sort Code", "Routing Number", "IFSC"]), str(self.r.randint(100000, 999999999)))
            )
        self.r.shuffle(meta)
        lines += meta
        bal = round(self.r.uniform(100, 50000), 2)
        lines.append(
            self.kv(
                self.pick(["Opening Balance", "Balance Brought Forward", "Previous Balance", "Beginning Balance"]),
                f"{sym}{bal:,.2f}",
            )
        )
        lines.append(
            self.pick(
                [
                    "Date  Description  Debit  Credit  Balance",
                    "Date  Details  Withdrawals  Deposits  Balance",
                    "Txn Date  Narration  Dr  Cr  Balance",
                    "DATE  TRANSACTION  AMOUNT  BALANCE",
                ]
            )
        )
        for _ in range(self.r.randint(3, 25)):
            amt = round(self.r.lognormvariate(4.5, 1.2), 2)
            credit = self.chance(0.3)
            bal += amt if credit else -amt
            desc = self.pick(
                [
                    f"POS {self.f.company()}",
                    f"Transfer to {self.f.name()}",
                    "ATM Withdrawal",
                    f"Direct Debit {self.f.company()}",
                    "Salary Credit",
                    f"Card payment {self.f.company()}",
                    "Interest",
                    "Service Charge",
                    f"NEFT {self.f.name()}",
                    "Cheque deposit",
                ]
            )
            dc = f"  {amt:,.2f}" if credit else f"{amt:,.2f}  "
            lines.append(f"{self.date()}  {desc}  {dc}  {bal:,.2f}")
        lines.append(
            self.kv(
                self.pick(["Closing Balance", "Balance Carried Forward", "Ending Balance", "Available Balance"]),
                f"{sym}{bal:,.2f}",
            )
        )
        if self.chance(0.5):
            lines.append(
                self.pick(
                    [
                        "Please examine this statement promptly and report discrepancies within 30 days.",
                        f"Customer service: {self.f.phone_number()}",
                        "Deposits are insured up to applicable limits.",
                    ]
                )
            )
        return "\n".join(lines)

    def contract(self) -> str:
        title = self.pick(
            [
                "MASTER SERVICES AGREEMENT",
                "Service Agreement",
                "NON-DISCLOSURE AGREEMENT",
                "SUPPLY AGREEMENT",
                "Consulting Agreement",
                "LEASE AGREEMENT",
                "SOFTWARE LICENSE AGREEMENT",
                "Employment Agreement",
                "Memorandum of Understanding",
                "DISTRIBUTION AGREEMENT",
            ]
        )
        a, b = self.f.company(), self.f.company()
        lines = [
            title,
            f'This {title.title()} (the "Agreement") is entered into as of {self.date()} by and between {a} '
            f'("{self.pick(["Customer", "Client", "Licensee", "Company", "Buyer"])}") and {b} ("{self.pick(["Supplier", "Provider", "Licensor", "Consultant", "Vendor"])}").',
        ]
        if self.chance(0.5):
            lines.append("WHEREAS " + self.para((1, 2)) + " NOW, THEREFORE, the parties agree as follows:")
        clauses = [
            (
                "Term",
                f"This Agreement shall commence on the Effective Date and continue for {self.pick(['one (1) year', 'two (2) years', 'thirty-six (36) months', 'an initial term of 12 months'])}.",
            ),
            (
                "Renewal",
                self.pick(
                    [
                        "This Agreement shall automatically renew for successive one-year terms unless either party gives ninety (90) days written notice.",
                        "This Agreement will renew automatically.",
                        "Renewal shall be subject to mutual written agreement of the parties.",
                    ]
                ),
            ),
            ("Payment", f"Fees are payable within {self.pick([15, 30, 45, 60])} days of the invoice date."),
            (
                "Confidentiality",
                "Each party shall hold the Confidential Information of the other party in strict confidence and shall not disclose it to any third party.",
            ),
            (
                "Termination",
                self.pick(
                    [
                        "Either party may terminate this Agreement upon thirty (30) days written notice.",
                        "This Agreement may be terminated for material breach not cured within 30 days.",
                    ]
                ),
            ),
            (
                "Limitation of Liability",
                self.pick(
                    [
                        "In no event shall either party's aggregate liability exceed the fees paid in the twelve months preceding the claim.",
                        "The Supplier's liability shall be unlimited.",
                        "Neither party shall be liable for indirect or consequential damages.",
                    ]
                ),
            ),
            (
                "Indemnification",
                "Each party shall indemnify, defend and hold harmless the other party from third-party claims arising from its breach.",
            ),
            (
                "Governing Law",
                f"This Agreement shall be governed by the laws of {self.pick(['the State of New York', 'England and Wales', 'the State of Delaware', 'India', 'the Province of Ontario', 'Germany'])}.",
            ),
            (
                "Notices",
                "All notices under this Agreement shall be in writing and delivered to the addresses set out above.",
            ),
            (
                "Entire Agreement",
                "This Agreement constitutes the entire agreement between the parties and supersedes all prior understandings.",
            ),
            (
                "Force Majeure",
                "Neither party shall be liable for delays caused by events beyond its reasonable control.",
            ),
            (
                "Assignment",
                "Neither party may assign this Agreement without the prior written consent of the other party.",
            ),
        ]
        chosen = self.r.sample(clauses, self.r.randint(4, len(clauses)))
        for i, (head, body) in enumerate(chosen, start=1):
            numbering = self.pick([f"{i}. ", f"{i}.0 ", f"Section {i}. ", f"ARTICLE {i} - ", ""])
            lines.append(f"{numbering}{head.upper() if self.chance(0.4) else head}")
            lines.append(body + (" " + self.para((0, 2)) if self.chance(0.3) else ""))
        lines.append(
            "IN WITNESS WHEREOF, the parties have executed this Agreement as of the date first written above."
            if self.chance(0.7)
            else "Signed:"
        )
        lines.append(f"By: {self.f.name()}, {self.f.job()}    By: {self.f.name()}, {self.f.job()}")
        return "\n".join(lines)

    def id_document(self) -> str:
        kind = self.pick(
            [
                "DRIVER LICENSE",
                "PASSPORT",
                "NATIONAL IDENTITY CARD",
                "Identity Card",
                "RESIDENCE PERMIT",
                "VOTER ID",
                "STATE ID CARD",
            ]
        )
        lines = [
            self.pick(
                [
                    f"STATE OF {self.f.state().upper()}",
                    f"REPUBLIC OF {self.f.country().upper()}",
                    self.f.country().upper(),
                    "GOVERNMENT OF " + self.f.country().upper(),
                ]
            ),
            kind,
        ]
        fields = [
            self.kv(self.pick(["Name", "Surname", "Full Name", "Holder"]), self.f.name().upper()),
            self.kv(self.pick(["Date of Birth", "DOB", "Birth Date"]), self.date()),
            self.kv(
                self.pick(["Document No", "License No", "Passport No", "ID No", "Card Number"]),
                self.code(["", "D", "P", "X", "K"], (6, 9)),
            ),
            self.kv(self.pick(["Expiry Date", "Expires", "Date of Expiry", "EXP"]), self.date()),
            self.kv(self.pick(["Issue Date", "Date of Issue", "ISS"]), self.date()),
            self.kv(self.pick(["Sex", "Gender"]), self.pick(["M", "F", "X"])),
            self.kv(self.pick(["Nationality", "Country"]), self.f.country()),
        ]
        if self.chance(0.5):
            fields.append(self.kv("Address", self.address()))
        if self.chance(0.4):
            fields.append(
                self.kv(self.pick(["Height", "Eyes", "Class"]), self.pick(["5-10", "BRN", "BLU", "C", "6-01"]))
            )
        self.r.shuffle(fields)
        lines += fields
        if self.chance(0.4):
            lines.append(
                f"P<{self.f.country_code()}{self.f.last_name().upper()}<<{self.f.first_name().upper()}<<<<<<<<<<<<"
            )
        return "\n".join(lines)

    def insurance_claim(self) -> str:
        lines = [
            self.pick([f"{self.f.company()} Insurance", f"{self.f.last_name()} Mutual Insurance Co."]),
            self.pick(
                [
                    "CLAIM FORM",
                    "Insurance Claim Form",
                    "Notice of Loss",
                    "PROPERTY CLAIM",
                    "Auto Claim Report",
                    "Medical Claim Form",
                    "Proof of Loss",
                ]
            ),
        ]
        fields = [
            self.kv(self.pick(["Claim Number", "Claim No", "Claim #", "Reference"]), self.code(["CLM", "CL", "C"])),
            self.kv(self.pick(["Policy Number", "Policy No", "Policy #"]), self.code(["POL", "P", "HO", "AU"])),
            self.kv(self.pick(["Claimant", "Policyholder", "Insured Name", "Claimant Name"]), self.f.name()),
            self.kv(self.pick(["Date of Incident", "Date of Loss", "Accident Date"]), self.date()),
            self.kv(self.pick(["Claim Amount", "Amount Claimed", "Estimated Loss"]), self.money(200, 90000)),
        ]
        if self.chance(0.6):
            fields.append(self.kv(self.pick(["Phone", "Contact Number"]), self.f.phone_number()))
        self.r.shuffle(fields)
        lines += fields
        lines.append(
            self.pick(["Description of Loss", "Description of Incident", "What happened?", "Details of Claim"])
        )
        lines.append(
            self.pick(
                [
                    "Water damage from a burst pipe affected the ceiling and flooring.",
                    "The insured vehicle was rear-ended at a traffic light causing bumper damage.",
                    "Theft of electronics from the residence while the insured was away.",
                    "Hail storm damaged the roof and two windows.",
                    "Patient was admitted for emergency surgery.",
                    "Fire in the kitchen caused smoke damage throughout the property.",
                ]
            )
            + " "
            + self.para((1, 3))
        )
        lines.append(
            self.pick(
                [
                    "I certify that the information provided is true and complete.",
                    "Signature of claimant",
                    "Adjuster use only",
                    "Attach police report and repair estimates.",
                ]
            )
        )
        return "\n".join(lines)

    def letter(self) -> str:
        lines = []
        if self.chance(0.7):
            lines += [self.f.company(), self.address()]
        lines.append(self.date())
        lines += [self.f.name(), self.address()]
        if self.chance(0.6):
            lines.append(
                self.pick(["Subject: ", "Re: ", "RE: "]) + self.f.sentence(nb_words=self.r.randint(3, 8)).rstrip(".")
            )
        lines.append(
            self.pick(["Dear", "Dear Mr.", "Dear Ms.", "Dear Dr.", "To whom it may concern,", "Hello"])
            + (" " + self.f.last_name() + "," if self.chance(0.8) else "")
        )
        topics = list(LETTER_BODIES)
        topic = self.pick(topics)
        body = list(LETTER_BODIES[topic])
        self.r.shuffle(body)
        for sent_group in body[: self.r.randint(2, len(body))]:
            lines.append(
                sent_group.format(
                    name=self.f.name(),
                    date=self.date(),
                    company=self.f.company(),
                    amount=self.money(),
                    city=self.f.city(),
                )
            )
        if self.chance(0.3):
            lines.append(self.para((1, 3)))
        if self.chance(0.3):
            lines.append(
                self.pick(
                    [
                        f"The outstanding amount of {self.money()} is noted.",
                        "Please find the enclosed documents.",
                        "We look forward to your reply.",
                        "Your invoice has been forwarded to accounts.",
                    ]
                )
            )
        lines.append(
            self.pick(["Sincerely,", "Yours faithfully,", "Best regards,", "Kind regards,", "Yours sincerely,"])
        )
        lines.append(self.f.name())
        if self.chance(0.6):
            lines.append(self.f.job())
        return "\n".join(lines)

    def other(self) -> str:
        kind = self.pick(["notes", "news", "recipe", "agenda", "report", "form", "list", "manual", "resume", "email"])
        if kind == "notes":
            lines = [self.pick(["Meeting notes", "Notes", "Minutes"]), self.date()] + [
                f"- {self.f.sentence()}" for _ in range(self.r.randint(3, 10))
            ]
        elif kind == "news":
            lines = [self.f.sentence(nb_words=8).upper()] + [self.para((3, 6)) for _ in range(self.r.randint(2, 4))]
        elif kind == "recipe":
            lines = (
                [f"{self.f.word().title()} {self.pick(['Soup', 'Cake', 'Curry', 'Salad', 'Pasta'])}", "Ingredients"]
                + [
                    f"{self.r.randint(1, 4)} {self.pick(['cups', 'tbsp', 'tsp', 'g'])} {self.f.word()}"
                    for _ in range(self.r.randint(4, 9))
                ]
                + ["Method", self.para((3, 6))]
            )
        elif kind == "agenda":
            lines = [self.pick(["AGENDA", "Agenda", "Workshop Schedule"]), self.date()] + [
                f"{self.r.randint(8, 17)}:{self.pick(['00', '15', '30', '45'])}  {self.f.catch_phrase()}"
                for _ in range(self.r.randint(3, 9))
            ]
        elif kind == "report":
            lines = [
                self.pick(["Quarterly Report", "Project Status Report", "Technical Report", "Incident Report"]),
                self.f.company(),
            ] + [
                f"{h}\n{self.para((2, 4))}"
                for h in self.r.sample(["Summary", "Background", "Findings", "Next Steps", "Risks", "Timeline"], 3)
            ]
        elif kind == "form":
            lines = [self.pick(["Registration Form", "Application Form", "Feedback Form", "Survey"])] + [
                self.kv(
                    self.pick(["Name", "Email", "Phone", "Department", "Comments", "Signature"]),
                    self.pick([self.f.name(), self.f.email(), "", self.f.sentence()]),
                )
                for _ in range(self.r.randint(3, 8))
            ]
        elif kind == "list":
            lines = [self.pick(["Checklist", "Packing list", "Inventory", "To do"])] + [
                f"[ ] {self.f.sentence(nb_words=4)}" for _ in range(self.r.randint(4, 12))
            ]
        elif kind == "manual":
            lines = (
                [f"{self.f.word().title()} {self.pick(['User Guide', 'Installation Manual', 'Quick Start'])}"]
                + [f"Step {i}: {self.f.sentence()}" for i in range(1, self.r.randint(4, 10))]
                + ["Warning: " + self.f.sentence()]
            )
        elif kind == "resume":
            lines = (
                [self.f.name(), self.f.email(), self.f.job(), "Experience"]
                + [f"{self.f.company()} - {self.f.job()} ({self.r.randint(2005, 2024)})" for _ in range(3)]
                + ["Education", self.para((1, 2)), "Skills", ", ".join(self.f.words(6))]
            )
        else:
            lines = [
                f"From: {self.f.email()}",
                f"To: {self.f.email()}",
                f"Subject: {self.f.sentence(nb_words=5)}",
                self.para((2, 5)),
                "Thanks,",
                self.f.first_name(),
            ]
        return "\n".join(lines)


GENERATORS: dict[str, Callable[[_Gen], str]] = {
    "invoice": _Gen.invoice,
    "contract": _Gen.contract,
    "bank_statement": _Gen.bank_statement,
    "id_document": _Gen.id_document,
    "purchase_order": _Gen.purchase_order,
    "insurance_claim": _Gen.insurance_claim,
    "receipt": _Gen.receipt,
    "letter": _Gen.letter,
    "other": _Gen.other,
}
assert set(GENERATORS) == set(DOC_TYPES)


def ocr_noise(text: str, rng: random.Random, level: float) -> str:
    """Inject OCR-like errors. ``level`` ~ probability scale (0 = clean, 0.1 = very noisy)."""
    if level <= 0:
        return text
    out: list[str] = []
    i = 0
    while i < len(text):
        two = text[i : i + 2]
        if two in OCR_CONFUSIONS and rng.random() < level:
            out.append(rng.choice(OCR_CONFUSIONS[two]))
            i += 2
            continue
        ch = text[i]
        r = rng.random()
        if ch in OCR_CONFUSIONS and r < level:
            out.append(rng.choice(OCR_CONFUSIONS[ch]))
        elif ch == " " and r < level * 0.5:
            pass  # merged words
        elif ch.isalpha() and r < level * 0.15:
            pass  # dropped char
        elif r < level * 0.05:
            out.append(ch + rng.choice([" ", ".", "'", "~"]))
        else:
            out.append(ch)
        i += 1
    lines = "".join(out).split("\n")
    if rng.random() < level * 3 and len(lines) > 4:  # partial reading-order shuffle
        a = rng.randrange(0, len(lines) - 2)
        lines[a], lines[a + 1] = lines[a + 1], lines[a]
    if rng.random() < 0.15 and len(lines) > 6:  # truncated page (only the first part was scanned)
        lines = lines[: rng.randint(max(3, len(lines) // 3), len(lines))]
    return "\n".join(lines)


def generate(n_per_class: int, seed: int = 13, noise: tuple[float, float] = (0.0, 0.08)) -> tuple[list[str], list[str]]:
    from faker import Faker

    rng = random.Random(seed)
    faker = Faker(["en_US", "en_GB", "en_IN", "de_DE", "fr_FR"])
    Faker.seed(seed)
    gen = _Gen(rng, faker)
    texts: list[str] = []
    labels: list[str] = []
    for label in DOC_TYPES:
        fn = GENERATORS[label]
        for _ in range(n_per_class):
            t = fn(gen)
            lvl = rng.uniform(*noise) if rng.random() < 0.7 else 0.0
            texts.append(ocr_noise(t, rng, lvl))
            labels.append(label)
    order = list(range(len(texts)))
    rng.shuffle(order)
    return [texts[i] for i in order], [labels[i] for i in order]
