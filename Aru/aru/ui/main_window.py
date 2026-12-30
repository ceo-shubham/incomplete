"""Native PySide6 Desktop Cockpit for ARU (Jarvis) & ZENSTRO Company OS."""
from __future__ import annotations

import json
from typing import Any, Callable

from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QSystemTrayIcon,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from aru.company.documents import (
    export_erp_xlsx,
    generate_invoice_pdf,
    generate_pitch_deck_pptx,
    generate_proposal_docx,
)
from aru.config import LOGO_PATH
from aru.runtime import AruRuntime


DARK_QSS = """
QMainWindow, QWidget {
    background-color: #0B0E14;
    color: #E2E8F0;
    font-family: "Segoe UI", sans-serif;
    font-size: 10.5pt;
}
QFrame#Sidebar {
    background-color: #07090D;
    border-right: 1px solid #1E293B;
}
QFrame#Card {
    background-color: #111622;
    border: 1px solid #1E293B;
    border-radius: 10px;
}
QPushButton {
    background-color: #1E293B;
    color: #E2E8F0;
    border: 1px solid #334155;
    border-radius: 7px;
    padding: 7px 14px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #273549;
    border-color: #38BDF8;
}
QPushButton#PrimaryBtn {
    background-color: #0284C7;
    border-color: #38BDF8;
    color: #FFFFFF;
}
QPushButton#PrimaryBtn:hover {
    background-color: #0369A1;
}
QPushButton#DangerBtn {
    background-color: #7F1D1D;
    border-color: #EF4444;
    color: #FFFFFF;
}
QPushButton#NavBtn {
    text-align: left;
    padding: 10px 14px;
    border: none;
    border-radius: 8px;
    background-color: transparent;
    color: #94A3B8;
}
QPushButton#NavBtn:hover {
    background-color: #131B2B;
    color: #F8FAFC;
}
QPushButton#NavBtn[active="true"] {
    background-color: #16243B;
    color: #38BDF8;
    border-left: 3px solid #38BDF8;
}
QLineEdit, QTextEdit, QComboBox, QDoubleSpinBox {
    background-color: #0F141F;
    color: #F8FAFC;
    border: 1px solid #293548;
    border-radius: 7px;
    padding: 6px 10px;
}
QLineEdit:focus, QTextEdit:focus, QComboBox:focus {
    border-color: #38BDF8;
}
QTableWidget {
    background-color: #0F141F;
    alternate-background-color: #131A28;
    gridline-color: #1E293B;
    border: 1px solid #1E293B;
    border-radius: 8px;
}
QHeaderView::section {
    background-color: #161F30;
    color: #93C5FD;
    padding: 6px;
    border: none;
    font-weight: bold;
}
QGroupBox {
    border: 1px solid #1E293B;
    border-radius: 8px;
    margin-top: 12px;
    padding-top: 14px;
    font-weight: bold;
    color: #93C5FD;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
}
"""


class TaskWorker(QObject):
    """Runs blocking local AI/automation work off the Qt UI thread."""

    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, fn: Callable[[], Any]) -> None:
        super().__init__()
        self.fn = fn

    def run(self) -> None:
        try:
            res = self.fn()
            self.finished.emit(res)
        except Exception as exc:
            self.failed.emit(str(exc))


def circular_logo_pixmap(size: int = 72) -> QPixmap:
    if not LOGO_PATH.exists():
        px = QPixmap(size, size)
        px.fill(QColor("#111622"))
        return px
    src = QPixmap(str(LOGO_PATH)).scaled(
        size, size, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation
    )
    out = QPixmap(size, size)
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addEllipse(0, 0, size, size)
    painter.setClipPath(path)
    painter.drawPixmap(0, 0, src)
    painter.end()
    return out


class AruMainWindow(QMainWindow):
    """Native desktop command center for ARU Jarvis & ZENSTRO."""

    def __init__(self, runtime: AruRuntime) -> None:
        super().__init__()
        self.runtime = runtime
        self._workers: list[tuple[QThread, TaskWorker]] = []

        self.setWindowTitle("ARU • ZENSTRO OS — Local Jarvis & Company Command")
        self.resize(1380, 860)
        if LOGO_PATH.exists():
            self.setWindowIcon(QIcon(str(LOGO_PATH)))
        self.setStyleSheet(DARK_QSS)

        root = QWidget()
        self.setCentralWidget(root)
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # ---- Sidebar ----
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(250)
        sb_layout = QVBoxLayout(sidebar)
        sb_layout.setContentsMargins(16, 18, 16, 16)
        sb_layout.setSpacing(10)

        brand_row = QHBoxLayout()
        logo_lbl = QLabel()
        logo_lbl.setPixmap(circular_logo_pixmap(54))
        brand_row.addWidget(logo_lbl)
        title_box = QVBoxLayout()
        t_lbl = QLabel("ARU • ZENSTRO")
        t_lbl.setFont(QFont("Segoe UI", 13, QFont.Weight.Bold))
        t_lbl.setStyleSheet("color: #F8FAFC;")
        sub_lbl = QLabel("Shubham's Local Jarvis\nZero Cloud API Mode")
        sub_lbl.setStyleSheet("color: #38BDF8; font-size: 9pt;")
        title_box.addWidget(t_lbl)
        title_box.addWidget(sub_lbl)
        brand_row.addLayout(title_box)
        sb_layout.addLayout(brand_row)

        sb_layout.addSpacing(8)
        self.nav_buttons: list[QPushButton] = []
        pages = [
            "Jarvis Command",
            "10 Master Agents",
            "ZENSTRO ERP & Docs",
            "Sellbird Growth CRM",
            "Intel & Browser RPA",
            "Automations & Runtimes",
        ]
        self.stack = QStackedWidget()
        for idx, label in enumerate(pages):
            btn = QPushButton(label)
            btn.setObjectName("NavBtn")
            btn.setProperty("active", idx == 0)
            btn.clicked.connect(lambda _=False, i=idx: self._switch_page(i))
            sb_layout.addWidget(btn)
            self.nav_buttons.append(btn)

        sb_layout.addStretch()
        self.telemetry_badge = QLabel("CPU: -- | RAM: --")
        self.telemetry_badge.setStyleSheet("color: #94A3B8; font-size: 9pt; padding: 8px; background: #111622; border-radius: 6px;")
        sb_layout.addWidget(self.telemetry_badge)

        root_layout.addWidget(sidebar)

        # ---- Main Content Pages ----
        self.stack.addWidget(self._build_jarvis_page())
        self.stack.addWidget(self._build_agents_page())
        self.stack.addWidget(self._build_erp_page())
        self.stack.addWidget(self._build_sellbird_page())
        self.stack.addWidget(self._build_intel_page())
        self.stack.addWidget(self._build_automations_page())
        root_layout.addWidget(self.stack, 1)

        self._setup_tray()
        self._refresh_all_views(include_probes=False)
        QTimer.singleShot(150, lambda: self._run_async(self._collect_runtime_info, self._apply_runtime_info))

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh_telemetry)
        self._timer.start(4000)

    def _run_async(self, fn: Callable[[], Any], on_done: Callable[[Any], None], on_err: Callable[[str], None] | None = None) -> None:
        thread = QThread(self)
        worker = TaskWorker(fn)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)

        def _cleanup() -> None:
            thread.quit()
            thread.wait(1000)
            self._workers = [(t, w) for (t, w) in self._workers if t is not thread]

        worker.finished.connect(lambda res: (on_done(res), _cleanup()))
        worker.failed.connect(lambda err: ((on_err(err) if on_err else self._append_chat("System", f"Error: {err}")), _cleanup()))
        self._workers.append((thread, worker))
        thread.start()

    def _switch_page(self, idx: int) -> None:
        self.stack.setCurrentIndex(idx)
        for i, btn in enumerate(self.nav_buttons):
            btn.setProperty("active", i == idx)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self._refresh_all_views()

    def _setup_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = None
            return
        self.tray = QSystemTrayIcon(self)
        if LOGO_PATH.exists():
            self.tray.setIcon(QIcon(str(LOGO_PATH)))
        menu = QMenu()
        act_show = menu.addAction("Open ARU • ZENSTRO")
        act_show.triggered.connect(self.showNormal)
        act_quit = menu.addAction("Quit ARU")
        act_quit.triggered.connect(QApplication.quit)
        self.tray.setContextMenu(menu)
        self.tray.setToolTip("ARU • ZENSTRO Local Jarvis")
        self.tray.show()

    # =====================================================================
    # Page 1: Jarvis Command
    # =====================================================================
    def _build_jarvis_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        hdr = QHBoxLayout()
        title = QLabel("Jarvis Command Center")
        title.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
        hdr.addWidget(title)
        hdr.addStretch()

        self.agent_picker = QComboBox()
        self.agent_picker.addItem("Auto-Route (ARU Orchestrator)", "")
        for aid, agent in self.runtime.agents.items():
            self.agent_picker.addItem(f"{agent.name} ({agent.model_tier})", aid)
        hdr.addWidget(QLabel("Target Agent:"))
        hdr.addWidget(self.agent_picker)

        self.chk_speak = QCheckBox("Speak Replies (VoiceStudio / Offline TTS)")
        hdr.addWidget(self.chk_speak)
        layout.addLayout(hdr)

        quick_row = QHBoxLayout()
        for label, prompt in [
            ("Morning Briefing", "Give me the full Jarvis morning briefing"),
            ("System Health", "Check CPU, RAM, disk, and battery telemetry"),
            ("Sync ZENSTRO Docs", "Re-index company_docs knowledge base"),
            ("Sellbird Status", "Show Sellbird growth status"),
        ]:
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, p=prompt: self._send_chat(p))
            quick_row.addWidget(b)
        layout.addLayout(quick_row)

        self.chat_log = QTextEdit()
        self.chat_log.setReadOnly(True)
        layout.addWidget(self.chat_log, 1)

        input_row = QHBoxLayout()
        self.chat_input = QLineEdit()
        self.chat_input.setPlaceholderText("Ask ARU anything for Shubham or ZENSTRO (e.g. 'Create invoice...', 'Research github...', 'Discover leads...')")
        self.chat_input.returnPressed.connect(lambda: self._send_chat())
        input_row.addWidget(self.chat_input, 1)

        self.btn_mic = QPushButton("Mic PTT (5s)")
        self.btn_mic.clicked.connect(self._voice_ptt)
        input_row.addWidget(self.btn_mic)

        self.btn_send = QPushButton("Execute")
        self.btn_send.setObjectName("PrimaryBtn")
        self.btn_send.clicked.connect(lambda: self._send_chat())
        input_row.addWidget(self.btn_send)
        layout.addLayout(input_row)

        self._append_chat("ARU", "Namaste Shubham! ARU • ZENSTRO OS is online locally (zero cloud APIs). Ready to command all 10 master agents.")
        return page

    def _append_chat(self, speaker: str, text: str) -> None:
        self.chat_log.append(f"<b>[{speaker}]</b> {text.replace(chr(10), '<br>')}<br>")

    def _send_chat(self, override_text: str | None = None) -> None:
        text = (override_text if override_text is not None else self.chat_input.text()).strip()
        if not text:
            return
        if override_text is None:
            self.chat_input.clear()
        self._append_chat("Shubham", text)
        pref = self.agent_picker.currentData() or None
        speak_back = self.chk_speak.isChecked()
        self.btn_send.setEnabled(False)

        def _work():
            res = self.runtime.orchestrator.handle(text, preferred_agent=pref, use_llm=True)
            if speak_back and res.reply:
                self.runtime.voice.speak(res.reply[:400], play_audio=True)
            return res

        def _done(res: Any) -> None:
            self.btn_send.setEnabled(True)
            meta = f"({res.agent_name} • {res.model_used} • {res.duration_ms}ms)"
            self._append_chat("ARU", f"<i>{meta}</i><br>{res.reply}")
            self._refresh_all_views()

        self._run_async(_work, _done, on_err=lambda e: (self.btn_send.setEnabled(True), self._append_chat("Error", e)))

    def _voice_ptt(self) -> None:
        self.btn_mic.setEnabled(False)
        self._append_chat("Voice", "Listening for 5 seconds via local mic...")

        def _work():
            rec = self.runtime.voice.record_mic_wav(seconds=5.0)
            if not rec.get("ok"):
                return rec
            return self.runtime.voice.transcribe(rec["audio_path"], allow_download=True)

        def _done(res: Any) -> None:
            self.btn_mic.setEnabled(True)
            if res.get("ok") and res.get("text"):
                self._send_chat(res["text"])
            else:
                self._append_chat("Voice", f"Transcription failed: {res.get('error', 'unknown')}")

        self._run_async(_work, _done, on_err=lambda e: (self.btn_mic.setEnabled(True), self._append_chat("Voice", e)))

    # =====================================================================
    # Page 2: 10 Master Agents
    # =====================================================================
    def _build_agents_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 18, 20, 18)

        lbl = QLabel("10 Specialized Master Agents — ZENSTRO Multi-Agent Workforce")
        lbl.setFont(QFont("Segoe UI", 15, QFont.Weight.Bold))
        layout.addWidget(lbl)

        self.agents_table = QTableWidget(0, 4)
        self.agents_table.setHorizontalHeaderLabels(["Agent ID", "Master Name", "Model Tier", "Mastery Domain & Tools"])
        self.agents_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.agents_table, 1)

        lbl2 = QLabel("Recent Agent Execution Audit Log")
        lbl2.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        layout.addWidget(lbl2)

        self.runs_table = QTableWidget(0, 5)
        self.runs_table.setHorizontalHeaderLabels(["Time", "Agent", "Status", "Model", "Task / Output"])
        self.runs_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.runs_table, 1)
        return page

    # =====================================================================
    # Page 3: ZENSTRO Company ERP & Branded Docs
    # =====================================================================
    def _build_erp_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 18, 20, 18)

        lbl = QLabel("ZENSTRO Company ERP, Finance & Document Factory")
        lbl.setFont(QFont("Segoe UI", 15, QFont.Weight.Bold))
        layout.addWidget(lbl)

        self.kpi_label = QLabel("Loading KPIs...")
        self.kpi_label.setStyleSheet("background: #111622; border: 1px solid #1E293B; border-radius: 8px; padding: 12px; color: #38BDF8; font-weight: bold;")
        layout.addWidget(self.kpi_label)

        forms_row = QHBoxLayout()
        # Project form
        proj_box = QGroupBox("New ZENSTRO Project")
        pf = QFormLayout(proj_box)
        self.inp_proj_name = QLineEdit()
        self.inp_proj_client = QLineEdit()
        self.inp_proj_budget = QDoubleSpinBox()
        self.inp_proj_budget.setMaximum(10_000_000)
        self.inp_proj_budget.setValue(50000)
        btn_add_proj = QPushButton("Add Project")
        btn_add_proj.setObjectName("PrimaryBtn")
        btn_add_proj.clicked.connect(self._on_add_project)
        pf.addRow("Project:", self.inp_proj_name)
        pf.addRow("Client:", self.inp_proj_client)
        pf.addRow("Budget (INR):", self.inp_proj_budget)
        pf.addRow(btn_add_proj)
        forms_row.addWidget(proj_box)

        # Invoice + Doc form
        inv_box = QGroupBox("Branded Document & Invoice Generator (logo.png)")
        inf = QFormLayout(inv_box)
        self.inp_inv_client = QLineEdit("Client Contact")
        self.inp_inv_company = QLineEdit("Acme Corp")
        self.inp_inv_desc = QLineEdit("ZENSTRO AI Automation Build")
        self.inp_inv_amt = QDoubleSpinBox()
        self.inp_inv_amt.setMaximum(10_000_000)
        self.inp_inv_amt.setValue(35000)
        doc_btns = QHBoxLayout()
        b_pdf = QPushButton("PDF Invoice")
        b_pdf.setObjectName("PrimaryBtn")
        b_pdf.clicked.connect(self._on_gen_invoice)
        b_docx = QPushButton("DOCX Proposal")
        b_docx.clicked.connect(self._on_gen_proposal)
        b_pptx = QPushButton("PPTX Deck")
        b_pptx.clicked.connect(self._on_gen_deck)
        b_xlsx = QPushButton("Excel ERP")
        b_xlsx.clicked.connect(self._on_export_xlsx)
        for b in (b_pdf, b_docx, b_pptx, b_xlsx):
            doc_btns.addWidget(b)
        inf.addRow("Contact:", self.inp_inv_client)
        inf.addRow("Company:", self.inp_inv_company)
        inf.addRow("Service:", self.inp_inv_desc)
        inf.addRow("Amount (INR):", self.inp_inv_amt)
        inf.addRow(doc_btns)
        forms_row.addWidget(inv_box)
        layout.addLayout(forms_row)

        self.projects_table = QTableWidget(0, 5)
        self.projects_table.setHorizontalHeaderLabels(["ID", "Project", "Client", "Budget (INR)", "Status"])
        self.projects_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.projects_table, 1)
        return page

    def _on_add_project(self) -> None:
        name = self.inp_proj_name.text().strip()
        if not name:
            return
        self.runtime.db.add_project(name=name, client_company=self.inp_proj_client.text().strip(), budget_inr=self.inp_proj_budget.value())
        self.inp_proj_name.clear()
        self._refresh_all_views()

    def _on_gen_invoice(self) -> None:
        res = generate_invoice_pdf(
            client_name=self.inp_inv_client.text().strip(),
            client_company=self.inp_inv_company.text().strip(),
            items=[{"description": self.inp_inv_desc.text().strip(), "qty": 1, "rate": self.inp_inv_amt.value()}],
        )
        self.runtime.db.add_finance_entry(
            entry_type="invoice",
            party=self.inp_inv_company.text().strip(),
            amount_inr=res["total_inr"],
            category="client_billing",
            status="pending",
            reference=res["invoice_no"],
        )
        self._refresh_all_views()
        QMessageBox.information(self, "Invoice Created", f"Saved branded ZENSTRO PDF:\n{res['path']}")

    def _on_gen_proposal(self) -> None:
        res = generate_proposal_docx(
            client_company=self.inp_inv_company.text().strip(),
            project_title=self.inp_inv_desc.text().strip(),
            scope_points=["Workflow audit", "Local multi-agent deployment", "Testing & staff training"],
            investment_inr=self.inp_inv_amt.value(),
        )
        QMessageBox.information(self, "Proposal Created", f"Saved Word Proposal:\n{res['path']}")

    def _on_gen_deck(self) -> None:
        res = generate_pitch_deck_pptx(audience=self.inp_inv_company.text().strip())
        QMessageBox.information(self, "Pitch Deck Created", f"Saved PPTX Deck:\n{res['path']}")

    def _on_export_xlsx(self) -> None:
        res = export_erp_xlsx(self.runtime.db)
        QMessageBox.information(self, "ERP Exported", f"Saved Excel Workbook:\n{res['path']}")

    # =====================================================================
    # Page 4: Sellbird Growth CRM
    # =====================================================================
    def _build_sellbird_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 18, 20, 18)

        lbl = QLabel("Sellbird Growth & Outbound CRM (Human-in-the-Loop Approval Gate)")
        lbl.setFont(QFont("Segoe UI", 15, QFont.Weight.Bold))
        layout.addWidget(lbl)

        ctrl = QHBoxLayout()
        self.inp_lead_company = QLineEdit()
        self.inp_lead_company.setPlaceholderText("Company name")
        self.inp_lead_web = QLineEdit()
        self.inp_lead_web.setPlaceholderText("https://company-website.com")
        btn_add_profile = QPushButton("Add + Profile Website")
        btn_add_profile.setObjectName("PrimaryBtn")
        btn_add_profile.clicked.connect(self._on_add_and_profile_lead)

        btn_draft_sel = QPushButton("Draft Outreach (Ollama)")
        btn_draft_sel.clicked.connect(self._on_draft_selected_lead)

        btn_approve_sel = QPushButton("Approve Selected Draft")
        btn_approve_sel.clicked.connect(self._on_approve_selected_lead)

        ctrl.addWidget(self.inp_lead_company, 1)
        ctrl.addWidget(self.inp_lead_web, 1)
        ctrl.addWidget(btn_add_profile)
        ctrl.addWidget(btn_draft_sel)
        ctrl.addWidget(btn_approve_sel)
        layout.addLayout(ctrl)

        self.leads_table = QTableWidget(0, 7)
        self.leads_table.setHorizontalHeaderLabels(["ID", "Company", "Website", "Score", "Signals", "Stage", "Approval"])
        self.leads_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.leads_table.itemSelectionChanged.connect(self._on_lead_selected)
        layout.addWidget(self.leads_table, 1)

        self.lead_draft_preview = QTextEdit()
        self.lead_draft_preview.setReadOnly(True)
        self.lead_draft_preview.setMaximumHeight(160)
        self.lead_draft_preview.setPlaceholderText("Select a lead to inspect its Sellbird outreach draft...")
        layout.addWidget(self.lead_draft_preview)
        return page

    def _selected_lead_id(self) -> int | None:
        row = self.leads_table.currentRow()
        if row < 0:
            return None
        item = self.leads_table.item(row, 0)
        return int(item.text()) if item else None

    def _on_lead_selected(self) -> None:
        lid = self._selected_lead_id()
        if lid is None:
            return
        leads = [l for l in self.runtime.db.list_leads() if l["id"] == lid]
        if leads:
            self.lead_draft_preview.setPlainText(leads[0]["outreach_draft"] or "(No outreach draft yet)")

    def _on_add_and_profile_lead(self) -> None:
        comp = self.inp_lead_company.text().strip()
        web = self.inp_lead_web.text().strip()
        if not comp and not web:
            return
        comp = comp or web

        def _work():
            prof = self.runtime.sellbird.profile_website(web) if web else {"signals": [], "emails": [], "score": 50}
            return self.runtime.db.add_lead(
                company=comp,
                website=web,
                email=(prof.get("emails") or [""])[0],
                source="sellbird_ui",
                signals=prof.get("signals", []),
                score=prof.get("score", 50),
            )

        self._run_async(_work, lambda _lid: (self.inp_lead_company.clear(), self.inp_lead_web.clear(), self._refresh_all_views()))

    def _on_draft_selected_lead(self) -> None:
        lid = self._selected_lead_id()
        if lid is None:
            return
        self._run_async(lambda: self.runtime.sellbird.draft_outreach_for_lead(lid), lambda _r: (self._refresh_all_views(), self._on_lead_selected()))

    def _on_approve_selected_lead(self) -> None:
        lid = self._selected_lead_id()
        if lid is None:
            return
        self.runtime.db.update_lead(lid, approval_status="approved", stage="approved")
        self._refresh_all_views()

    # =====================================================================
    # Page 5: Intel & Browser RPA
    # =====================================================================
    def _build_intel_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 18, 20, 18)

        lbl = QLabel("Agent-Reach Social Intel & Local Chromium RPA")
        lbl.setFont(QFont("Segoe UI", 15, QFont.Weight.Bold))
        layout.addWidget(lbl)

        bar = QHBoxLayout()
        self.inp_intel_url = QLineEdit()
        self.inp_intel_url.setPlaceholderText("Enter URL (YouTube, GitHub, Website) or search query...")
        btn_ar = QPushButton("Fetch via Agent-Reach")
        btn_ar.setObjectName("PrimaryBtn")
        btn_ar.clicked.connect(self._on_fetch_intel)
        btn_pw = QPushButton("Open in Chromium RPA")
        btn_pw.clicked.connect(self._on_chromium_inspect)
        bar.addWidget(self.inp_intel_url, 1)
        bar.addWidget(btn_ar)
        bar.addWidget(btn_pw)
        layout.addLayout(bar)

        self.intel_output = QTextEdit()
        self.intel_output.setReadOnly(True)
        layout.addWidget(self.intel_output, 1)
        return page

    def _on_fetch_intel(self) -> None:
        target = self.inp_intel_url.text().strip()
        if not target:
            return
        self.intel_output.setPlainText("Fetching via Agent-Reach...")
        self._run_async(
            lambda: self.runtime.agents["intel_master"].execute(target, use_llm=False),
            lambda res: self.intel_output.setPlainText(res.reply),
        )

    def _on_chromium_inspect(self) -> None:
        target = self.inp_intel_url.text().strip()
        if not target:
            return
        self.intel_output.setPlainText("Running local Playwright Chromium...")
        self._run_async(
            lambda: self.runtime.browser.inspect_page(target),
            lambda res: self.intel_output.setPlainText(json.dumps(res, indent=2)),
        )

    # =====================================================================
    # Page 6: Automations & Local Runtimes
    # =====================================================================
    def _build_automations_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 18, 20, 18)

        lbl = QLabel("Automation Engine & Local AI Runtime Controls")
        lbl.setFont(QFont("Segoe UI", 15, QFont.Weight.Bold))
        layout.addWidget(lbl)

        btns = QHBoxLayout()
        b_ollama = QPushButton("Start Local Ollama")
        b_ollama.setObjectName("PrimaryBtn")
        b_ollama.clicked.connect(lambda: self._run_async(self.runtime.ollama.ensure_running, lambda ok: self._refresh_runtimes(f"Ollama running: {ok}")))

        b_vs = QPushButton("Launch VoiceStudio")
        b_vs.clicked.connect(lambda: self._refresh_runtimes(json.dumps(self.runtime.voice.launch_app())))

        b_whisper = QPushButton("Cache Whisper STT Model")
        b_whisper.clicked.connect(lambda: self._run_async(self.runtime.voice.warmup_whisper, lambda r: self._refresh_runtimes(json.dumps(r))))

        b_rag = QPushButton("Cache FastEmbed Model")
        b_rag.clicked.connect(lambda: self._run_async(self.runtime.rag.warmup_embeddings, lambda r: self._refresh_runtimes(json.dumps(r))))

        for b in (b_ollama, b_vs, b_whisper, b_rag):
            btns.addWidget(b)
        layout.addLayout(btns)

        self.runtime_status_box = QTextEdit()
        self.runtime_status_box.setReadOnly(True)
        self.runtime_status_box.setMaximumHeight(180)
        layout.addWidget(self.runtime_status_box)

        row_auto = QHBoxLayout()
        btn_run_auto = QPushButton("Run Selected Automation Now")
        btn_run_auto.setObjectName("PrimaryBtn")
        btn_run_auto.clicked.connect(self._on_run_selected_auto)
        row_auto.addWidget(btn_run_auto)
        row_auto.addStretch()
        layout.addLayout(row_auto)

        self.auto_table = QTableWidget(0, 5)
        self.auto_table.setHorizontalHeaderLabels(["Automation", "Master Agent", "Interval (min)", "Enabled", "Last Status"])
        self.auto_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.auto_table, 1)
        return page

    def _on_run_selected_auto(self) -> None:
        row = self.auto_table.currentRow()
        if row < 0:
            return
        name = self.auto_table.item(row, 0).text()
        self._run_async(lambda: self.runtime.scheduler.run_automation_now(name, use_llm=False), lambda _r: self._refresh_all_views())

    # =====================================================================
    # Refresh Helpers
    # =====================================================================
    def _refresh_telemetry(self) -> None:
        try:
            t = self.runtime.os_bridge.system_telemetry()
            self.telemetry_badge.setText(
                f"CPU: {t['cpu_percent']}% | RAM: {t['ram_used_gb']}/{t['ram_total_gb']} GB\nD: Free {t['disk_d_free_gb']} GB"
            )
        except Exception:
            pass

    def _collect_runtime_info(self, note: str = "") -> dict[str, Any]:
        return {
            "note": note,
            "telemetry": self.runtime.os_bridge.system_telemetry(),
            "ollama_running": self.runtime.ollama.is_running(timeout=0.3),
            "ollama_models": self.runtime.ollama.list_models(),
            "voice": self.runtime.voice.status(),
            "sellbird": self.runtime.sellbird.status(),
            "browser": self.runtime.browser.status(),
        }

    def _apply_runtime_info(self, info: dict[str, Any]) -> None:
        t = info.get("telemetry") or {}
        if t:
            self.telemetry_badge.setText(
                f"CPU: {t['cpu_percent']}% | RAM: {t['ram_used_gb']}/{t['ram_total_gb']} GB\nD: Free {t['disk_d_free_gb']} GB"
            )
        view = {k: v for k, v in info.items() if k != "telemetry"}
        self.runtime_status_box.setPlainText(json.dumps(view, indent=2))

    def _refresh_runtimes(self, note: str = "") -> None:
        self._apply_runtime_info(self._collect_runtime_info(note=note))

    def _refresh_all_views(self, include_probes: bool = True) -> None:
        if include_probes:
            self._refresh_telemetry()
            self._refresh_runtimes()

        # Agents
        agents = list(self.runtime.agents.values())
        self.agents_table.setRowCount(len(agents))
        for i, a in enumerate(agents):
            self.agents_table.setItem(i, 0, QTableWidgetItem(a.agent_id))
            self.agents_table.setItem(i, 1, QTableWidgetItem(a.name))
            self.agents_table.setItem(i, 2, QTableWidgetItem(a.model_tier))
            self.agents_table.setItem(i, 3, QTableWidgetItem(f"{a.domain} | Tools: {', '.join(a.tools.keys())}"))

        runs = self.runtime.db.get_agent_runs(25)
        self.runs_table.setRowCount(len(runs))
        for i, r in enumerate(runs):
            self.runs_table.setItem(i, 0, QTableWidgetItem(r["created_at"]))
            self.runs_table.setItem(i, 1, QTableWidgetItem(r["agent_id"]))
            self.runs_table.setItem(i, 2, QTableWidgetItem(r["status"]))
            self.runs_table.setItem(i, 3, QTableWidgetItem(r["model_used"]))
            self.runs_table.setItem(i, 4, QTableWidgetItem(f"{r['task_text']} -> {r['output_summary'][:120]}"))

        # ERP KPIs & Projects
        snap = self.runtime.db.dashboard_snapshot()
        fin = snap["finance"]
        self.kpi_label.setText(
            f"Clients: {snap['clients']}   |   Active Projects: {snap['projects_active']}   |   "
            f"Leads: {snap['leads_total']} (Pending Approval: {snap['leads_pending_approval']})   |   "
            f"Revenue: INR {fin['revenue_inr']:,.0f}   |   Pending Inv: INR {fin['pending_invoices_inr']:,.0f}   |   "
            f"KB Chunks: {snap['kb_chunks']}"
        )
        projs = self.runtime.db.list_projects()
        self.projects_table.setRowCount(len(projs))
        for i, p in enumerate(projs):
            self.projects_table.setItem(i, 0, QTableWidgetItem(str(p["id"])))
            self.projects_table.setItem(i, 1, QTableWidgetItem(p["name"]))
            self.projects_table.setItem(i, 2, QTableWidgetItem(p["client_company"]))
            self.projects_table.setItem(i, 3, QTableWidgetItem(f"{p['budget_inr']:,.0f}"))
            self.projects_table.setItem(i, 4, QTableWidgetItem(p["status"]))

        # Sellbird Leads
        leads = self.runtime.db.list_leads()
        self.leads_table.setRowCount(len(leads))
        for i, l in enumerate(leads):
            self.leads_table.setItem(i, 0, QTableWidgetItem(str(l["id"])))
            self.leads_table.setItem(i, 1, QTableWidgetItem(l["company"]))
            self.leads_table.setItem(i, 2, QTableWidgetItem(l["website"]))
            self.leads_table.setItem(i, 3, QTableWidgetItem(str(l["score"])))
            self.leads_table.setItem(i, 4, QTableWidgetItem(l["signals_json"]))
            self.leads_table.setItem(i, 5, QTableWidgetItem(l["stage"]))
            self.leads_table.setItem(i, 6, QTableWidgetItem(l["approval_status"]))

        # Automations
        autos = self.runtime.db.list_automations()
        self.auto_table.setRowCount(len(autos))
        for i, a in enumerate(autos):
            self.auto_table.setItem(i, 0, QTableWidgetItem(a["name"]))
            self.auto_table.setItem(i, 1, QTableWidgetItem(a["agent_id"]))
            self.auto_table.setItem(i, 2, QTableWidgetItem(str(a["interval_minutes"])))
            self.auto_table.setItem(i, 3, QTableWidgetItem("YES" if a["enabled"] else "NO"))
            self.auto_table.setItem(i, 4, QTableWidgetItem(f"{a['last_status']} ({a['last_run_at'] or 'never'})"))
