from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from aru.company.documents import (
    export_erp_xlsx,
    generate_invoice_pdf,
    generate_pitch_deck_pptx,
    generate_proposal_docx,
)
from aru.runtime import AruRuntime
from aru.server.daemon import create_app


def test_branded_documents_export(tmp_path: Path) -> None:
    rt = AruRuntime(db_path=tmp_path / "erp.db")
    rt.db.add_project("Voice Jarvis", client_company="NovaRetail", budget_inr=90000)
    rt.db.add_lead(company="NovaRetail", website="https://novaretail.example")
    rt.db.add_finance_entry("income", "NovaRetail", 90000, status="paid")

    pdf = generate_invoice_pdf(
        client_name="Kabir",
        client_company="NovaRetail",
        items=[{"description": "AI Agent Build", "qty": 1, "rate": 50000}],
        out_path=tmp_path / "inv.pdf",
    )
    assert pdf["ok"] is True
    assert Path(pdf["path"]).stat().st_size > 1000
    assert pdf["total_inr"] == 59000.0

    docx = generate_proposal_docx(
        client_company="NovaRetail",
        project_title="Autonomous Ops",
        scope_points=["Discovery", "Build"],
        out_path=tmp_path / "prop.docx",
    )
    assert docx["ok"] and Path(docx["path"]).stat().st_size > 1000

    pptx = generate_pitch_deck_pptx(out_path=tmp_path / "deck.pptx")
    assert pptx["ok"] and Path(pptx["path"]).stat().st_size > 1000

    xlsx = export_erp_xlsx(rt.db, out_path=tmp_path / "erp.xlsx")
    assert xlsx["ok"] and Path(xlsx["path"]).stat().st_size > 1000


def test_scheduler_and_local_daemon(tmp_path: Path) -> None:
    rt = AruRuntime(db_path=tmp_path / "auto.db")
    results = rt.scheduler.tick_once(use_llm=False)
    assert len(results) >= 3  # 3 enabled seeded automations

    app = create_app(rt)
    client = TestClient(app)
    h = client.get("/health")
    assert h.status_code == 200
    assert h.json()["zero_cloud_api"] is True

    dash = client.get("/dashboard")
    assert dash.status_code == 200
    assert len(dash.json()["agents"]) == 10

    chat = client.post("/chat", json={"text": "Check CPU telemetry", "use_llm": False})
    assert chat.status_code == 200
    assert chat.json()["agent_id"] == "os_master"
