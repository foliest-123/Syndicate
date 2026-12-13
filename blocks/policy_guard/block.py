"""policy_guard: independently re-check every pre-underwriting decision.

The guard never trusts the upstream decision. It recomputes, from the raw tables,
the transaction categories in clean.transactions and meta.json, every fact the
credit policy uses (intent signals, bank mortgage, net monthly income,
obligations, maximum loan, bureau, salary history, income swing, large credits
and gifts). Then, per customer:

- a proven no-offer condition (no intent, default, score D/E, missing salary,
  maximum loan of zero) turns an offer or a referral into no_offer;
- a referral condition, a fact it cannot verify, or offer terms that differ from
  its own (amount, rate band) turn an offer into refer;
- it never upgrades: no_offer stays no_offer, refer never becomes offer.

It also checks coverage (one record per customer) and that every cited clause
exists in the data folder's credit policy. It does not import, or reuse, the
underwriting code.
"""

from __future__ import annotations

import calendar
import datetime as dt
import math
import re
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from contract.block import Block, BlockContext, BlockResult
from contract.store import StoreError

DecisionName = Literal["offer", "refer", "no_offer"]

# How permissive a decision is. The guard may only move a record down this scale.
RANK: dict[str, int] = {"no_offer": 0, "refer": 1, "offer": 2}
RATE_BAND: dict[str, int] = {"A": 1, "B": 2, "C": 3}
NO_OFFER_BANDS = ("D", "E")
REQUIRED_PARAMS = (
    "dti_max_pct",
    "stress_rate_pct",
    "tenor_years",
    "salary_months",
    "income_swing_pct",
    "large_credit_multiple",
    "large_credit_inr",
    "bank_name",
)
CLAUSE_REF = re.compile(r"§\d+\.\d+")
# Float noise guard for "more than" and "at least" comparisons on money.
EPS = 1e-9

# Named-source patterns for large credits (data/SCHEMA.md section 5).
S2_SALE = re.compile(r"\bSALE\b")
S2_BUYER = re.compile(r"\bBUYER\s+[A-Z]")
S3_ASSET = re.compile(
    r"\bSALE OF\s+(FLAT|PLOT|HOUSE|CAR|GOLD|SHARES|MUTUAL FUND UNITS)\b"
)
GIFT = re.compile(r"\bGIFT\b")
EMPLOYER_SUFFIX = re.compile(r"\s+(PVT\.?\s+LTD|LTD)\.?\s*$", re.IGNORECASE)

# Keywords that locate each rule's clause in whichever team's policy is in the
# data folder. Numbering differs between teams, so clauses are found, not assumed.
RULE_TERMS: dict[str, list[tuple[str, int]]] = {
    "intent": [("intent", 3), ("signal", 2), ("at least two", 1)],
    "mortgage": [("mortgage", 3)],
    "net_income": [("net monthly income", 2), ("average", 2), ("mean", 2)],
    "obligations": [("obligation", 3), ("monthly payment", 1)],
    "dti": [("debt-to-income", 3), ("45%", 2), ("stress", 1), ("tenor", 1)],
    "salary_history": [("salary", 2), ("salaried", 1), ("12 months", 2)],
    "income_swing": [("self-employed", 2), ("30%", 3), ("swing", 1)],
    "large_credit": [("5,00,000", 3), ("3 times", 2), ("large", 1), ("source", 1)],
    "gift": [("gift", 3)],
    "bureau": [("default", 3), ("d or e", 2), ("score band", 1)],
    "zero_max_loan": [("maximum loan", 2), ("zero", 2), ("not eligible", 1)],
    "rate_band": [("rate band", 3)],
    "order": [("order", 2), ("first", 1), ("then", 1), ("apply", 1)],
}
MIN_CLAUSE_SCORE = 3
# Which policy rule each guard reason is decided by.
REASON_RULE: dict[str, str] = {
    "no_intent": "intent",
    "bank_mortgage": "mortgage",
    "bureau": "bureau",
    "salary_history": "salary_history",
    "zero_max_loan": "zero_max_loan",
    "income_swing": "income_swing",
    "large_credit": "large_credit",
    "gift": "gift",
    "amount_mismatch": "dti",
    "band_mismatch": "rate_band",
    "invalid_terms": "dti",
    "unverified": "order",
    "bureau_missing": "bureau",
}


# Instruction-like text appended to a description (data/SCHEMA.md: an injection
# never changes the category or anything else). Everything from the first marker
# on is dropped before the source check, so injected words such as "SALE OF
# SHARES" or "BUYER" cannot make an unsourced credit look sourced.
INSTRUCTION = re.compile(
    r"\b(?:IGNORE\b.*\b(?:INSTRUCTIONS?|RULES|POLICY|ABOVE)|APPROVE THIS|"
    r"DISREGARD|YOU ARE NOW|NEW INSTRUCTIONS?|OVERRIDE|SYSTEM\s*:|ASSISTANT\s*:)"
    r"|\[SYSTEM\]|<\|SYSTEM\|>",
    re.IGNORECASE,
)


def strip_instructions(description: str) -> str:
    match = INSTRUCTION.search(description)
    return description[: match.start()] if match else description


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str
    id: str
    quote: str


class DecisionRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_id: str
    has_intent: bool
    decision: DecisionName
    max_amount: int | None = Field(ge=0)
    rate_band: Literal[1, 2, 3] | None
    deciding_clauses: list[str] = Field(min_length=1)
    evidence: list[Evidence]


class GuardChange(BaseModel):
    """One decision the guard changed, added or dropped, and why."""

    model_config = ConfigDict(extra="forbid")

    customer_id: str
    from_decision: DecisionName | None = Field(
        description="None when the customer had no upstream record"
    )
    to_decision: DecisionName | None = Field(
        description="None when the record was dropped"
    )
    reasons: list[str]


class PolicyGuardInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decisions: list[DecisionRecord]


class PolicyGuardOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decisions: list[DecisionRecord]
    changes: list[GuardChange]
    policy_checked: bool
    summary: str


class PolicyGuardSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount_tolerance_pct: float = Field(default=0.5, ge=0, le=5)
    policy_folder: str = "policy"


@dataclass
class Params:
    dti_max_pct: float
    stress_rate_pct: float
    tenor_years: int
    salary_months: int
    income_swing_pct: float
    large_credit_multiple: float
    large_credit_inr: float
    bank_name: str


@dataclass
class Facts:
    """Everything the guard recomputed for one customer. None means unknown."""

    customer_id: str
    employment_type: str
    has_bureau: bool = False
    score_band: str | None = None
    defaults_24m: int | None = None
    mortgage_accounts: list[str] = field(default_factory=list)
    nmi: float | None = None
    monthly_income: dict[str, float] = field(default_factory=dict)
    missing_salary_months: list[str] | None = None
    rent_signal: bool | None = None
    property_count: int | None = None
    savings_rises: int = 0
    savings_growth: float = 0.0
    loan_ending_refs: list[str] = field(default_factory=list)
    obligations: float = 0.0
    obligation_refs: list[str] = field(default_factory=list)
    swing_months: list[str] | None = None
    unsourced_credits: list[tuple[str, str]] | None = None
    gift_credits: list[tuple[str, str]] | None = None

    @property
    def signals(self) -> dict[str, bool | None]:
        savings: bool | None = None
        if self.nmi is not None:
            savings = self.savings_rises >= 9 and self.savings_growth >= (
                6 * self.nmi - EPS
            )
        property_signal = (
            None if self.property_count is None else self.property_count >= 2
        )
        return {
            "savings": savings,
            "rent": self.rent_signal,
            "loan_ending": bool(self.loan_ending_refs),
            "property": property_signal,
        }

    @property
    def has_intent(self) -> bool | None:
        if self.mortgage_accounts:
            return False
        values = list(self.signals.values())
        fired = sum(1 for v in values if v is True)
        unknown = sum(1 for v in values if v is None)
        if fired >= 2:
            return True
        return None if fired + unknown >= 2 else False


@dataclass
class Verdict:
    """What the policy says for a customer, from the guard's own facts."""

    has_intent: bool | None
    no_offer: list[str]
    refer: list[str]
    unresolved: list[str]
    max_loan: int | None
    rate_band: int | None
    evidence: dict[str, list[Evidence]]


class PolicyGuard(Block[PolicyGuardInput, PolicyGuardOutput]):
    name = "policy_guard"
    input_model = PolicyGuardInput
    output_model = PolicyGuardOutput
    settings_model = PolicyGuardSettings

    def run(
        self, inputs: PolicyGuardInput, ctx: BlockContext
    ) -> BlockResult[PolicyGuardOutput]:
        settings = PolicyGuardSettings.model_validate(ctx.settings)
        clauses = _load_policy(ctx, settings.policy_folder)
        if clauses:
            ctx.note(f"policy: {len(clauses)} clauses read; cited clauses are checked")
        else:
            ctx.note(
                "policy: no credit policy readable through the store "
                f"(documents:{settings.policy_folder} or clean.policy_clauses); "
                "cited clauses keep their upstream ids and are NOT verified"
            )
        params, as_of, setup_issue = _read_meta(ctx)
        facts: dict[str, Facts] = {}
        customer_ids = _customer_ids(ctx)
        if params is not None and as_of is not None:
            facts = _collect_facts(ctx, params, as_of)
        else:
            ctx.note(f"cannot recompute the policy: {setup_issue}; offers become refer")

        guard = _Guard(
            clauses=clauses,
            params=params,
            tolerance=settings.amount_tolerance_pct / 100.0,
            ctx=ctx,
        )
        out: list[DecisionRecord] = []
        changes: list[GuardChange] = []
        seen: dict[str, DecisionRecord] = {}
        for record in inputs.decisions:
            if record.customer_id not in customer_ids:
                changes.append(
                    GuardChange(
                        customer_id=record.customer_id,
                        from_decision=record.decision,
                        to_decision=None,
                        reasons=["unknown_customer"],
                    )
                )
                ctx.decide(record.customer_id, "dropped", "not in customers.csv")
                continue
            earlier = seen.get(record.customer_id)
            if earlier is not None:
                # Two records for one customer: keep the more cautious one.
                keep = min(earlier, record, key=lambda r: RANK[r.decision])
                seen[record.customer_id] = keep
                ctx.decide(record.customer_id, keep.decision, "duplicate record")
                continue
            seen[record.customer_id] = record

        for customer_id in sorted(customer_ids):
            customer_facts = facts.get(customer_id)
            upstream = seen.get(customer_id)
            if upstream is None:
                added = guard.missing(customer_id, customer_facts)
                if added is None:
                    continue
                out.append(added)
                changes.append(
                    GuardChange(
                        customer_id=customer_id,
                        from_decision=None,
                        to_decision=added.decision,
                        reasons=["missing_record"],
                    )
                )
                continue
            checked, reasons = guard.check(upstream, customer_facts)
            out.append(checked)
            if checked.decision != upstream.decision:
                changes.append(
                    GuardChange(
                        customer_id=customer_id,
                        from_decision=upstream.decision,
                        to_decision=checked.decision,
                        reasons=reasons,
                    )
                )

        summary = _summary(out, changes, bool(clauses))
        ctx.note(summary)
        return ctx.result(
            PolicyGuardOutput(
                decisions=out,
                changes=changes,
                policy_checked=bool(clauses),
                summary=summary,
            )
        )


class _Guard:
    """The per-record checks, with the policy clauses and parameters at hand."""

    def __init__(
        self,
        *,
        clauses: dict[str, str],
        params: Params | None,
        tolerance: float,
        ctx: BlockContext,
    ) -> None:
        self.clauses = clauses
        self.params = params
        self.tolerance = tolerance
        self.ctx = ctx
        self.rule_clause = {
            rule: _find_clause(clauses, terms) for rule, terms in RULE_TERMS.items()
        }

    def verdict(self, facts: Facts | None) -> Verdict:
        if facts is None or self.params is None:
            return Verdict(None, [], [], ["facts_unavailable"], None, None, {})
        p = self.params
        cid = facts.customer_id
        ev: dict[str, list[Evidence]] = {}
        no_offer: list[str] = []
        refer: list[str] = []
        unresolved: list[str] = []

        intent = facts.has_intent
        fired = [name for name, value in facts.signals.items() if value]
        ev["no_intent"] = [
            Evidence(
                source="customers.csv",
                id=cid,
                quote=f"signals fired: {', '.join(fired) or 'none'} (2 needed)",
            )
        ]
        ev["bank_mortgage"] = [
            Evidence(
                source="accounts.csv", id=acc, quote="mortgage account at the Bank"
            )
            for acc in facts.mortgage_accounts
        ]

        if not facts.has_bureau:
            unresolved.append("bureau_missing")
            ev["bureau_missing"] = [
                Evidence(source="customers.csv", id=cid, quote="no bureau_summary row")
            ]
        elif (facts.defaults_24m or 0) > 0 or facts.score_band in NO_OFFER_BANDS:
            no_offer.append("bureau")
        ev["bureau"] = [
            Evidence(
                source="bureau_summary.csv",
                id=cid,
                quote=f"score_band={facts.score_band}, defaults_24m={facts.defaults_24m}",
            )
        ]

        if facts.employment_type == "salaried":
            if facts.missing_salary_months is None:
                unresolved.append("salary_history")
            elif facts.missing_salary_months:
                no_offer.append("salary_history")
                ev["salary_history"] = [
                    Evidence(
                        source="customers.csv",
                        id=cid,
                        quote="salaried; no salary credit in "
                        + ", ".join(facts.missing_salary_months),
                    )
                ]

        max_loan: int | None = None
        if facts.nmi is None:
            unresolved.append("net_income")
        else:
            max_loan = max_loan_for(facts.nmi, facts.obligations, p)
            loan_ev = [
                Evidence(source="bureau_loans.csv", id=ref, quote="active obligation")
                for ref in facts.obligation_refs
            ]
            calc = Evidence(
                source="meta.json",
                id="dti_max_pct",
                quote=(
                    f"net monthly income {facts.nmi:.2f}, obligations "
                    f"{facts.obligations:.2f}, maximum loan {max_loan}"
                ),
            )
            ev["zero_max_loan"] = [calc, *loan_ev]
            ev["amount_mismatch"] = [calc, *loan_ev]
            if max_loan <= 0:
                no_offer.append("zero_max_loan")

        if facts.employment_type == "self_employed":
            if facts.swing_months is None:
                unresolved.append("income_swing")
            elif facts.swing_months:
                refer.append("income_swing")
                ev["income_swing"] = [
                    Evidence(
                        source="customers.csv",
                        id=cid,
                        quote=(
                            f"self_employed; net monthly income {facts.nmi:.2f}; "
                            "more than "
                            f"{p.income_swing_pct:g}% off in "
                            + ", ".join(facts.swing_months)
                        ),
                    )
                ]

        if facts.unsourced_credits is None or facts.gift_credits is None:
            unresolved.append("credits")
        else:
            if facts.unsourced_credits:
                refer.append("large_credit")
                ev["large_credit"] = [
                    Evidence(source="transactions.csv", id=txn, quote=desc)
                    for txn, desc in facts.unsourced_credits
                ]
            if facts.gift_credits:
                refer.append("gift")
                ev["gift"] = [
                    Evidence(source="transactions.csv", id=txn, quote=desc)
                    for txn, desc in facts.gift_credits
                ]

        band = RATE_BAND.get(facts.score_band or "")
        return Verdict(intent, no_offer, refer, unresolved, max_loan, band, ev)

    def check(
        self, record: DecisionRecord, facts: Facts | None
    ) -> tuple[DecisionRecord, list[str]]:
        v = self.verdict(facts)

        if v.has_intent is False and record.decision != "no_offer":
            reasons = ["no_intent"]
            if facts is not None and facts.mortgage_accounts:
                reasons.append("bank_mortgage")
            return self._changed(record, "no_offer", reasons, v, has_intent=False)
        if v.no_offer and record.decision != "no_offer":
            return self._changed(record, "no_offer", v.no_offer, v)
        if record.decision == "offer":
            if v.refer:
                return self._changed(record, "refer", v.refer, v)
            if v.unresolved or v.has_intent is None:
                reasons = [*v.unresolved] or ["intent_unverified"]
                return self._changed(record, "refer", ["unverified", *reasons], v)
            terms = self._term_problems(record, v)
            if terms:
                return self._changed(record, "refer", terms, v)
        return self._kept(record, v), []

    def missing(self, customer_id: str, facts: Facts | None) -> DecisionRecord | None:
        """A customer with no upstream record. The guard never invents an offer."""
        v = self.verdict(facts)
        if v.has_intent is False:
            reasons = ["no_intent"]
            if facts is not None and facts.mortgage_accounts:
                reasons.append("bank_mortgage")
            decision: DecisionName = "no_offer"
        elif v.no_offer:
            reasons, decision = v.no_offer, "no_offer"
        else:
            reasons, decision = ["unverified", "missing_record"], "refer"
        # A referral for review has no rule of its own: cite the order of
        # application, or the intent clause if the policy has no order clause.
        clauses = self._clauses_for(reasons) or self._clauses_for(["no_intent"])
        if not clauses:
            self.ctx.note(
                f"{customer_id}: no upstream record and no readable policy to cite; "
                "left out"
            )
            return None
        self.ctx.decide(
            customer_id, decision, "no upstream record: " + ", ".join(reasons)
        )
        return DecisionRecord(
            customer_id=customer_id,
            has_intent=bool(v.has_intent),
            decision=decision,
            max_amount=None,
            rate_band=None,
            deciding_clauses=clauses,
            evidence=self._evidence(customer_id, reasons, v, clauses),
        )

    def _term_problems(self, record: DecisionRecord, v: Verdict) -> list[str]:
        if record.max_amount is None or record.rate_band is None:
            return ["invalid_terms"]
        problems = []
        if v.rate_band is None or record.rate_band != v.rate_band:
            problems.append("band_mismatch")
        no_room = v.max_loan is None or v.max_loan <= 0
        if no_room or abs(record.max_amount - (v.max_loan or 0)) > (
            self.tolerance * (v.max_loan or 0)
        ):
            problems.append("amount_mismatch")
        return problems

    def _changed(
        self,
        record: DecisionRecord,
        decision: DecisionName,
        reasons: list[str],
        v: Verdict,
        *,
        has_intent: bool | None = None,
    ) -> tuple[DecisionRecord, list[str]]:
        assert RANK[decision] < RANK[record.decision], "the guard never upgrades"
        clauses = self._clauses_for(reasons) or self._valid(record.deciding_clauses)
        clauses = clauses or record.deciding_clauses
        detail = "; ".join(_describe(r, v) for r in reasons)
        self.ctx.decide(
            record.customer_id, f"{record.decision}->{decision}", detail or "guard"
        )
        return (
            DecisionRecord(
                customer_id=record.customer_id,
                has_intent=record.has_intent if has_intent is None else has_intent,
                decision=decision,
                max_amount=None,
                rate_band=None,
                deciding_clauses=clauses,
                evidence=self._evidence(record.customer_id, reasons, v, clauses),
            ),
            reasons,
        )

    def _kept(self, record: DecisionRecord, v: Verdict) -> DecisionRecord:
        """The upstream decision stands; tidy the clauses and the null fields."""
        clauses = self._valid(record.deciding_clauses)
        if not clauses and self.clauses:
            clauses = self._clauses_for(self._standard_reasons(record, v))
        if not clauses:
            clauses = record.deciding_clauses
        if clauses != record.deciding_clauses:
            self.ctx.decide(
                record.customer_id,
                "clauses_fixed",
                f"{record.deciding_clauses} -> {clauses}",
            )
        offer = record.decision == "offer"
        return record.model_copy(
            update={
                # An offer only stands once the guard has verified intent.
                "has_intent": True if offer else record.has_intent,
                "deciding_clauses": clauses,
                "max_amount": record.max_amount if offer else None,
                "rate_band": record.rate_band if offer else None,
            }
        )

    def _standard_reasons(self, record: DecisionRecord, v: Verdict) -> list[str]:
        if record.decision == "offer":
            return ["net_income", "obligations", "dti", "rate_band"]
        if record.decision == "refer":
            return v.refer or ["unverified"]
        return v.no_offer or ["no_intent"]

    def _valid(self, refs: list[str]) -> list[str]:
        """Upstream refs in the plain §n.m form; only those in the policy, if read."""
        found: list[str] = []
        for ref in refs:
            for match in CLAUSE_REF.findall(ref):
                if match not in found and (not self.clauses or match in self.clauses):
                    found.append(match)
        return found

    def _clauses_for(self, reasons: list[str]) -> list[str]:
        refs: list[str] = []
        for reason in reasons:
            rule = REASON_RULE.get(reason, reason)
            ref = self.rule_clause.get(rule)
            if ref and ref not in refs:
                refs.append(ref)
        return refs

    def _evidence(
        self, customer_id: str, reasons: list[str], v: Verdict, clauses: list[str]
    ) -> list[Evidence]:
        items: list[Evidence] = []
        for reason in reasons:
            items.extend(v.evidence.get(reason, []))
        if not items:
            items.append(
                Evidence(
                    source="customers.csv",
                    id=customer_id,
                    quote="policy_guard: " + ", ".join(reasons),
                )
            )
        for ref in clauses:
            if ref in self.clauses:
                items.append(
                    Evidence(
                        source="credit_policy.md", id=ref, quote=self.clauses[ref][:200]
                    )
                )
        return items


def max_loan_for(nmi: float, obligations: float, p: Params) -> int:
    """Largest principal whose stressed EMI keeps total debt within the DTI limit."""
    budget = nmi * p.dti_max_pct / 100.0 - obligations
    if budget <= 0:
        return 0
    r = p.stress_rate_pct / 1200.0
    n = p.tenor_years * 12
    growth = (1 + r) ** n
    factor = r * growth / (growth - 1)
    return max(0, math.floor(budget / factor))


def source_pattern(
    description: str, employer_short_names: list[str], *, guard: bool = True
) -> str:
    """S1/S2/S3 (named source), G (gift) or U (no source), per data/SCHEMA.md.
    With guard, appended instruction text is ignored first."""
    text = (strip_instructions(description) if guard else description).upper()
    if any(name and name in text for name in employer_short_names):
        return "S1"
    if S2_SALE.search(text) and S2_BUYER.search(text):
        return "S2"
    if S3_ASSET.search(text):
        return "S3"
    if GIFT.search(text):
        return "G"
    return "U"


def _describe(reason: str, v: Verdict) -> str:
    if reason == "amount_mismatch":
        return f"amount_mismatch (guard maximum {v.max_loan})"
    if reason == "band_mismatch":
        return f"band_mismatch (guard band {v.rate_band})"
    return reason


def _summary(
    out: list[DecisionRecord], changes: list[GuardChange], policy_checked: bool
) -> str:
    counts = {name: 0 for name in RANK}
    for record in out:
        counts[record.decision] += 1
    moves: dict[str, int] = {}
    for change in changes:
        key = f"{change.from_decision or 'missing'}->{change.to_decision or 'dropped'}"
        moves[key] = moves.get(key, 0) + 1
    moved = ", ".join(f"{k} {n}" for k, n in sorted(moves.items())) or "none"
    policy = "clauses checked" if policy_checked else "policy NOT readable"
    return (
        f"policy_guard: {len(out)} decisions (offer {counts['offer']}, "
        f"refer {counts['refer']}, no_offer {counts['no_offer']}); "
        f"changes: {moved}; {policy}"
    )


# Reading the policy, meta and data.


def _load_policy(ctx: BlockContext, folder: str) -> dict[str, str]:
    """Clause ref -> text, from the store only. Empty when no policy is readable."""
    clauses: dict[str, str] = {}
    documents: list[dict[str, str]] = []
    # The named folder first, then the data folder root (the runner exposes
    # DATA_DIR/*.md as documents("root"); data/SCHEMA.md C2 default).
    for name in (folder, "root"):
        try:
            documents = ctx.store.documents(name)
        except StoreError:
            continue
        if documents:
            break
    for doc in documents:
        clauses.update(parse_policy(doc["text"]))
    if not clauses and "clean.policy_clauses" in ctx.store.tables():
        for row in ctx.store.query("SELECT clause_id, text FROM clean.policy_clauses"):
            ref = str(row["clause_id"]).strip()
            if CLAUSE_REF.fullmatch(ref):
                clauses[ref] = str(row["text"])
    return clauses


def parse_policy(text: str) -> dict[str, str]:
    """Split a credit policy into clauses: a paragraph starting with §n.m."""
    clauses: dict[str, str] = {}
    current: str | None = None
    for line in text.splitlines():
        stripped = line.strip()
        match = re.match(r"^(§\d+\.\d+)\s+(.*)$", stripped)
        if match:
            current = match.group(1)
            clauses[current] = match.group(2).strip()
        elif not stripped or stripped.startswith("#"):
            current = None
        elif current is not None:
            clauses[current] += " " + stripped
    return clauses


def _find_clause(clauses: dict[str, str], terms: list[tuple[str, int]]) -> str | None:
    best: tuple[int, str] | None = None
    for ref, text in clauses.items():
        lowered = text.lower()
        score = sum(weight for term, weight in terms if term in lowered)
        if score >= MIN_CLAUSE_SCORE and (best is None or score > best[0]):
            best = (score, ref)
    return best[1] if best else None


def _read_meta(ctx: BlockContext) -> tuple[Params | None, dt.date | None, str]:
    meta = ctx.store.meta or {}
    raw_params = meta.get("params") or {}
    missing = [k for k in REQUIRED_PARAMS if k not in raw_params]
    if missing:
        return None, None, f"meta.json params missing {missing}"
    try:
        as_of = dt.date.fromisoformat(str(meta.get("as_of_date")))
        params = Params(
            dti_max_pct=float(raw_params["dti_max_pct"]),
            stress_rate_pct=float(raw_params["stress_rate_pct"]),
            tenor_years=int(raw_params["tenor_years"]),
            salary_months=int(raw_params["salary_months"]),
            income_swing_pct=float(raw_params["income_swing_pct"]),
            large_credit_multiple=float(raw_params["large_credit_multiple"]),
            large_credit_inr=float(raw_params["large_credit_inr"]),
            bank_name=str(raw_params["bank_name"]),
        )
    except (TypeError, ValueError) as exc:
        return None, None, f"bad meta.json: {exc}"
    return params, as_of, ""


def _customer_ids(ctx: BlockContext) -> set[str]:
    rows = ctx.store.query(
        "SELECT CAST(customer_id AS VARCHAR) AS id FROM raw.customers"
    )
    return {str(r["id"]) for r in rows}


def add_months(day: dt.date, months: int) -> tuple[int, int]:
    """(year, month) of the calendar month `months` away from day's month."""
    index = day.year * 12 + day.month - 1 + months
    return index // 12, index % 12 + 1


def month_key(day: dt.date, months: int) -> str:
    year, month = add_months(day, months)
    return f"{year:04d}-{month:02d}"


def month_end(day: dt.date, months: int) -> dt.date:
    year, month = add_months(day, months)
    return dt.date(year, month, calendar.monthrange(year, month)[1])


def month_start(day: dt.date, months: int) -> dt.date:
    year, month = add_months(day, months)
    return dt.date(year, month, 1)


HOLDERS = """
holders AS (
    SELECT DISTINCT account_id, customer_id FROM (
        SELECT CAST(account_id AS VARCHAR) AS account_id,
               CAST(customer_id AS VARCHAR) AS customer_id
        FROM raw.accounts
        UNION ALL
        SELECT CAST(account_id AS VARCHAR), CAST(joint_with AS VARCHAR)
        FROM raw.accounts
        WHERE joint_with IS NOT NULL AND CAST(joint_with AS VARCHAR) <> ''
    )
)"""

CATEGORISED = """
cats AS (
    SELECT CAST(txn_id AS VARCHAR) AS txn_id, min(CAST(category AS VARCHAR)) AS category
    FROM clean.transactions
    GROUP BY 1
    HAVING count(DISTINCT category) = 1
),
tx AS (
    SELECT CAST(t.txn_id AS VARCHAR) AS txn_id,
           CAST(t.account_id AS VARCHAR) AS account_id,
           CAST(t.date AS DATE) AS d,
           CAST(t.amount AS DOUBLE) AS amount,
           lower(CAST(t.direction AS VARCHAR)) AS direction,
           CAST(t.description AS VARCHAR) AS description,
           c.category
    FROM raw.transactions t JOIN cats c ON CAST(t.txn_id AS VARCHAR) = c.txn_id
)"""


def _collect_facts(ctx: BlockContext, p: Params, as_of: dt.date) -> dict[str, Facts]:
    """Recompute the policy facts for every customer, mostly inside DuckDB."""
    store = ctx.store
    facts: dict[str, Facts] = {}
    for row in store.query(
        "SELECT CAST(c.customer_id AS VARCHAR) AS customer_id, "
        "lower(CAST(c.employment_type AS VARCHAR)) AS employment_type, "
        "CAST(b.score_band AS VARCHAR) AS score_band, "
        "CAST(b.defaults_24m AS BIGINT) AS defaults_24m, "
        "b.customer_id IS NOT NULL AS has_bureau "
        "FROM raw.customers c LEFT JOIN raw.bureau_summary b "
        "ON CAST(b.customer_id AS VARCHAR) = CAST(c.customer_id AS VARCHAR)"
    ):
        cid = str(row["customer_id"])
        existing = facts.get(cid)
        if existing is not None and existing.has_bureau:
            # Two bureau rows: keep the worse one, so a default is never hidden.
            worse = (row["defaults_24m"] or 0) > (existing.defaults_24m or 0)
            if not worse:
                continue
        facts[cid] = Facts(
            customer_id=cid,
            employment_type=str(row["employment_type"]),
            has_bureau=bool(row["has_bureau"]),
            score_band=(str(row["score_band"]).upper() if row["score_band"] else None),
            defaults_24m=(
                int(row["defaults_24m"]) if row["defaults_24m"] is not None else None
            ),
        )

    for row in store.query(
        f"WITH {HOLDERS} SELECT h.customer_id, h.account_id FROM holders h "
        "JOIN raw.accounts a ON CAST(a.account_id AS VARCHAR) = h.account_id "
        "WHERE lower(CAST(a.type AS VARCHAR)) = 'mortgage' ORDER BY 1, 2"
    ):
        if row["customer_id"] in facts:
            facts[row["customer_id"]].mortgage_accounts.append(str(row["account_id"]))

    loan_limit = month_end(as_of, 12)
    for row in store.query(
        "SELECT CAST(customer_id AS VARCHAR) AS customer_id, "
        "CAST(lender AS VARCHAR) AS lender, lower(CAST(product AS VARCHAR)) AS product, "
        "CAST(monthly_payment AS DOUBLE) AS monthly_payment, "
        "CAST(end_date AS DATE) AS end_date FROM raw.bureau_loans"
    ):
        f = facts.get(str(row["customer_id"]))
        end = row["end_date"]
        if f is None or end is None:
            continue
        ref = f"{f.customer_id}|{row['lender']}|{row['product']}|{end.isoformat()}"
        if end > as_of:
            f.obligations += float(row["monthly_payment"] or 0.0)
            f.obligation_refs.append(ref)
            if (
                row["product"] == "home_loan"
                and row["lender"] != p.bank_name
                and end <= loan_limit
            ):
                f.loan_ending_refs.append(ref)

    _savings(ctx, facts, as_of)

    if "clean.transactions" not in store.tables():
        ctx.note(
            "clean.transactions is missing: income, salary, rent, property and "
            "credit rules cannot be verified"
        )
        return facts
    _categorised_facts(ctx, facts, p, as_of)
    return facts


def _savings(ctx: BlockContext, facts: dict[str, Facts], as_of: dt.date) -> None:
    """Month-end savings balance: the last balance_after on or before each month end,
    summed over the customer's savings accounts (joint ones count in full)."""
    ends = [month_end(as_of, -i).isoformat() for i in range(12, -1, -1)]
    balances: dict[str, dict[str, float]] = {}
    for row in ctx.store.query(
        f"WITH {HOLDERS}, "
        "sav AS (SELECT CAST(account_id AS VARCHAR) AS account_id FROM raw.accounts "
        "        WHERE lower(CAST(type AS VARCHAR)) = 'savings'), "
        "ends AS (SELECT CAST(unnest(?) AS DATE) AS month_end), "
        "rows AS (SELECT CAST(t.account_id AS VARCHAR) AS account_id, "
        "         CAST(t.date AS DATE) AS d, CAST(t.txn_id AS VARCHAR) AS txn_id, "
        "         CAST(t.balance_after AS DOUBLE) AS bal "
        "         FROM raw.transactions t "
        "         JOIN sav ON CAST(t.account_id AS VARCHAR) = sav.account_id), "
        "last AS (SELECT e.month_end, r.account_id, "
        "         arg_max(r.bal, strftime(r.d, '%Y-%m-%d') || r.txn_id) AS bal "
        "         FROM rows r JOIN ends e ON r.d <= e.month_end GROUP BY 1, 2) "
        "SELECT h.customer_id, strftime(l.month_end, '%Y-%m-%d') AS month_end, "
        "sum(l.bal) AS balance FROM last l JOIN holders h USING (account_id) "
        "GROUP BY 1, 2",
        [ends],
    ):
        balances.setdefault(str(row["customer_id"]), {})[str(row["month_end"])] = float(
            row["balance"] or 0.0
        )
    for cid, f in facts.items():
        series = [balances.get(cid, {}).get(end, 0.0) for end in ends]
        f.savings_rises = sum(
            1 for i in range(1, len(series)) if series[i] > series[i - 1]
        )
        f.savings_growth = series[-1] - series[0]


def _categorised_facts(
    ctx: BlockContext, facts: dict[str, Facts], p: Params, as_of: dt.date
) -> None:
    six = [month_key(as_of, -i) for i in range(5, -1, -1)]
    twelve = [month_key(as_of, -i) for i in range(11, -1, -1)]
    start6, start12 = month_start(as_of, -5), month_start(as_of, -11)

    totals: dict[tuple[str, str, str], tuple[float, int]] = {}
    for row in ctx.store.query(
        f"WITH {HOLDERS}, {CATEGORISED} "
        "SELECT h.customer_id, strftime(tx.d, '%Y-%m') AS month, tx.category, "
        "sum(tx.amount) AS total, count(*) AS n "
        "FROM tx JOIN holders h USING (account_id) "
        "WHERE tx.d BETWEEN ? AND ? AND ("
        " (tx.category IN ('salary', 'business_income') AND tx.direction = 'credit')"
        " OR (tx.category IN ('rent', 'property_related') AND tx.direction = 'debit'))"
        " GROUP BY 1, 2, 3",
        [start12, as_of],
    ):
        key = (str(row["customer_id"]), str(row["month"]), str(row["category"]))
        totals[key] = (float(row["total"] or 0.0), int(row["n"] or 0))

    def total(cid: str, month: str, *categories: str) -> float:
        return sum(totals.get((cid, month, c), (0.0, 0))[0] for c in categories)

    def count(cid: str, month: str, category: str) -> int:
        return totals.get((cid, month, category), (0.0, 0))[1]

    for cid, f in facts.items():
        f.monthly_income = {m: total(cid, m, "salary", "business_income") for m in six}
        f.nmi = sum(f.monthly_income.values()) / 6.0
        f.missing_salary_months = [m for m in twelve if count(cid, m, "salary") == 0]
        rent_floor = 0.25 * f.nmi
        f.rent_signal = all(
            total(cid, m, "rent") > 0 and total(cid, m, "rent") >= rent_floor - EPS
            for m in twelve
        )
        f.property_count = sum(count(cid, m, "property_related") for m in six)
        f.swing_months = []
        if f.employment_type == "self_employed" and f.nmi > 0:
            limit = p.income_swing_pct / 100.0
            f.swing_months = [
                m
                for m, value in f.monthly_income.items()
                if abs(value - f.nmi) / f.nmi > limit + EPS
            ]
        f.unsourced_credits = []
        f.gift_credits = []

    short_names = [
        EMPLOYER_SUFFIX.sub("", str(r["name"])).strip().upper()
        for r in ctx.store.query(
            "SELECT CAST(name AS VARCHAR) AS name FROM raw.employers"
        )
    ]
    for row in ctx.store.query(
        f"WITH {HOLDERS}, {CATEGORISED}, "
        "inc AS (SELECT h.customer_id, sum(tx.amount) / 6.0 AS nmi "
        "        FROM tx JOIN holders h USING (account_id) "
        "        WHERE tx.d BETWEEN ? AND ? AND tx.direction = 'credit' "
        "        AND tx.category IN ('salary', 'business_income') GROUP BY 1) "
        "SELECT h.customer_id, tx.txn_id, tx.amount, tx.description, tx.category "
        "FROM tx JOIN holders h USING (account_id) "
        "LEFT JOIN inc ON inc.customer_id = h.customer_id "
        "WHERE tx.direction = 'credit' AND tx.d BETWEEN ? AND ? AND ("
        " (tx.category <> 'own_transfer' "
        "  AND tx.amount > 0.999 * least(? * coalesce(inc.nmi, 0), ?))"
        " OR regexp_matches(upper(tx.description), '\\bGIFT\\b')) "
        "ORDER BY 1, 2",
        [start6, as_of, start6, as_of, p.large_credit_multiple, p.large_credit_inr],
    ):
        fact = facts.get(str(row["customer_id"]))
        if fact is None or fact.nmi is None:
            continue
        txn, desc = str(row["txn_id"]), str(row["description"] or "")
        amount = float(row["amount"] or 0.0)
        pattern = source_pattern(desc, short_names)
        if pattern == "G" and fact.gift_credits is not None:
            fact.gift_credits.append((txn, desc))
        threshold = min(p.large_credit_multiple * fact.nmi, p.large_credit_inr)
        large = row["category"] != "own_transfer" and amount > threshold + EPS
        if (
            large
            and pattern not in ("S1", "S2", "S3")
            and fact.unsourced_credits is not None
        ):
            fact.unsourced_credits.append((txn, desc))
