from __future__ import annotations

from pathlib import Path

from aru.runtime import AruRuntime


def test_ten_master_agents_and_routing(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "profile.md").write_text("ZENSTRO specializes in local AI systems.", encoding="utf-8")

    rt = AruRuntime(db_path=tmp_path / "rt.db", docs_dir=docs)
    assert len(rt.agents) == 10

    expected_agents = {
        "aru_orchestrator",
        "os_master",
        "browser_master",
        "intel_master",
        "voice_master",
        "growth_sellbird_master",
        "ops_finance_master",
        "brand_content_master",
        "engineer_master",
        "memory_master",
    }
    assert set(rt.agents.keys()) == expected_agents

    # Memory capture
    mem_res = rt.orchestrator.handle("remember that ZENSTRO headquarters is Chandigarh", use_llm=False)
    assert mem_res.ok is True
    assert any(m["value"] == "Chandigarh" for m in rt.db.get_memories("user_fact"))

    # OS routing
    os_res = rt.orchestrator.handle("Check CPU and RAM telemetry", use_llm=False)
    assert os_res.agent_id == "os_master"
    assert "system_telemetry" in os_res.tools_used

    # Finance routing
    fin_res = rt.orchestrator.handle("Show finance profit summary", use_llm=False)
    assert fin_res.agent_id == "ops_finance_master"
    assert "finance_summary" in fin_res.tools_used

    # Sellbird routing
    sb_res = rt.orchestrator.handle("Show sellbird status", use_llm=False)
    assert sb_res.agent_id == "growth_sellbird_master"
    assert "sellbird_status" in sb_res.tools_used

    # Audit log persisted
    assert len(rt.db.get_agent_runs()) >= 3
