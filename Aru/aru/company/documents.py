"""Offline branded document generators for ZENSTRO (PDF, DOCX, PPTX, XLSX).

Uses d:\\Aru\\logo.png directly so every invoice, proposal, and pitch deck
carries Shubham's ZENSTRO visual identity without any cloud service.
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from aru.config import EXPORTS_DIR, LOGO_PATH
from aru.db import AruDatabase


def generate_invoice_pdf(
    *,
    client_name: str,
    client_company: str,
    items: list[dict[str, Any]],
    invoice_no: str | None = None,
    tax_percent: float = 18.0,
    notes: str = "Thank you for partnering with ZENSTRO.",
    out_path: Path | None = None,
) -> dict[str, Any]:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    inv_id = invoice_no or f"ZEN-{time.strftime('%Y%m%d-%H%M%S')}"
    pdf_path = out_path or (EXPORTS_DIR / f"Invoice_{inv_id}.pdf")

    c = canvas.Canvas(str(pdf_path), pagesize=A4)
    width, height = A4

    # Header bar
    c.setFillColor(colors.HexColor("#0B0D12"))
    c.rect(0, height - 36 * mm, width, 36 * mm, fill=1, stroke=0)

    if LOGO_PATH.exists():
        c.drawImage(str(LOGO_PATH), 15 * mm, height - 31 * mm, width=26 * mm, height=26 * mm, mask="auto")

    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 20)
    c.drawString(46 * mm, height - 18 * mm, "ZENSTRO")
    c.setFont("Helvetica", 9.5)
    c.setFillColor(colors.HexColor("#A5B4FC"))
    c.drawString(46 * mm, height - 24 * mm, "Autonomous AI & Engineering Solutions | Shubham")

    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 14)
    c.drawRightString(width - 15 * mm, height - 17 * mm, "INVOICE")
    c.setFont("Helvetica", 10)
    c.drawRightString(width - 15 * mm, height - 23 * mm, f"#{inv_id}")
    c.drawRightString(width - 15 * mm, height - 29 * mm, f"Date: {time.strftime('%Y-%m-%d')}")

    # Bill To
    y = height - 50 * mm
    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(15 * mm, y, "Bill To:")
    c.setFont("Helvetica", 10.5)
    c.drawString(15 * mm, y - 6 * mm, client_company or "Client Company")
    c.drawString(15 * mm, y - 12 * mm, f"Attn: {client_name or 'Client Contact'}")

    # Table Header
    y -= 26 * mm
    c.setFillColor(colors.HexColor("#1E293B"))
    c.rect(15 * mm, y, width - 30 * mm, 9 * mm, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 10)
    c.drawString(18 * mm, y + 2.7 * mm, "Description")
    c.drawRightString(135 * mm, y + 2.7 * mm, "Qty")
    c.drawRightString(162 * mm, y + 2.7 * mm, "Rate (INR)")
    c.drawRightString(width - 18 * mm, y + 2.7 * mm, "Total (INR)")

    subtotal = 0.0
    y -= 8 * mm
    c.setFillColor(colors.black)
    c.setFont("Helvetica", 10)
    for row in items:
        desc = str(row.get("description", "Engineering Services"))[:65]
        qty = float(row.get("qty", 1))
        rate = float(row.get("rate", 0))
        line_total = qty * rate
        subtotal += line_total
        c.drawString(18 * mm, y, desc)
        c.drawRightString(135 * mm, y, f"{qty:g}")
        c.drawRightString(162 * mm, y, f"{rate:,.2f}")
        c.drawRightString(width - 18 * mm, y, f"{line_total:,.2f}")
        c.setStrokeColor(colors.HexColor("#E2E8F0"))
        c.line(15 * mm, y - 2.5 * mm, width - 15 * mm, y - 2.5 * mm)
        y -= 8 * mm

    tax_amt = subtotal * (tax_percent / 100.0)
    grand_total = subtotal + tax_amt
    y -= 6 * mm
    c.setFont("Helvetica", 10.5)
    c.drawRightString(162 * mm, y, "Subtotal:")
    c.drawRightString(width - 18 * mm, y, f"INR {subtotal:,.2f}")
    y -= 6 * mm
    c.drawRightString(162 * mm, y, f"Tax ({tax_percent:g}%):")
    c.drawRightString(width - 18 * mm, y, f"INR {tax_amt:,.2f}")
    y -= 8 * mm
    c.setFont("Helvetica-Bold", 12)
    c.drawRightString(162 * mm, y, "Grand Total:")
    c.drawRightString(width - 18 * mm, y, f"INR {grand_total:,.2f}")

    c.setFont("Helvetica-Oblique", 9.5)
    c.setFillColor(colors.HexColor("#475569"))
    c.drawString(15 * mm, 24 * mm, notes)
    c.drawString(15 * mm, 18 * mm, "Generated locally by ARU • ZENSTRO OS (Zero Cloud API)")
    c.save()

    return {
        "ok": True,
        "invoice_no": inv_id,
        "path": str(pdf_path),
        "subtotal_inr": round(subtotal, 2),
        "tax_inr": round(tax_amt, 2),
        "total_inr": round(grand_total, 2),
    }


def generate_proposal_docx(
    *,
    client_company: str,
    project_title: str,
    scope_points: list[str],
    timeline: str = "2-4 Weeks",
    investment_inr: float = 75000.0,
    out_path: Path | None = None,
) -> dict[str, Any]:
    from docx import Document
    from docx.shared import Inches

    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    slug = "".join(c if c.isalnum() else "_" for c in (client_company or "Client"))[:24]
    doc_path = out_path or (EXPORTS_DIR / f"Proposal_{slug}_{int(time.time())}.docx")

    doc = Document()
    if LOGO_PATH.exists():
        doc.add_picture(str(LOGO_PATH), width=Inches(1.1))
    doc.add_heading(f"ZENSTRO Proposal: {project_title}", level=0)
    doc.add_paragraph(f"Prepared for: {client_company} | Prepared by: Shubham, Founder — ZENSTRO")
    doc.add_heading("1. Executive Overview", level=1)
    doc.add_paragraph(
        f"ZENSTRO proposes delivering {project_title} for {client_company} with local-first reliability, "
        "automated workflows, and measurable operational ROI."
    )
    doc.add_heading("2. Scope & Deliverables", level=1)
    for point in scope_points or ["Discovery & workflow mapping", "Core automation build", "Testing & handover"]:
        doc.add_paragraph(point, style="List Bullet")
    doc.add_heading("3. Timeline & Investment", level=1)
    doc.add_paragraph(f"Estimated Timeline: {timeline}")
    doc.add_paragraph(f"Estimated Investment: INR {investment_inr:,.2f}")
    doc.save(str(doc_path))
    return {"ok": True, "path": str(doc_path)}


def generate_pitch_deck_pptx(
    *,
    deck_title: str = "ZENSTRO — Autonomous AI & Engineering Solutions",
    audience: str = "Enterprise & Growth Partners",
    out_path: Path | None = None,
) -> dict[str, Any]:
    from pptx import Presentation
    from pptx.util import Inches, Pt

    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    pptx_path = out_path or (EXPORTS_DIR / f"ZENSTRO_Deck_{int(time.time())}.pptx")

    prs = Presentation()
    slides_spec = [
        (deck_title, f"Prepared for {audience} | Founder: Shubham"),
        ("The Problem", "Teams lose hours daily to fragmented tools, manual outreach, and expensive cloud AI APIs."),
        ("The ZENSTRO Solution", "Local-first multi-agent automation OS powered by specialized master agents, Voice, Browser RPA, and CRM."),
        ("Why ZENSTRO", "100% private data, deterministic verification (Gravitas), zero runaway token costs, fast ROI."),
        ("Next Steps", "15-minute discovery audit -> 7-day pilot automation -> Full deployment."),
    ]
    for idx, (title, body) in enumerate(slides_spec):
        slide = prs.slides.add_slide(prs.slide_layouts[1 if idx > 0 else 0])
        slide.shapes.title.text = title
        if len(slide.placeholders) > 1:
            slide.placeholders[1].text = body
        if idx == 0 and LOGO_PATH.exists():
            slide.shapes.add_picture(str(LOGO_PATH), Inches(8.2), Inches(0.4), width=Inches(1.3))
        for shape in slide.shapes:
            if shape.has_text_frame:
                for p in shape.text_frame.paragraphs:
                    for run in p.runs:
                        if run.font.size and run.font.size > Pt(44):
                            run.font.size = Pt(36)

    prs.save(str(pptx_path))
    return {"ok": True, "path": str(pptx_path)}


def export_erp_xlsx(db: AruDatabase, out_path: Path | None = None) -> dict[str, Any]:
    from openpyxl import Workbook

    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    xlsx_path = out_path or (EXPORTS_DIR / f"ZENSTRO_ERP_Report_{int(time.time())}.xlsx")
    wb = Workbook()

    ws_fin = wb.active
    ws_fin.title = "Finance"
    ws_fin.append(["ID", "Type", "Party", "Category", "Amount (INR)", "Status", "Date", "Notes"])
    for r in db.list_finance_entries():
        ws_fin.append([r["id"], r["entry_type"], r["party"], r["category"], r["amount_inr"], r["status"], r["entry_date"], r["notes"]])

    ws_leads = wb.create_sheet("Sellbird_Leads")
    ws_leads.append(["ID", "Company", "Contact", "Email", "Website", "Score", "Stage", "Approval"])
    for r in db.list_leads():
        ws_leads.append([r["id"], r["company"], r["contact_name"], r["email"], r["website"], r["score"], r["stage"], r["approval_status"]])

    ws_proj = wb.create_sheet("Projects")
    ws_proj.append(["ID", "Name", "Client", "Owner Agent", "Status", "Budget (INR)", "Deadline"])
    for r in db.list_projects():
        ws_proj.append([r["id"], r["name"], r["client_company"], r["owner_agent"], r["status"], r["budget_inr"], r["deadline"]])

    wb.save(str(xlsx_path))
    return {"ok": True, "path": str(xlsx_path)}
