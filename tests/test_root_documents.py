"""The runner exposes DATA_DIR/*.md at the folder root as documents("root").

Statement 2 puts the credit policy at DATA_DIR/credit_policy.md (data/SCHEMA.md
C2 default), which Store.load_dir() does not read as a document. The runner
makes it readable through the store without changing contract/ and without
re-opening file access to SQL.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from contract.store import Store
from usecase.run import _load_root_documents


def test_root_markdown_becomes_documents_root(tmp_path: Path) -> None:
    (tmp_path / "customers.csv").write_text("customer_id\nCU0001\n", encoding="utf-8")
    (tmp_path / "credit_policy.md").write_text(
        "# Home loan credit policy\n\n§1.1 Text.\n", encoding="utf-8"
    )
    (tmp_path / "_key").mkdir()
    (tmp_path / "_key" / "secret.md").write_text("never", encoding="utf-8")
    store = Store()
    assert store.load_dir(tmp_path) == ["raw.customers"]
    assert _load_root_documents(store, tmp_path) == ["documents:root"]
    docs = store.documents("root")
    assert [(d["id"], d["path"]) for d in docs] == [
        ("credit_policy", "root/credit_policy.md")
    ]
    assert "§1.1" in docs[0]["text"]
    with pytest.raises(Exception, match="(?i)permission|disabled"):
        store.query(f"SELECT * FROM read_csv_auto('{tmp_path}/customers.csv')")


def test_no_root_markdown_adds_nothing(tmp_path: Path) -> None:
    (tmp_path / "customers.csv").write_text("customer_id\nCU0001\n", encoding="utf-8")
    store = Store()
    store.load_dir(tmp_path)
    assert _load_root_documents(store, tmp_path) == []
