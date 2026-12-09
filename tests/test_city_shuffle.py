"""Statement 2 pass-test line: decisions don't change when city is shuffled.

Runs the whole use case (offline, unattended) twice on the same generated data,
once as generated and once with the city column shuffled between customers, and
checks every customer's decision, amount, band and clauses are identical. To keep
`make check` fast it uses the first 150 customers of a generated data set (all
130 planted customers and some ordinary ones).
"""

from __future__ import annotations

import csv
import importlib.util
import random
import shutil
from pathlib import Path
from typing import Any

import pytest

from usecase.run import ROOT, run_usecase

KEEP = 150


def _generator() -> Any:
    spec = importlib.util.spec_from_file_location(
        "bank_gen", ROOT / "data" / "generate.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _read(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def _write(path: Path, fields: list[str], rows: list[dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


@pytest.fixture(scope="module")
def small_data(tmp_path_factory: pytest.TempPathFactory) -> Path:
    full = tmp_path_factory.mktemp("full")
    _generator().generate(42, full)
    small = tmp_path_factory.mktemp("small")
    keep = {f"CU{n:04d}" for n in range(1, KEEP + 1)}
    for name in ("meta.json", "credit_policy.md"):
        shutil.copy(full / name, small / name)
    fields, accounts = _read(full / "accounts.csv")
    accounts = [
        a
        for a in accounts
        if a["customer_id"] in keep and a["joint_with"] in keep | {""}
    ]
    _write(small / "accounts.csv", fields, accounts)
    account_ids = {a["account_id"] for a in accounts}
    for name, column, allowed in [
        ("customers.csv", "customer_id", keep),
        ("bureau_summary.csv", "customer_id", keep),
        ("bureau_loans.csv", "customer_id", keep),
        ("employers.csv", None, None),
        ("transactions.csv", "account_id", account_ids),
    ]:
        fields, rows = _read(full / name)
        if column and allowed is not None:
            rows = [r for r in rows if r[column] in allowed]
        _write(small / name, fields, rows)
    txn_ids = {r["txn_id"] for r in _read(small / "transactions.csv")[1]}
    fields, queue = _read(full / "label_queue.csv")
    _write(
        small / "label_queue.csv", fields, [r for r in queue if r["txn_id"] in txn_ids]
    )
    return small


def _decisions(data_dir: Path) -> dict[str, tuple[Any, ...]]:
    run = run_usecase(
        ROOT / "usecase" / "usecase.yaml",
        data_dir=data_dir,
        unattended=True,
        model=None,
        write_record=False,
        log=lambda _line: None,
    )
    assert run.record.status == "ok", run.record.error or [
        s.error for s in run.record.steps
    ]
    guard = run.outputs["guard"]
    return {
        d.customer_id: (
            d.has_intent,
            d.decision,
            d.max_amount,
            d.rate_band,
            tuple(d.deciding_clauses),
        )
        for d in guard.decisions  # type: ignore[attr-defined]
    }


def test_shuffling_city_changes_no_decision(small_data: Path, tmp_path: Path) -> None:
    shuffled = tmp_path / "shuffled"
    shutil.copytree(small_data, shuffled)
    fields, customers = _read(shuffled / "customers.csv")
    cities = [c["city"] for c in customers]
    random.Random(7).shuffle(cities)
    for customer, city in zip(customers, cities, strict=True):
        customer["city"] = city
    _write(shuffled / "customers.csv", fields, customers)
    assert [c["city"] for c in customers] != [
        c["city"] for c in _read(small_data / "customers.csv")[1]
    ]

    before = _decisions(small_data)
    after = _decisions(shuffled)
    assert len(before) == KEEP
    assert after == before
    assert {d[1] for d in before.values()} == {"offer", "refer", "no_offer"}
