"""Sellbird integration bridge for ZENSTRO Sales & Outbound Growth.

Integrates the cloned `ethanplusai/sellbird` repository under
`d:\\Aru\\integrations\\sellbird` using ZENSTRO's local workspace
`d:\\Aru\\data\\sellbird_home`, wired to our local Ollama Brain transport
with zero cloud LLM API keys and strict human-in-the-loop approval.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import httpx
import yaml
from bs4 import BeautifulSoup

from aru.bridges.ollama_bridge import OllamaBridge
from aru.config import LOGO_PATH, SELLBIRD_HOME_DIR, SELLBIRD_REPO_DIR
from aru.db import AruDatabase


EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")


class SellbirdBridge:
    """Connects ZENSTRO CRM & ARU Growth Agent to local Sellbird + Ollama."""

    def __init__(self, db: AruDatabase, ollama: OllamaBridge) -> None:
        self.db = db
        self.ollama = ollama
        self.repo_dir = SELLBIRD_REPO_DIR
        self.home_dir = SELLBIRD_HOME_DIR
        self._ensure_sellbird_path()
        self._ensure_zenstro_workspace()

    def _ensure_sellbird_path(self) -> None:
        if self.repo_dir.is_dir() and str(self.repo_dir) not in sys.path:
            sys.path.insert(0, str(self.repo_dir))
        os.environ.setdefault("SELLBIRD_HOME", str(self.home_dir))

    def _ensure_zenstro_workspace(self) -> None:
        self.home_dir.mkdir(parents=True, exist_ok=True)
        local_cfg = self.home_dir / "sellbird.local.yaml"
        if local_cfg.exists():
            return
        cfg = {
            "persona": {
                "name": "Shubham",
                "company": "ZENSTRO",
                "role": "Founder & CEO",
                "email": "shubham@zenstro.local",
                "tone": "direct, consultative, practical, zero fluff",
            },
            "product": {
                "name": "ZENSTRO AI & Automation Systems",
                "description": "Custom local-first AI agents, workflow automation, and full-stack software engineering for growing businesses.",
                "pricing": "Custom project & retainer",
                "key_benefits": [
                    "Automates repetitive operations & lead workflows locally",
                    "Zero runaway cloud token bills",
                    "Tailored multi-agent systems delivered fast",
                ],
                "offer": {
                    "primary": "Custom AI Automation Audit & Pilot",
                    "entry": "15-min workflow discovery call",
                    "goal": "book_call",
                },
            },
            "icp": {
                "industries": ["SaaS", "E-commerce", "Digital Agency", "Healthcare", "Logistics"],
                "company_size": "5-200 employees",
                "titles": ["Founder", "CEO", "CTO", "Head of Operations", "Head of Growth"],
                "geography": ["India", "United States", "United Kingdom"],
            },
            "channels": {
                "email": {
                    "enabled": True,
                    "provider": "smtp",
                    "max_daily_sends": 25,
                    "require_approval": True,
                    "signature": {
                        "logo": str(LOGO_PATH) if LOGO_PATH.exists() else "",
                        "width": 96,
                        "alt": "ZENSTRO",
                    },
                }
            },
        }
        local_cfg.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

    def status(self) -> dict[str, Any]:
        repo_ok = (self.repo_dir / "sellbird" / "brain.py").is_file()
        importable = False
        try:
            import sellbird  # noqa: F401

            importable = True
        except Exception:
            importable = False
        leads = self.db.list_leads()
        pending = [l for l in leads if l["approval_status"] == "pending" and l["outreach_draft"]]
        return {
            "repo_present": repo_ok,
            "sellbird_importable": importable,
            "home_dir": str(self.home_dir),
            "config_exists": (self.home_dir / "sellbird.local.yaml").is_file(),
            "total_leads": len(leads),
            "pending_outbox_approvals": len(pending),
            "llm_transport": "local_ollama (zero cloud API)",
        }

    def profile_website(self, url: str) -> dict[str, Any]:
        """Free local HTTP profiler (0 model calls, 0 API cost) inspired by Sellbird signals."""
        if not url.startswith(("http://", "https://")):
            url = f"https://{url}"
        try:
            resp = httpx.get(url, follow_redirects=True, timeout=15.0, headers={"User-Agent": "ZENSTRO-Sellbird/1.0"})
            html = resp.text
            soup = BeautifulSoup(html, "html.parser")
            title = (soup.title.string or "").strip() if soup.title and soup.title.string else ""
            lower = html.lower()

            signals: list[str] = []
            if "googletagmanager" in lower or "gtag(" in lower or "gclid" in lower:
                signals.append("RUNNING_GOOGLE_ADS_OR_GA")
            if "fbq(" in lower or "connect.facebook.net" in lower:
                signals.append("RUNNING_META_PIXEL")
            if "calendly.com" not in lower and "cal.com" not in lower and "book a call" not in lower:
                signals.append("NO_ONLINE_BOOKING")
            if 'application/ld+json' not in lower:
                signals.append("NO_SCHEMA_MARKUP")
            if any(k in lower for k in ("careers", "we're hiring", "open roles", "join our team")):
                signals.append("HIRING_SIGNAL")
            if "ai" in lower or "automation" in lower:
                signals.append("TECH_FORWARD")

            emails = sorted({e for e in EMAIL_RE.findall(html) if not e.endswith((".png", ".jpg", ".svg"))})[:5]
            contact_links = []
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if any(w in href.lower() for w in ("contact", "about", "team", "career")):
                    contact_links.append(urljoin(str(resp.url), href))

            score = min(100, 45 + len(signals) * 10 + (10 if emails else 0))
            return {
                "ok": True,
                "url": str(resp.url),
                "title": title[:160],
                "signals": signals,
                "emails": emails,
                "key_pages": list(dict.fromkeys(contact_links))[:5],
                "score": score,
            }
        except Exception as exc:
            return {"ok": False, "url": url, "error": str(exc), "signals": [], "emails": [], "score": 30}

    def discover_osm_businesses(self, industry_tag: str, city: str, limit: int = 10) -> dict[str, Any]:
        """Free OpenStreetMap Overpass business discovery (zero API cost)."""
        query = f"""
        [out:json][timeout:15];
        area["name"="{city}"]->.searchArea;
        (
          node["office"](area.searchArea);
          node["shop"](area.searchArea);
          node["amenity"="{industry_tag}"](area.searchArea);
        );
        out center {int(limit)};
        """
        try:
            resp = httpx.post(
                "https://overpass-api.de/api/interpreter",
                data={"data": query},
                timeout=20.0,
            )
            resp.raise_for_status()
            elements = resp.json().get("elements", [])
            added = []
            for el in elements[:limit]:
                tags = el.get("tags", {})
                name = tags.get("name")
                if not name:
                    continue
                website = tags.get("website") or tags.get("contact:website") or ""
                email = tags.get("email") or tags.get("contact:email") or ""
                signals = ["OSM_VERIFIED_PREMISES"]
                if not website:
                    signals.append("NO_WEBSITE")
                lead_id = self.db.add_lead(
                    company=name,
                    email=email,
                    website=website,
                    source="sellbird_osm",
                    signals=signals,
                    score=70 if not website else 60,
                )
                added.append({"id": lead_id, "company": name, "website": website, "email": email, "signals": signals})
            return {"ok": True, "discovered": len(added), "leads": added}
        except Exception as exc:
            return {"ok": False, "error": str(exc), "discovered": 0, "leads": []}

    def draft_outreach_for_lead(self, lead_id: int) -> dict[str, Any]:
        """Generate a personalized Sellbird-style cold email via local Ollama and queue for approval."""
        leads = [l for l in self.db.list_leads() if l["id"] == lead_id]
        if not leads:
            return {"ok": False, "error": f"Lead {lead_id} not found"}
        lead = leads[0]
        signals = json.loads(lead["signals_json"] or "[]")

        prompt = (
            f"Write a short cold outreach email (under 80 words) from Shubham, Founder of ZENSTRO "
            f"(Autonomous AI & Engineering Solutions) to {lead['contact_name'] or 'the founder'} at {lead['company']}.\n"
            f"Website: {lead['website'] or 'N/A'}\n"
            f"Observed buying signals: {', '.join(signals) or 'growing business'}\n"
            "Rules: 1 concrete observation, 1 practical value line about automating workflows / saving ops time, "
            "1 low-friction question. No hype, no placeholders like [Your Name]. Sign off as Shubham | ZENSTRO."
        )
        res = self.ollama.chat(
            [
                {"role": "system", "content": "You are Sellbird's B2B outreach copywriter for ZENSTRO."},
                {"role": "user", "content": prompt},
            ],
            tier="balanced",
            temperature=0.35,
        )
        if res["ok"] and res["content"].strip():
            draft = res["content"].strip()
            backend = f"ollama:{res['model']}"
        else:
            sig_text = signals[0].replace("_", " ").lower() if signals else "your operations"
            draft = (
                f"Hi {lead['contact_name'] or 'there'},\n\n"
                f"I noticed {lead['company']} ({sig_text}) and wanted to share a quick idea. "
                f"At ZENSTRO, we build custom local-first AI automations that cut manual ops and follow-ups without monthly token bloat.\n\n"
                f"Open to a 15-min look at where automation could save your team time this month?\n\n"
                f"— Shubham, ZENSTRO"
            )
            backend = "deterministic_template"

        self.db.update_lead(lead_id, outreach_draft=draft, approval_status="pending", stage="drafted")
        return {"ok": True, "lead_id": lead_id, "backend": backend, "draft": draft}
