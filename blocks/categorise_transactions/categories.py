"""The fixed transaction taxonomy and direction constraints."""

from __future__ import annotations

from typing import Literal

Category = Literal[
    "salary",
    "business_income",
    "other_income",
    "rent",
    "home_loan_payment",
    "loan_payment",
    "card_payment",
    "own_transfer",
    "groceries",
    "utilities",
    "dining_shopping",
    "travel",
    "gambling",
    "property_related",
    "cash",
    "other",
]

DEFINITIONS: dict[str, str] = {
    "salary": "Credit of pay or bonus from an employer named in the employer table.",
    "business_income": "Credit from trade, client invoices, shop takings or merchant collections.",
    "other_income": "Other external credit: interest, dividends, refunds, gifts or sale proceeds.",
    "rent": "Debit paying residential rent, not society maintenance or rent received.",
    "home_loan_payment": "Debit paying a home-loan instalment.",
    "loan_payment": "Debit paying a personal-loan or auto-loan instalment.",
    "card_payment": "Debit paying a credit-card bill, not a card purchase.",
    "own_transfer": "Transfer between bank accounts sharing at least one holder.",
    "groceries": "Debit buying food and household supplies from grocers or supermarkets.",
    "utilities": "Debit for electricity, water, gas, telecom or society maintenance.",
    "dining_shopping": "Debit for restaurants, food delivery and other retail shopping.",
    "travel": "Debit for transport, fuel, hotels or travel agents.",
    "gambling": "Debit or credit involving betting, casinos, lottery or fantasy gaming.",
    "property_related": "Debit towards buying a home: booking, duty, registration or buyer fees.",
    "cash": "Cash deposited or withdrawn at an ATM or branch, in either direction.",
    "other": "Other debit such as insurance, medical bills, bank charges or P2P transfers.",
}

CREDIT_ONLY = {"salary", "business_income", "other_income"}
BOTH = {"own_transfer", "cash", "gambling"}


def allowed(category: Category, direction: str) -> bool:
    if category in BOTH:
        return True  # valid for credit or debit

    if category in CREDIT_ONLY:
        if direction == "credit":
            return True
        return False  # credit-only category on a debit

    # otherwise the category is debit-only
    if direction == "debit":
        return True
    return False
