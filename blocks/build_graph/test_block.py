"""Tests for build_graph covering normal, boundary, invalid-input and failure paths."""

from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal

import pytest

from contract.block import make_context
from contract.graph import Graph
from contract.store import Store

from .block import BuildGraph, BuildGraphInput


def _load_valid_fixture(store: Store) -> None:
    store.load_rows(
        "raw.customers",
        [
            {
                "customer_id": "CU0002",
                "city": "Chennai",
                "employment_type": "self_employed",
                "employer_id": "",
                "months_with_bank": 30,
            },
            {
                "customer_id": "CU0001",
                "city": "Mumbai",
                "employment_type": "salaried",
                "employer_id": "EM001",
                "months_with_bank": 48,
            },
        ],
    )
    store.load_rows(
        "raw.accounts",
        [
            {
                "account_id": "AC00002",
                "customer_id": "CU0001",
                "type": "mortgage",
                "opened_on": "2023-06-15",
                "joint_with": "CU0002",
            },
            {
                "account_id": "AC00001",
                "customer_id": "CU0001",
                "type": "savings",
                "opened_on": "2022-04-01",
                "joint_with": "CU0002",
            },
        ],
    )
    store.load_rows(
        "raw.employers",
        [
            {
                "employer_id": "EM001",
                "name": "Kestrelworks Technologies Pvt Ltd",
                "sector": "it_services",
            }
        ],
    )
    store.load_rows(
        "raw.bureau_loans",
        [
            {
                "customer_id": "CU0001",
                "lender": "Coralstone Housing Finance",
                "product": "home_loan",
                "monthly_payment": 18000.0,
                "end_date": "2025-03-31",
            },
            {
                "customer_id": "CU0002",
                "lender": "Vellora Bank",
                "product": "home_loan",
                "monthly_payment": 28000.0,
                "end_date": "2031-11-30",
            },
        ],
    )


def test_builds_nodes_edges_and_joint_holdings() -> None:
    store = Store()
    _load_valid_fixture(store)
    ctx = make_context(store=store, block_name="build_graph")

    result = BuildGraph().run(BuildGraphInput(), ctx)
    graph_file = result.output.graph
    graph = Graph(graph_file)

    assert len(graph) == 9
    assert graph.node("customer:CU0001")["props"] == {
        "customer_id": "CU0001",
        "employment_type": "salaried",
    }
    assert graph.node("account:AC00001")["props"] == {
        "account_id": "AC00001",
        "type": "savings",
        "opened_on": "2022-04-01",
    }
    assert graph.node("employer:EM001")["props"] == {
        "employer_id": "EM001",
        "name": "Kestrelworks Technologies Pvt Ltd",
        "sector": "it_services",
    }
    # Ended loans stay in the graph.
    assert graph.node("loan:CU0001:0")["props"] == {
        "product": "home_loan",
        "monthly_payment": 18000.0,
        "end_date": "2025-03-31",
    }

    # Both primary and joint holders see the savings and mortgage accounts.
    cu1_accounts = {
        n["id"]: n["props"]["type"]
        for n in graph.neighbors("customer:CU0001", edge_type="holds", direction="out")
    }
    cu2_accounts = {
        n["id"]: n["props"]["type"]
        for n in graph.neighbors("customer:CU0002", edge_type="holds", direction="out")
    }
    assert cu1_accounts == {"account:AC00001": "savings", "account:AC00002": "mortgage"}
    assert cu2_accounts == {"account:AC00001": "savings", "account:AC00002": "mortgage"}

    holders = {
        n["id"]
        for n in graph.neighbors("account:AC00002", edge_type="holds", direction="in")
    }
    assert holders == {"customer:CU0001", "customer:CU0002"}

    # Salaried customer has employed_by; self-employed customer does not.
    assert [
        n["id"]
        for n in graph.neighbors(
            "customer:CU0001", edge_type="employed_by", direction="out"
        )
    ] == ["employer:EM001"]
    assert (
        graph.neighbors("customer:CU0002", edge_type="employed_by", direction="out")
        == []
    )

    # Loan -> lender edges exist.
    assert [
        n["id"]
        for n in graph.neighbors("loan:CU0001:0", edge_type="lent_by", direction="out")
    ] == ["lender:Coralstone Housing Finance"]
    assert len(graph.as_tools()) == 3


def test_deterministic_loan_ordinals_and_identical_rows() -> None:
    loans_a = [
        {
            "customer_id": "CU0001",
            "lender": "Quillon Credit",
            "product": "personal_loan",
            "monthly_payment": 5000.0,
            "end_date": "2028-01-31",
        },
        {
            "customer_id": "CU0001",
            "lender": "Amberleaf Auto Finance",
            "product": "auto_loan",
            "monthly_payment": 9000.0,
            "end_date": "2027-06-30",
        },
        {
            "customer_id": "CU0001",
            "lender": "Amberleaf Auto Finance",
            "product": "auto_loan",
            "monthly_payment": 9000.0,
            "end_date": "2027-06-30",
        },
        {
            "customer_id": "CU0001",
            "lender": "Amberleaf Auto Finance",
            "product": "auto_loan",
            "monthly_payment": 7500.0,
            "end_date": "2027-06-30",
        },
    ]

    def run_with_loans(rows: list[dict[str, object]]) -> str:
        store = Store()
        store.load_rows(
            "raw.customers",
            [
                {
                    "customer_id": "CU0001",
                    "employment_type": "salaried",
                    "employer_id": "",
                }
            ],
        )
        store.load_rows(
            "raw.accounts",
            [
                {
                    "account_id": "AC00001",
                    "customer_id": "CU0001",
                    "type": "savings",
                    "opened_on": "2022-01-01",
                    "joint_with": "",
                }
            ],
        )
        store.load_rows(
            "raw.employers",
            [{"employer_id": "EM001", "name": "Test Co", "sector": "it_services"}],
        )
        store.load_rows("raw.bureau_loans", rows)
        ctx = make_context(store=store, block_name="build_graph")
        return BuildGraph().run(BuildGraphInput(), ctx).output.graph.model_dump_json()

    out_a = run_with_loans(loans_a)
    out_b = run_with_loans(list(reversed(loans_a)))
    assert out_a == out_b

    parsed = json.loads(out_a)
    loan_nodes = [n for n in parsed["nodes"] if n["type"] == "loan"]
    assert [n["id"] for n in loan_nodes] == [
        "loan:CU0001:0",
        "loan:CU0001:1",
        "loan:CU0001:2",
        "loan:CU0001:3",
    ]
    assert loan_nodes[0]["props"]["monthly_payment"] == 7500.0
    assert loan_nodes[1]["props"]["monthly_payment"] == 9000.0
    assert loan_nodes[2]["props"]["monthly_payment"] == 9000.0
    assert loan_nodes[3]["props"]["monthly_payment"] == 5000.0


def test_excludes_city_extra_columns_and_inferred_joint_loans() -> None:
    store = Store()
    _load_valid_fixture(store)
    ctx = make_context(store=store, block_name="build_graph")

    result = BuildGraph().run(BuildGraphInput(), ctx)
    graph_file = result.output.graph
    graph = Graph(graph_file)

    for node in graph_file.nodes:
        assert "city" not in node.props
        assert "months_with_bank" not in node.props
        assert "tags" not in node.props

    # CU0001 has only their own loan; CU0002's loan is not inferred onto CU0001.
    cu1_loans = graph.neighbors(
        "customer:CU0001", edge_type="has_loan", direction="out"
    )
    assert [n["id"] for n in cu1_loans] == ["loan:CU0001:0"]


def test_handles_date_and_decimal_types_from_store() -> None:
    store = Store()
    store.load_rows(
        "raw.customers",
        [{"customer_id": "CU0001", "employment_type": "salaried", "employer_id": None}],
    )
    store.load_rows(
        "raw.accounts",
        [
            {
                "account_id": "AC00001",
                "customer_id": "CU0001",
                "type": "savings",
                "opened_on": dt.date(2022, 4, 1),
                "joint_with": None,
            }
        ],
    )
    store.load_rows(
        "raw.employers",
        [{"employer_id": "EM001", "name": "Test Ltd", "sector": "retail"}],
    )
    store.load_rows(
        "raw.bureau_loans",
        [
            {
                "customer_id": "CU0001",
                "lender": "Quillon Credit",
                "product": "personal_loan",
                "monthly_payment": Decimal("12345.50"),
                "end_date": dt.date(2027, 3, 31),
            }
        ],
    )
    ctx = make_context(store=store, block_name="build_graph")
    result = BuildGraph().run(BuildGraphInput(), ctx)

    dumped = json.loads(result.output.graph.model_dump_json())
    by_id = {n["id"]: n for n in dumped["nodes"]}
    assert by_id["account:AC00001"]["props"]["opened_on"] == "2022-04-01"
    assert by_id["loan:CU0001:0"]["props"]["end_date"] == "2027-03-31"
    assert by_id["loan:CU0001:0"]["props"]["monthly_payment"] == 12345.5


def test_unresolved_references_and_duplicate_joint_are_reported_not_invented() -> None:
    store = Store()
    store.load_rows(
        "raw.customers",
        [
            {
                "customer_id": "CU0001",
                "employment_type": "salaried",
                "employer_id": "EM999",
            }
        ],
    )
    store.load_rows(
        "raw.accounts",
        [
            {
                "account_id": "AC00001",
                "customer_id": "CU0001",
                "type": "savings",
                "opened_on": "2022-04-01",
                "joint_with": "CU9999",
            },
            {
                "account_id": "AC00002",
                "customer_id": "CU0001",
                "type": "current",
                "opened_on": "2022-05-01",
                "joint_with": "CU0001",
            },
        ],
    )
    store.load_rows(
        "raw.employers",
        [{"employer_id": "EM001", "name": "Valid Co", "sector": "retail"}],
    )
    store.load_rows(
        "raw.bureau_loans",
        [
            {
                "customer_id": "CU8888",
                "lender": "Quillon Credit",
                "product": "card",
                "monthly_payment": 2000.0,
                "end_date": "2029-12-31",
            }
        ],
    )
    ctx = make_context(store=store, block_name="build_graph")
    result = BuildGraph().run(BuildGraphInput(), ctx)
    graph = Graph(result.output.graph)

    # No unknown employer or customer nodes were fabricated.
    assert "employer:EM999" not in {n.id for n in result.output.graph.nodes}
    assert "customer:CU9999" not in {n.id for n in result.output.graph.nodes}
    assert "customer:CU8888" not in {n.id for n in result.output.graph.nodes}
    # No duplicate holds edge on AC00002.
    assert (
        len(graph.neighbors("account:AC00002", edge_type="holds", direction="in")) == 1
    )
    decisions = {d.decision for d in result.record.decisions}
    assert decisions == {
        "unresolved_employer",
        "unresolved_joint_holder",
        "duplicate_joint_holder",
        "unresolved_customer",
    }


def test_fails_on_missing_table_or_duplicate_ids() -> None:
    empty_store = Store()
    with pytest.raises(ValueError, match="missing required raw tables"):
        BuildGraph().run(
            BuildGraphInput(), make_context(store=empty_store, block_name="build_graph")
        )

    dup_store = Store()
    dup_store.load_rows(
        "raw.customers",
        [
            {"customer_id": "CU0001", "employment_type": "salaried", "employer_id": ""},
            {"customer_id": "CU0001", "employment_type": "salaried", "employer_id": ""},
        ],
    )
    dup_store.load_rows(
        "raw.accounts",
        [
            {
                "account_id": "AC00001",
                "customer_id": "CU0001",
                "type": "savings",
                "opened_on": "2022-04-01",
                "joint_with": "",
            }
        ],
    )
    dup_store.load_rows(
        "raw.employers",
        [{"employer_id": "EM001", "name": "Valid Co", "sector": "retail"}],
    )
    dup_store.load_rows(
        "raw.bureau_loans",
        [
            {
                "customer_id": "CU0001",
                "lender": "Quillon Credit",
                "product": "card",
                "monthly_payment": 1000.0,
                "end_date": "2029-12-31",
            }
        ],
    )
    with pytest.raises(ValueError, match="duplicate graph node id"):
        BuildGraph().run(
            BuildGraphInput(), make_context(store=dup_store, block_name="build_graph")
        )
