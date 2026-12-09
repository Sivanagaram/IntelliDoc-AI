"""Synthetic labelled contract clauses for the multi-label clause-risk model."""

from __future__ import annotations

import random
from typing import Any

LABELS: tuple[str, ...] = (
    "auto_renewal",
    "unlimited_liability",
    "penalty",
    "exclusivity",
    "non_compete",
    "data_transfer",
    "termination_for_convenience",
    "unusual_payment_terms",
)

PARTY = [
    "the Supplier",
    "the Customer",
    "the Provider",
    "the Client",
    "the Licensee",
    "the Licensor",
    "the Vendor",
    "the Contractor",
    "the Company",
    "the Consultant",
    "either party",
    "the Distributor",
]
PERIOD = [
    "one (1) year",
    "twelve (12) months",
    "two (2) years",
    "successive one-year terms",
    "36 months",
    "additional periods of one year",
    "renewal terms of equal length",
]
NUM = ["thirty (30)", "sixty (60)", "ninety (90)", "fifteen (15)", "120", "180", "seven (7)", "45"]

TEMPLATES: dict[str, list[str]] = {
    "auto_renewal": [
        "This Agreement shall automatically renew for {period} unless terminated.",
        "Upon expiry of the initial term, this Agreement will renew automatically for {period}.",
        "The term shall be extended automatically for {period} on the same terms and conditions.",
        "This contract is evergreen and continues to renew for {period} until cancelled.",
        "The subscription auto-renews for {period} at the then-current list price.",
        "Unless {party} cancels, the services renew automatically for {period}.",
    ],
    "unlimited_liability": [
        "{party_c}'s liability under this Agreement shall be unlimited.",
        "Nothing in this Agreement shall limit the liability of {party}, which shall be unlimited in amount.",
        "{party_c} shall indemnify {party2} without limitation against any and all claims, losses and damages.",
        "The limitation of liability in this section shall not apply, and {party}'s liability is uncapped.",
        "{party_c} accepts unlimited liability for all direct, indirect and consequential losses.",
        "There is no cap on the aggregate liability of {party} for any claim arising under this Agreement.",
    ],
    "penalty": [
        "If {party} fails to deliver on time, it shall pay liquidated damages of {pct}% of the contract value per day of delay.",
        "A penalty of {money} shall be payable for each breach of the service levels.",
        "Late payment shall incur a penalty fee of {pct}% per week on the outstanding amount.",
        "{party_c} shall forfeit the entire deposit and pay a cancellation charge of {money}.",
        "Any early termination by {party} triggers a termination fee equal to all remaining fees for the term.",
    ],
    "exclusivity": [
        "During the term {party} shall procure such services exclusively from {party2}.",
        "{party_c} grants {party2} the exclusive right to distribute the products in the Territory.",
        "{party_c} shall not engage any other provider for similar services during the term.",
        "This is an exclusive arrangement and {party} may not purchase competing products from third parties.",
        "{party_c} appoints {party2} as its sole and exclusive supplier.",
    ],
    "non_compete": [
        "For a period of {period} after termination, {party} shall not compete with {party2} in the Territory.",
        "{party_c} shall not, directly or indirectly, engage in any business that competes with {party2}.",
        "{party_c} agrees not to solicit or hire any employees of {party2} for {period} after the term.",
        "The Consultant shall not provide similar services to any competitor of the Company during the term and for {period} thereafter.",
    ],
    "data_transfer": [
        "{party_c} may transfer personal data to its affiliates and subcontractors located outside the European Economic Area without prior notice.",
        "Customer data may be stored and processed in any country where {party} or its subprocessors operate.",
        "{party_c} may share customer data with third parties for marketing and analytics purposes.",
        "Personal data may be transferred internationally without the need for standard contractual clauses.",
        "{party_c} may disclose Customer Data to its partners at its sole discretion.",
    ],
    "termination_for_convenience": [
        "{party_c} may terminate this Agreement at any time for convenience upon {num} days' notice.",
        "{party_c} may terminate this Agreement for any reason or no reason by giving {num} days written notice.",
        "{party_c} reserves the right to terminate immediately at its sole discretion without cause.",
        "This Agreement may be cancelled by {party} at will, without liability, upon written notice.",
    ],
    "unusual_payment_terms": [
        "All fees are payable {pct}% in advance upon signature and are non-refundable.",
        "Payment is due within {num} days, and invoices not disputed within two days are deemed accepted.",
        "{party_c} shall pay the full annual fee upfront, and no refunds shall be given under any circumstances.",
        "Fees may be increased by {party} at any time without notice.",
        "Interest on late payments shall accrue at {pct}% per month, compounded daily.",
        "{party_c} shall prepay all fees for the entire term within five days of the Effective Date.",
    ],
}
NEUTRAL = [
    "Each party shall keep confidential all non-public information received from the other party.",
    "This Agreement shall be governed by the laws of {law}.",
    "Invoices are payable within {num} days of receipt.",
    "Either party may terminate this Agreement for material breach if the breach is not cured within {num} days after written notice.",
    "In no event shall either party's aggregate liability exceed the fees paid in the twelve months preceding the claim.",
    "Neither party shall be liable for indirect, incidental or consequential damages.",
    "The Supplier shall perform the services in a professional manner consistent with industry standards.",
    "All notices shall be in writing and delivered to the addresses set out above.",
    "This Agreement constitutes the entire agreement between the parties.",
    "Neither party may assign this Agreement without the prior written consent of the other party.",
    "Neither party shall be liable for delays caused by events beyond its reasonable control.",
    "The Supplier shall comply with all applicable data protection laws and process personal data only on documented instructions.",
    "This Agreement shall renew only upon the mutual written agreement of the parties.",
    "This Agreement shall automatically renew for {period} unless either party gives {num} days' written notice of non-renewal.",
    "The Customer may terminate for cause where the Supplier materially breaches this Agreement.",
    "The parties shall attempt in good faith to resolve any dispute by negotiation.",
    "Each party warrants that it has full power and authority to enter into this Agreement.",
    "The Supplier shall maintain insurance coverage of not less than {money}.",
    "Amendments to this Agreement must be in writing and signed by both parties.",
    "The Customer shall provide the Supplier with reasonable access to its premises.",
    "The Supplier grants the Customer a non-exclusive licence to use the deliverables.",
    "Fees are fixed for the initial term and payable monthly in arrears.",
    "The headings in this Agreement are for convenience only.",
    "This Agreement may be executed in counterparts.",
    "The Supplier shall provide the services described in each Statement of Work.",
    "Each party shall bear its own costs in connection with this Agreement.",
]
NEUTRAL += [
    "The annual fee for the initial term is {money}.",
    "The total contract value is {money}, payable in equal monthly instalments.",
    "{company}",
    "By: {name}, {job}",
    "By: {name}, {job} By: {name2}, {job2} Date: {date} Date: {date}",
    "Signed for and on behalf of {company}.",
    "IN WITNESS WHEREOF, the parties have executed this Agreement as of the date first written above.",
    "This Agreement is entered into as of {date} by and between {company}, a Delaware corporation, and {company2}.",
    "{company} shall provide the hosting and support services described in each Statement of Work.",
    '"Confidential Information" means any information disclosed by one party to the other.',
    "Services Supplier shall provide the services described in the applicable order form.",
    "Term This Agreement shall commence on the Effective Date and continue for an initial term of {period}.",
    "Each party shall designate a project manager responsible for day-to-day communication.",
    "The Supplier will deliver monthly service reports to the Customer.",
    "Schedule A sets out the service levels applicable to the services.",
]
LAWS = ["England and Wales", "the State of New York", "Delaware", "Germany", "Ontario", "Singapore"]
_FAKER: list[object] = []


def _faker() -> object:
    if not _FAKER:
        from faker import Faker

        Faker.seed(11)
        _FAKER.append(Faker("en_US"))
    return _FAKER[0]


def _fill(t: str, rng: random.Random) -> str:
    p1, p2 = rng.sample(PARTY, 2)
    f: Any = _faker()
    return t.format(
        party=p1,
        party_c=p1[0].upper() + p1[1:],
        party2=p2,
        period=rng.choice(PERIOD),
        num=rng.choice(NUM),
        pct=rng.choice(["1", "2", "5", "10", "15", "50", "100"]),
        money=rng.choice(["USD 10,000", "EUR 50,000", "$250,000", "GBP 5,000", "USD 84,000.00"]),
        law=rng.choice(LAWS),
        company=f.company(),
        company2=f.company(),
        name=f.name(),
        name2=f.name(),
        job=f.job(),
        job2=f.job(),
        date=f.date(pattern="%B %d, %Y"),
    )


def generate(n_per_label: int = 150, n_neutral: int = 1600, seed: int = 11) -> tuple[list[str], list[list[int]]]:
    rng = random.Random(seed)
    texts: list[str] = []
    labels: list[list[int]] = []
    for li, lab in enumerate(LABELS):
        for _ in range(n_per_label):
            y = [0] * len(LABELS)
            y[li] = 1
            t = _fill(rng.choice(TEMPLATES[lab]), rng)
            if rng.random() < 0.15:  # multi-label clause
                other = rng.choice([x for x in LABELS if x != lab])
                t += " " + _fill(rng.choice(TEMPLATES[other]), rng)
                y[LABELS.index(other)] = 1
            elif rng.random() < 0.3:
                t = _fill(rng.choice(NEUTRAL), rng) + " " + t
            texts.append(t)
            labels.append(y)
    for _ in range(n_neutral):
        t = _fill(rng.choice(NEUTRAL), rng)
        if rng.random() < 0.3:
            t += " " + _fill(rng.choice(NEUTRAL), rng)
        texts.append(t)
        labels.append([0] * len(LABELS))
    order = list(range(len(texts)))
    rng.shuffle(order)
    return [texts[i] for i in order], [labels[i] for i in order]
