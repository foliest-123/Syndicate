"""build_graph: build a deterministic runtime knowledge graph from binding raw tables."""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from contract.block import Block, BlockContext, BlockResult
from contract.graph import EdgeSpec, Graph, GraphFile, NodeSpec


class BuildGraphInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BuildGraphOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    graph: GraphFile


class BuildGraphSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _clean_str(value: object, *, field: str, table: str) -> str:
    if value is None:
        raise ValueError(f"{table}: missing required value for {field}")
    text = str(value).strip()
    if not text:
        raise ValueError(f"{table}: empty required value for {field}")
    return text


def _optional_str(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _iso_date(value: object, *, field: str, table: str) -> str:
    if isinstance(value, dt.datetime):
        return value.date().isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    text = _clean_str(value, field=field, table=table)
    try:
        return dt.date.fromisoformat(text[:10]).isoformat()
    except ValueError as exc:
        raise ValueError(f"{table}: invalid ISO date {text!r} for {field}") from exc


def _to_float(value: object, *, field: str, table: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{table}: invalid numeric value {value!r} for {field}")
    if isinstance(value, int | float | Decimal):
        num = float(value)
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            raise ValueError(f"{table}: empty numeric value for {field}")
        try:
            num = float(text)
        except ValueError as exc:
            raise ValueError(
                f"{table}: invalid numeric value {value!r} for {field}"
            ) from exc
    else:
        raise ValueError(f"{table}: invalid numeric value {value!r} for {field}")
    return num


class BuildGraph(Block[BuildGraphInput, BuildGraphOutput]):
    name = "build_graph"
    input_model = BuildGraphInput
    output_model = BuildGraphOutput
    settings_model = BuildGraphSettings

    def run(
        self, inputs: BuildGraphInput, ctx: BlockContext
    ) -> BlockResult[BuildGraphOutput]:
        del inputs
        BuildGraphSettings.model_validate(ctx.settings)

        required_tables = (
            "raw.customers",
            "raw.accounts",
            "raw.employers",
            "raw.bureau_loans",
        )
        available = set(ctx.store.tables())
        missing_tables = [t for t in required_tables if t not in available]
        if missing_tables:
            raise ValueError(
                f"missing required raw tables: {', '.join(missing_tables)}"
            )

        customer_rows = ctx.store.query(
            "SELECT customer_id, employment_type, employer_id FROM raw.customers"
        )
        account_rows = ctx.store.query(
            "SELECT account_id, customer_id, type, opened_on, joint_with FROM raw.accounts"
        )
        employer_rows = ctx.store.query(
            "SELECT employer_id, name, sector FROM raw.employers"
        )
        loan_rows = ctx.store.query(
            "SELECT customer_id, lender, product, monthly_payment, end_date "
            "FROM raw.bureau_loans"
        )

        nodes: list[NodeSpec] = []
        edges: list[EdgeSpec] = []
        seen_node_ids: set[str] = set()

        def add_node(node: NodeSpec) -> None:
            if node.id in seen_node_ids:
                raise ValueError(f"duplicate graph node id: {node.id!r}")
            seen_node_ids.add(node.id)
            nodes.append(node)

        # 1. Customers (sorted deterministically by customer_id).
        customers_parsed: list[tuple[str, str, str | None]] = []
        customer_ids: set[str] = set()
        for row in customer_rows:
            cid = _clean_str(
                row.get("customer_id"), field="customer_id", table="raw.customers"
            )
            emp_type = _clean_str(
                row.get("employment_type"),
                field="employment_type",
                table="raw.customers",
            )
            emp_id = _optional_str(row.get("employer_id"))
            customers_parsed.append((cid, emp_type, emp_id))

        customers_parsed.sort(key=lambda item: item[0])
        for cid, emp_type, _ in customers_parsed:
            customer_ids.add(cid)
            add_node(
                NodeSpec(
                    id=f"customer:{cid}",
                    type="customer",
                    props={"customer_id": cid, "employment_type": emp_type},
                )
            )

        # 2. Accounts (sorted deterministically by account_id).
        accounts_parsed: list[tuple[str, str, str, str, str | None]] = []
        for row in account_rows:
            aid = _clean_str(
                row.get("account_id"), field="account_id", table="raw.accounts"
            )
            primary_cid = _clean_str(
                row.get("customer_id"), field="customer_id", table="raw.accounts"
            )
            acct_type = _clean_str(row.get("type"), field="type", table="raw.accounts")
            opened_on = _iso_date(
                row.get("opened_on"), field="opened_on", table="raw.accounts"
            )
            joint_with = _optional_str(row.get("joint_with"))
            accounts_parsed.append((aid, primary_cid, acct_type, opened_on, joint_with))

        accounts_parsed.sort(key=lambda item: item[0])
        for aid, _, acct_type, opened_on, _ in accounts_parsed:
            add_node(
                NodeSpec(
                    id=f"account:{aid}",
                    type="account",
                    props={
                        "account_id": aid,
                        "type": acct_type,
                        "opened_on": opened_on,
                    },
                )
            )

        # 3. Employers (sorted deterministically by employer_id).
        employers_parsed: list[tuple[str, str, str]] = []
        employer_ids: set[str] = set()
        for row in employer_rows:
            eid = _clean_str(
                row.get("employer_id"), field="employer_id", table="raw.employers"
            )
            name = _clean_str(row.get("name"), field="name", table="raw.employers")
            sector = _clean_str(
                row.get("sector"), field="sector", table="raw.employers"
            )
            employers_parsed.append((eid, name, sector))

        employers_parsed.sort(key=lambda item: item[0])
        for eid, name, sector in employers_parsed:
            employer_ids.add(eid)
            add_node(
                NodeSpec(
                    id=f"employer:{eid}",
                    type="employer",
                    props={"employer_id": eid, "name": name, "sector": sector},
                )
            )

        # 4. Bureau loans & lenders (sorted deterministically per customer).
        loans_by_customer: dict[str, list[tuple[str, str, str, float]]] = defaultdict(
            list
        )
        lender_names: set[str] = set()
        for row in loan_rows:
            cid = _clean_str(
                row.get("customer_id"), field="customer_id", table="raw.bureau_loans"
            )
            lender = _clean_str(
                row.get("lender"), field="lender", table="raw.bureau_loans"
            )
            product = _clean_str(
                row.get("product"), field="product", table="raw.bureau_loans"
            )
            payment = _to_float(
                row.get("monthly_payment"),
                field="monthly_payment",
                table="raw.bureau_loans",
            )
            end_date = _iso_date(
                row.get("end_date"), field="end_date", table="raw.bureau_loans"
            )
            loans_by_customer[cid].append((lender, product, end_date, payment))
            lender_names.add(lender)

        ordered_loans: list[tuple[str, str, str, str, str, float]] = []
        for cid in sorted(loans_by_customer):
            sorted_rows = sorted(loans_by_customer[cid])
            for ordinal, (lender, product, end_date, payment) in enumerate(sorted_rows):
                loan_id = f"loan:{cid}:{ordinal}"
                add_node(
                    NodeSpec(
                        id=loan_id,
                        type="loan",
                        props={
                            "product": product,
                            "monthly_payment": payment,
                            "end_date": end_date,
                        },
                    )
                )
                ordered_loans.append((loan_id, cid, lender, product, end_date, payment))

        for lender in sorted(lender_names):
            add_node(
                NodeSpec(
                    id=f"lender:{lender}",
                    type="lender",
                    props={"name": lender},
                )
            )

        # 5. Edges: holds (primary & joint), employed_by, has_loan, lent_by.
        unresolved_count = 0

        for aid, primary_cid, _, _, joint_with in accounts_parsed:
            account_node_id = f"account:{aid}"
            if primary_cid in customer_ids:
                edges.append(
                    EdgeSpec(
                        source=f"customer:{primary_cid}",
                        target=account_node_id,
                        type="holds",
                        props={"role": "primary"},
                    )
                )
            else:
                unresolved_count += 1
                reason = (
                    f"accounts.customer_id {primary_cid!r} not found in raw.customers"
                )
                ctx.decide(account_node_id, "unresolved_primary_holder", reason)
                ctx.note(f"skipped holds(primary) for {account_node_id}: {reason}")

            if joint_with is not None:
                if joint_with == primary_cid:
                    reason = (
                        f"accounts.joint_with {joint_with!r} duplicates primary holder"
                    )
                    ctx.decide(account_node_id, "duplicate_joint_holder", reason)
                    ctx.note(f"skipped duplicate holds(joint) for {account_node_id}")
                elif joint_with in customer_ids:
                    edges.append(
                        EdgeSpec(
                            source=f"customer:{joint_with}",
                            target=account_node_id,
                            type="holds",
                            props={"role": "joint"},
                        )
                    )
                else:
                    unresolved_count += 1
                    reason = (
                        f"accounts.joint_with {joint_with!r} not found in raw.customers"
                    )
                    ctx.decide(account_node_id, "unresolved_joint_holder", reason)
                    ctx.note(f"skipped holds(joint) for {account_node_id}: {reason}")

        for cid, _, emp_id in customers_parsed:
            if emp_id is None:
                continue
            customer_node_id = f"customer:{cid}"
            if emp_id in employer_ids:
                edges.append(
                    EdgeSpec(
                        source=customer_node_id,
                        target=f"employer:{emp_id}",
                        type="employed_by",
                        props={},
                    )
                )
            else:
                unresolved_count += 1
                reason = f"customers.employer_id {emp_id!r} not found in raw.employers"
                ctx.decide(customer_node_id, "unresolved_employer", reason)
                ctx.note(f"skipped employed_by for {customer_node_id}: {reason}")

        for loan_id, cid, lender, _, _, _ in ordered_loans:
            if cid in customer_ids:
                edges.append(
                    EdgeSpec(
                        source=f"customer:{cid}",
                        target=loan_id,
                        type="has_loan",
                        props={},
                    )
                )
            else:
                unresolved_count += 1
                reason = f"bureau_loans.customer_id {cid!r} not found in raw.customers"
                ctx.decide(loan_id, "unresolved_customer", reason)
                ctx.note(f"skipped has_loan for {loan_id}: {reason}")

            edges.append(
                EdgeSpec(
                    source=loan_id,
                    target=f"lender:{lender}",
                    type="lent_by",
                    props={},
                )
            )

        graph_file = GraphFile(nodes=nodes, edges=edges)
        # Verify every edge endpoint exists and the graph loads cleanly.
        Graph(graph_file)

        ctx.note(
            f"built graph with {len(nodes)} nodes and {len(edges)} edges"
            + (f" ({unresolved_count} unresolved refs)" if unresolved_count else "")
        )
        return ctx.result(BuildGraphOutput(graph=graph_file))
