from __future__ import annotations

from pathlib import Path

from aru.db import AruDatabase, seed_zenstro_defaults
from aru.rag import LocalRAGEngine


def test_db_crud_and_finance_summary(tmp_path: Path) -> None:
    db = AruDatabase(db_path=tmp_path / "test.db")
    seed_zenstro_defaults(db)

    assert any(m["value"] == "ZENSTRO" for m in db.get_memories("identity"))

    cid = db.add_client("Rohan", "AlphaTech", email="rohan@alphatech.in", industry="SaaS")
    assert cid > 0
    assert len(db.list_clients()) == 1

    lid = db.add_lead(company="BetaWorks", website="https://betaworks.example", signals=["NO_SCHEMA_MARKUP"], score=75)
    db.update_lead(lid, outreach_draft="Hi team...", approval_status="pending", stage="drafted")
    leads = db.list_leads()
    assert len(leads) == 1
    assert leads[0]["approval_status"] == "pending"

    pid = db.add_project("Agentic CRM", client_company="AlphaTech", budget_inr=120000)
    tid = db.add_task("Build Sellbird bridge", project_id=pid, assigned_agent="growth_sellbird_master")
    db.update_task_status(tid, "done")
    assert len(db.list_tasks(status="done")) == 1

    db.add_finance_entry("income", "AlphaTech", 100000.0, status="paid")
    db.add_finance_entry("invoice", "BetaWorks", 40000.0, status="pending")
    db.add_finance_entry("expense", "Local Hardware", 25000.0, status="paid")

    fin = db.finance_summary()
    assert fin["revenue_inr"] == 100000.0
    assert fin["pending_invoices_inr"] == 40000.0
    assert fin["expenses_inr"] == 25000.0
    assert fin["net_profit_inr"] == 75000.0

    snap = db.dashboard_snapshot()
    assert snap["clients"] == 1
    assert snap["leads_pending_approval"] == 1


def test_offline_rag_indexing_and_search(tmp_path: Path) -> None:
    docs = tmp_path / "company_docs"
    docs.mkdir()
    (docs / "zenstro.md").write_text(
        "# ZENSTRO\nZENSTRO builds local-first multi-agent automation systems using Sellbird and VoiceStudio.",
        encoding="utf-8",
    )
    db = AruDatabase(db_path=tmp_path / "rag.db")
    rag = LocalRAGEngine(db, docs_dir=docs)
    res = rag.index_documents()
    assert res["files_scanned"] == 1
    assert res["total_chunks"] >= 1

    hits = rag.query("Sellbird VoiceStudio automation")
    assert hits
    assert hits[0]["doc_path"] == "zenstro.md"
