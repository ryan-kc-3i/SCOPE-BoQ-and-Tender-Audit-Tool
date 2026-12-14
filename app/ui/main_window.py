from __future__ import annotations
import sys, traceback, os
from pathlib import Path
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFileDialog, QMessageBox,
    QTabBar, QTableWidget, QTableWidgetItem, QHeaderView, QTextBrowser, QFrame, QLineEdit, QComboBox, QProgressBar, QAbstractItemView,
    QInputDialog, QStackedWidget, QSplitter, QCheckBox, QDialog, QFormLayout, QDialogButtonBox, QTextEdit, QDoubleSpinBox, QSpinBox, QTabWidget, QListWidget)
from PySide6.QtCore import Qt, QThread, Signal, QSize
from PySide6.QtGui import QIcon, QPixmap, QFont
from html import escape
from ..version import APP_NAME, FULL_NAME, VERSION
from ..paths import resource_root, user_data_dir
from ..core.audit import run_audit, CATEGORIES
from ..core.tender import evaluate_tenders
from ..core.reporting import export_audit_excel, export_audit_pdf, export_tender_excel, export_tender_pdf
from ..core import licensing

ROOT = resource_root()
CCY = ["RWF", "USD", "EUR", "GBP", "KES", "UGX", "TZS"]
SEV_COL = {"High": "#B42318", "Medium": "#B54708", "Low": "#475467"}

STYLE = """
* { font-family: 'Segoe UI','SF Pro Text','Helvetica Neue',Arial,sans-serif; font-size: 13px; color:#101828; }
QMainWindow, QWidget#page { background:#FAFAFA; }
QFrame#card { background:#FFFFFF; border:1px solid #E4E7EC; border-radius:14px; }
QFrame#bigCard { background:#FFFFFF; border:1px solid #D0D5DD; border-radius:18px; }
QFrame#bigCard:hover { border:1px solid #101828; }
QLabel#brand { font-size:20px; font-weight:700; letter-spacing:3px; }
QLabel#tag { color:#667085; font-size:11px; }
QLabel#h1 { font-size:34px; font-weight:700; letter-spacing:6px; }
QLabel#h2 { font-size:22px; font-weight:650; }
QLabel#cardTitle { font-size:20px; font-weight:650; }
QLabel#muted { color:#667085; }
QLabel#chip { background:#F2F4F7; border-radius:10px; padding:4px 10px; font-weight:600; }
QPushButton { background:#FFFFFF; border:1px solid #D0D5DD; border-radius:9px; padding:8px 16px; }
QPushButton:hover { background:#F2F4F7; }
QPushButton:disabled { color:#98A2B3; background:#F9FAFB; }
QPushButton#primary { background:#101828; color:#FFFFFF; border:1px solid #101828; font-weight:600; }
QPushButton#primary:hover { background:#344054; } QPushButton#primary:disabled { background:#98A2B3; color:#FFFFFF; }
QPushButton#link { border:none; background:transparent; color:#475467; padding:4px 8px; }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTextEdit { background:#FFFFFF; border:1px solid #D0D5DD; border-radius:8px; padding:6px 10px; }
QTableWidget { background:#FFFFFF; border:1px solid #E4E7EC; border-radius:10px; gridline-color:#F2F4F7; alternate-background-color:#FCFCFD; selection-background-color:#E4E7EC; selection-color:#101828; }
QHeaderView::section { background:#F9FAFB; border:none; border-bottom:1px solid #E4E7EC; padding:8px; font-weight:600; color:#475467; }
QTabBar::tab { background:transparent; padding:8px 14px; border-bottom:2px solid transparent; color:#667085; }
QTabBar::tab:selected { color:#101828; border-bottom:2px solid #101828; font-weight:600; }
QTabWidget::pane { border:none; }
QProgressBar { border:none; background:#EAECF0; border-radius:4px; height:8px; text-align:center; color:transparent; }
QProgressBar::chunk { background:#101828; border-radius:4px; }
QTextBrowser { background:#FFFFFF; border:1px solid #E4E7EC; border-radius:10px; padding:10px; }
"""

def card(name="card"):
    f = QFrame(); f.setObjectName(name); return f

def make_table(headers):
    t = QTableWidget(0, len(headers)); t.setHorizontalHeaderLabels(headers); t.setAlternatingRowColors(True)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows); t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setWordWrap(True); t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive); t.horizontalHeader().setStretchLastSection(True)
    t.verticalHeader().setVisible(False); t.setShowGrid(False); return t

def fill_table(table, rows, widths=None):
    table.setSortingEnabled(False); table.setRowCount(0)
    for row in rows:
        i = table.rowCount(); table.insertRow(i)
        for c, v in enumerate(row):
            if isinstance(v, float): v = f"{v:,.2f}"
            it = QTableWidgetItem("" if v is None else str(v))
            if isinstance(v, (int, float)): it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            table.setItem(i, c, it)
    if widths:
        for c, w in enumerate(widths): table.setColumnWidth(c, w)
    table.resizeRowsToContents()

class Worker(QThread):
    progress = Signal(str, int); done = Signal(object); failed = Signal(str)
    def __init__(self, fn, *a, **k):
        super().__init__(); self.fn, self.a, self.k = fn, a, k
    def run(self):
        try: self.done.emit(self.fn(*self.a, progress=lambda m, p: self.progress.emit(m, p), **self.k))
        except Exception as e:
            self.failed.emit(f"{e}\n\n{traceback.format_exc(limit=3)}")

class CommercialDialog(QDialog):
    def __init__(self, parent, name, data):
        super().__init__(parent); self.setWindowTitle(f"Commercial details \u2014 {name}"); self.resize(520, 520)
        f = QFormLayout(self)
        self.tax = QComboBox(); self.tax.addItems(["Not stated", "Tax included", "Tax excluded"]); self.tax.setCurrentIndex({None: 0, True: 1, False: 2}[data.get("tax_included")])
        self.rate = QDoubleSpinBox(); self.rate.setRange(0, 100); self.rate.setValue(data.get("tax_rate_pct") or 0); self.rate.setSuffix(" %")
        self.disc = QDoubleSpinBox(); self.disc.setRange(0, 100); self.disc.setValue(data.get("discount_pct") or 0); self.disc.setSuffix(" %")
        self.valid = QSpinBox(); self.valid.setRange(0, 1000); self.valid.setValue(data.get("validity_days") or 0); self.valid.setSuffix(" days")
        self.ccy = QComboBox(); self.ccy.addItems([""] + CCY); self.ccy.setCurrentText(data.get("currency") or "")
        self.txt = {}
        for k, label in (("qualifications", "Qualifications"), ("exclusions", "Exclusions"), ("deviations", "Deviations"), ("alternatives", "Alternative offers")):
            t = QTextEdit(); t.setPlainText(data.get(k, "")); t.setFixedHeight(60); self.txt[k] = t
        for lab, w in (("Tax treatment", self.tax), ("Tax rate", self.rate), ("Discount", self.disc), ("Bid validity", self.valid), ("Bid currency", self.ccy)): f.addRow(lab, w)
        for k, label in (("qualifications", "Qualifications"), ("exclusions", "Exclusions"), ("deviations", "Deviations"), ("alternatives", "Alternative offers")): f.addRow(label, self.txt[k])
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel); bb.accepted.connect(self.accept); bb.rejected.connect(self.reject); f.addRow(bb)
    def values(self):
        d = {"tax_included": {0: None, 1: True, 2: False}[self.tax.currentIndex()], "tax_rate_pct": self.rate.value() or None, "discount_pct": self.disc.value() or None,
             "validity_days": self.valid.value() or None, "currency": self.ccy.currentText() or None}
        d.update({k: t.toPlainText() for k, t in self.txt.items()}); return d

class MainWindow(QMainWindow):
    def __init__(self, licence_status=None):
        super().__init__(); self.setWindowTitle(f"{APP_NAME} \u2014 {FULL_NAME}"); self.resize(1360, 880)
        ico = ROOT / "assets" / "scope.ico"
        if ico.exists(): self.setWindowIcon(QIcon(str(ico)))
        self.audit_result = None; self.tender_result = None; self.bidders = []; self.commercial = {}; self.drawings = []; self.workers = []
        central = QWidget(); central.setObjectName("page"); outer = QVBoxLayout(central); outer.setContentsMargins(28, 18, 28, 14); outer.setSpacing(12)
        outer.addLayout(self._header())
        self.stack = QStackedWidget(); outer.addWidget(self.stack, 1)
        self.stack.addWidget(self._home()); self.stack.addWidget(self._audit_page()); self.stack.addWidget(self._tender_page()); self.stack.addWidget(self._locked_page())
        foot = QLabel(f"{APP_NAME} {VERSION}  \u00b7  All BOQ and drawing processing happens on this computer"); foot.setObjectName("tag"); outer.addWidget(foot)
        self.setCentralWidget(central); self.setStyleSheet(STYLE)
        if licence_status is not None and not licence_status.allowed:
            self.lock_msg.setText(licence_status.message); self.stack.setCurrentIndex(3); self.home_btn.hide()

    def _header(self):
        h = QHBoxLayout(); logo = QLabel(); pm = QPixmap(str(ROOT / "assets" / "scope_emblem_transparent.png"))
        logo.setPixmap(pm.scaled(34, 34, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)); h.addWidget(logo)
        col = QVBoxLayout(); col.setSpacing(0); b = QLabel(APP_NAME); b.setObjectName("brand"); t = QLabel(FULL_NAME); t.setObjectName("tag"); col.addWidget(b); col.addWidget(t); h.addLayout(col); h.addStretch()
        self.home_btn = QPushButton("\u2302  Home"); self.home_btn.setObjectName("link"); self.home_btn.clicked.connect(lambda: self.stack.setCurrentIndex(0)); h.addWidget(self.home_btn)
        about = QPushButton("About"); about.setObjectName("link"); about.clicked.connect(self._about); h.addWidget(about); return h

    def _home(self):
        p = QWidget(); l = QVBoxLayout(p); l.addStretch(1)
        logo = QLabel(); logo.setAlignment(Qt.AlignmentFlag.AlignCenter); logo.setPixmap(QPixmap(str(ROOT / "assets" / "scope_emblem_transparent.png")).scaled(120, 120, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)); l.addWidget(logo)
        t = QLabel(APP_NAME); t.setObjectName("h1"); t.setAlignment(Qt.AlignmentFlag.AlignCenter); l.addWidget(t)
        s = QLabel(FULL_NAME); s.setObjectName("muted"); s.setAlignment(Qt.AlignmentFlag.AlignCenter); l.addWidget(s)
        v = QLabel(f"Version {VERSION}"); v.setObjectName("tag"); v.setAlignment(Qt.AlignmentFlag.AlignCenter); l.addWidget(v); l.addSpacing(26)
        row = QHBoxLayout(); row.addStretch()
        for title, body, idx in (("BOQ Audit", "Check a Bill of Quantities for miscalculations, rate and description problems, missing items and matters for review.", 1),
                                 ("Tender Evaluation", "Compare 2\u201310 bidders: rates, completeness, pricing risks, commercial terms and cost drivers.", 2)):
            c = card("bigCard"); c.setFixedSize(430, 230); cv = QVBoxLayout(c); cv.setContentsMargins(28, 26, 28, 24)
            a = QLabel(title); a.setObjectName("cardTitle"); d = QLabel(body); d.setObjectName("muted"); d.setWordWrap(True)
            btn = QPushButton(f"Start {title}  \u2192"); btn.setObjectName("primary"); btn.clicked.connect(lambda _=False, i=idx: self.stack.setCurrentIndex(i))
            cv.addWidget(a); cv.addWidget(d); cv.addStretch(); cv.addWidget(btn); row.addWidget(c); row.addSpacing(22)
        row.addStretch(); l.addLayout(row); l.addStretch(2); return p

    def _locked_page(self):
        p = QWidget(); l = QVBoxLayout(p); l.addStretch(); logo = QLabel(); logo.setAlignment(Qt.AlignmentFlag.AlignCenter); logo.setPixmap(QPixmap(str(ROOT / "assets" / "scope_emblem_transparent.png"))); l.addWidget(logo)
        t = QLabel("Upgrade required"); t.setObjectName("h2"); t.setAlignment(Qt.AlignmentFlag.AlignCenter); l.addWidget(t)
        self.lock_msg = QLabel(""); self.lock_msg.setWordWrap(True); self.lock_msg.setAlignment(Qt.AlignmentFlag.AlignCenter); self.lock_msg.setObjectName("muted"); l.addWidget(self.lock_msg); l.addStretch(); return p

    def _about(self):
        QMessageBox.about(self, f"About {APP_NAME}", f"<h3>{APP_NAME}</h3><p>{FULL_NAME}</p><p>Version {VERSION}</p><p>Professional Quantity Surveying software. BOQs, drawings and reports are processed locally and are never uploaded. Only licence and time verification may use the internet.</p>")

    # ------------------------------------------------------------------ audit
    def _audit_page(self):
        p = QWidget(); l = QVBoxLayout(p); l.setSpacing(10)
        t = QLabel("BOQ Audit"); t.setObjectName("h2"); l.addWidget(t)
        box = card(); bv = QVBoxLayout(box); r1 = QHBoxLayout()
        self.audit_path = QLineEdit(); self.audit_path.setPlaceholderText("Choose an Excel or searchable-PDF BOQ (the original file is never modified)\u2026")
        b = QPushButton("Choose BOQ"); b.clicked.connect(self._choose_audit_file)
        self.run_audit_btn = QPushButton("Run audit  \u2192"); self.run_audit_btn.setObjectName("primary"); self.run_audit_btn.clicked.connect(self._run_audit)
        r1.addWidget(self.audit_path, 1); r1.addWidget(b); r1.addWidget(self.run_audit_btn); bv.addLayout(r1)
        r2 = QHBoxLayout(); self.draw_lbl = QLabel("Optional drawings (text-based PDF or DXF): none"); self.draw_lbl.setObjectName("muted")
        bd = QPushButton("Add drawings"); bd.clicked.connect(self._choose_drawings); bc = QPushButton("Clear"); bc.clicked.connect(self._clear_drawings)
        self.ccy = QComboBox(); self.ccy.addItems(CCY); r2.addWidget(self.draw_lbl, 1); r2.addWidget(bd); r2.addWidget(bc); r2.addWidget(QLabel("Currency")); r2.addWidget(self.ccy); bv.addLayout(r2)
        self.a_stage = QLabel(""); self.a_stage.setObjectName("muted"); self.a_bar = QProgressBar(); self.a_bar.setRange(0, 100); self.a_stage.hide(); self.a_bar.hide(); bv.addWidget(self.a_stage); bv.addWidget(self.a_bar); l.addWidget(box)
        self.a_chips = QHBoxLayout(); self.a_summary = QLabel("Choose a BOQ to begin."); self.a_summary.setObjectName("muted"); self.a_chips.addWidget(self.a_summary); self.a_chips.addStretch(); l.addLayout(self.a_chips)
        self.a_tabs = QTabBar(); self.a_tabs.setExpanding(False)
        for n in ["All"] + CATEGORIES: self.a_tabs.addTab(n)
        self.a_tabs.currentChanged.connect(self._filter_findings); l.addWidget(self.a_tabs)
        split = QSplitter(Qt.Orientation.Vertical)
        self.a_table = make_table(["Severity", "Category", "Worksheet", "Row", "Item", "What needs attention"]); self.a_table.itemSelectionChanged.connect(self._show_detail); split.addWidget(self.a_table)
        self.a_detail = QTextBrowser(); self.a_detail.setHtml("<span style='color:#667085'>Select a finding to read the full explanation here.</span>"); split.addWidget(self.a_detail); split.setSizes([420, 220]); l.addWidget(split, 1)
        bot = QHBoxLayout(); bot.addStretch(); self.a_xl = QPushButton("Export Excel report"); self.a_pdf = QPushButton("Export PDF report")
        for b in (self.a_xl, self.a_pdf): b.setEnabled(False); bot.addWidget(b)
        self.a_xl.clicked.connect(lambda: self._export(self.audit_result, export_audit_excel, "SCOPE_BOQ_Audit.xlsx", "Excel workbook (*.xlsx)"))
        self.a_pdf.clicked.connect(lambda: self._export(self.audit_result, export_audit_pdf, "SCOPE_BOQ_Audit.pdf", "PDF (*.pdf)")); l.addLayout(bot); return p

    def _choose_audit_file(self):
        p, _ = QFileDialog.getOpenFileName(self, "Select BOQ", "", "BOQ files (*.xlsx *.xlsm *.xls *.xml *.pdf)")
        if p: self.audit_path.setText(p)
    def _choose_drawings(self):
        ps, _ = QFileDialog.getOpenFileNames(self, "Select drawings", "", "Drawings (*.pdf *.dxf *.png *.jpg *.jpeg)")
        self.drawings = list(dict.fromkeys(self.drawings + ps)); self.draw_lbl.setText(f"Optional drawings (text-based PDF or DXF): {len(self.drawings)} selected")
    def _clear_drawings(self): self.drawings = []; self.draw_lbl.setText("Optional drawings (text-based PDF or DXF): none")

    def _busy(self, on, stage, bar, *btns):
        for b in btns: b.setEnabled(not on)
        stage.setVisible(on); bar.setVisible(on)
        if on: bar.setValue(0)

    def _run_audit(self):
        p = self.audit_path.text().strip()
        if not p or not Path(p).is_file(): QMessageBox.warning(self, "Select a file", "Please select an existing BOQ file."); return
        self._busy(True, self.a_stage, self.a_bar, self.run_audit_btn)
        w = Worker(run_audit, p, self.ccy.currentText(), drawings=list(self.drawings)); self.workers.append(w)
        w.progress.connect(lambda m, v: (self.a_stage.setText(m + "\u2026"), self.a_bar.setValue(v))); w.done.connect(self._audit_done); w.failed.connect(lambda e: self._fail("Audit failed", e, self.a_stage, self.a_bar, self.run_audit_btn)); w.start()

    def _fail(self, title, err, stage, bar, *btns):
        self._busy(False, stage, bar, *btns); QMessageBox.critical(self, title, err)

    def _audit_done(self, res):
        self._busy(False, self.a_stage, self.a_bar, self.run_audit_btn); self.audit_result = res; s = res["summary"]
        self.a_summary.setText(f"{s['file']}  \u00b7  {s['items']} items read  \u00b7  {s['findings']} findings  \u00b7  High {s['high']}  Medium {s['medium']}  Low {s['low']}")
        self.a_tabs.blockSignals(True)
        self.a_tabs.setTabText(0, f"All ({s['findings']})")
        for i, c in enumerate(CATEGORIES, 1): self.a_tabs.setTabText(i, f"{c} ({s['by_category'][c]})")
        self.a_tabs.setCurrentIndex(0); self.a_tabs.blockSignals(False)
        self._filter_findings(0); self.a_xl.setEnabled(True); self.a_pdf.setEnabled(True)
        if res["import"]["warnings"]: self.a_summary.setText(self.a_summary.text() + "  \u00b7  Import notes: " + " | ".join(res["import"]["warnings"]))
        if not res["findings"]: self.a_detail.setHtml("<b>No findings were raised for this BOQ.</b>")

    def _filter_findings(self, idx):
        if not self.audit_result: return
        cat = None if idx == 0 else CATEGORIES[idx - 1]; self._shown = [f for f in self.audit_result["findings"] if cat is None or f["category"] == cat]
        fill_table(self.a_table, [[f["severity"], f["category"], f["sheet"] + (" (hidden)" if f.get("hidden_sheet") else ""), f["row"], (f["description"] or "")[:90], f["title"]] for f in self._shown], [80, 160, 150, 60, 330, 330])
        for r, f in enumerate(self._shown): self.a_table.item(r, 0).setForeground(Qt.GlobalColor.black); 
        for r, f in enumerate(self._shown):
            from PySide6.QtGui import QColor
            self.a_table.item(r, 0).setForeground(QColor(SEV_COL[f["severity"]]))

    def _show_detail(self):
        r = self.a_table.currentRow()
        if r < 0 or r >= len(getattr(self, "_shown", [])): return
        f = self._shown[r]; rel = f.get("related")
        h = f"<h3 style='margin:0'>{escape(f['title'])}</h3><p style='color:{SEV_COL[f['severity']]}'><b>{f['severity']}</b> &middot; {escape(f['category'])} &middot; {escape(f['id'])}</p>"
        h += f"<p><b>Location:</b> {escape(f['location'])}{' &middot; <i>hidden worksheet</i>' if f.get('hidden_sheet') else ''}</p>"
        if f["description"]: h += f"<p><b>Item:</b> {escape(f['item_no'])} {escape(f['description'])}</p>"
        if rel: h += f"<p><b>Related item:</b> {escape(rel['sheet'])}, row {rel['row']} &mdash; {escape(rel['description'])}</p>"
        h += f"<p><b>Why it was flagged</b><br>{escape(f['why'])}</p><p><b>What to check</b><br>{escape(f['check'])}</p>"
        if f.get("reference"): h += f"<p><b>Measurement-rule reference</b><br>{escape(f['reference'])}</p>"
        self.a_detail.setHtml(h)

    def _export(self, res, fn, default, filt):
        if not res: return
        p, _ = QFileDialog.getSaveFileName(self, "Export report", default, filt)
        if p:
            try: fn(res, p); QMessageBox.information(self, "Export complete", f"Report saved locally:\n{p}")
            except Exception as e: QMessageBox.critical(self, "Export failed", str(e))

    # ------------------------------------------------------------------ tender
    def _tender_page(self):
        p = QWidget(); l = QVBoxLayout(p); l.setSpacing(10)
        t = QLabel("Tender Evaluation"); t.setObjectName("h2"); l.addWidget(t)
        box = card(); bv = QVBoxLayout(box); r = QHBoxLayout()
        add = QPushButton("\uff0b Add bidder BOQ"); add.setObjectName("primary"); add.clicked.connect(self._add_bidders)
        rem = QPushButton("Remove"); rem.clicked.connect(self._remove_bidder); com = QPushButton("Commercial details\u2026"); com.clicked.connect(self._edit_commercial)
        self.t_basis = QComboBox(); self.t_basis.addItems(["Compare ex-tax (where stated)", "Compare tax-inclusive (where stated)"]); self.t_arith = QCheckBox("Apply arithmetic corrections (qty \u00d7 rate)")
        self.t_ccy = QComboBox(); self.t_ccy.addItems(CCY)
        for w in (add, rem, com): r.addWidget(w)
        r.addStretch(); r.addWidget(self.t_basis); r.addWidget(self.t_arith); r.addWidget(self.t_ccy); bv.addLayout(r)
        self.bid_table = make_table(["Bidder", "File", "Type"]); self.bid_table.setMaximumHeight(120); bv.addWidget(self.bid_table)
        rr = QHBoxLayout(); self.t_stage = QLabel(""); self.t_stage.setObjectName("muted"); self.t_bar = QProgressBar(); self.t_bar.setRange(0, 100); self.t_stage.hide(); self.t_bar.hide()
        self.run_tender_btn = QPushButton("Evaluate bids  \u2192"); self.run_tender_btn.setObjectName("primary"); self.run_tender_btn.clicked.connect(self._run_tender)
        rr.addWidget(self.t_stage, 1); rr.addWidget(self.run_tender_btn); bv.addLayout(rr); bv.addWidget(self.t_bar); l.addWidget(box)
        self.t_summary = QTextBrowser(); self.t_summary.setMaximumHeight(150); self.t_summary.setHtml("<span style='color:#667085'>Add at least two bidders (2\u201310). SCOPE supports evaluation; it does not decide contract award.</span>"); l.addWidget(self.t_summary)
        self.t_tabs = QTabWidget(); self.t_tables = {}
        specs = {"Risk register": ["ID", "Bidder", "Area", "Severity", "Issue", "Recommended action"], "Bid comparison": ["Item", "Unit", "Match", "Rate spread %", "Qty spread %"],
                 "Cost drivers": ["Bidder", "Item", "Rate effect", "Quantity effect", "Total difference"], "Reconciliation": ["Bidder", "Total diff.", "Rate effect", "Qty effect", "Recorded amt diff.", "Missing qty/rate", "Bidder-only", "Benchmark-only", "Residual"],
                 "Normalised bids": ["Bidder", "As submitted", "Adjustments", "Normalised total", "Rank"], "Rate outliers": ["Bidder", "Item", "Rate", "Median", "Deviation %", "Direction"],
                 "Unbalanced pricing": ["Bidder", "Indicator", "Detail", "Suggested action"], "Missing / unpriced": ["Type", "Bidder", "Item", "Sheet", "Row"],
                 "Description changes": ["Bidder", "Reference", "Bidder text", "Reason"], "Commercial": ["Bidder", "Area", "Severity", "Detail"], "Related quantities": ["Rule", "Bidder", "Item A / Qty", "Item B / Qty", "Gap %", "Flag"],
                 "Arithmetic": ["Bidder", "Sheet", "Row", "Description", "Recorded", "Calculated", "Difference"], "Unmatched": ["Bidder", "Sheet", "Row", "Description", "Unit", "Qty", "Rate"]}
        for name, hdr in specs.items(): tb = make_table(hdr); self.t_tables[name] = tb; self.t_tabs.addTab(tb, name)
        l.addWidget(self.t_tabs, 1)
        bot = QHBoxLayout(); bot.addStretch(); self.t_xl = QPushButton("Export full Excel evaluation"); self.t_pdf = QPushButton("Export PDF summary")
        for b in (self.t_xl, self.t_pdf): b.setEnabled(False); bot.addWidget(b)
        self.t_xl.clicked.connect(lambda: self._export(self.tender_result, export_tender_excel, "SCOPE_Tender_Evaluation.xlsx", "Excel workbook (*.xlsx)"))
        self.t_pdf.clicked.connect(lambda: self._export(self.tender_result, export_tender_pdf, "SCOPE_Tender_Summary.pdf", "PDF (*.pdf)")); l.addLayout(bot); return p

    def _add_bidders(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Select bidder BOQs", "", "BOQ files (*.xlsx *.xlsm *.xls *.xml *.pdf)")
        for p in paths:
            if any(x["path"] == p for x in self.bidders): continue
            d = f"Bidder {len(self.bidders)+1}"; name, ok = QInputDialog.getText(self, "Bidder name", "Enter bidder/company name:", text=d)
            self.bidders.append({"name": (name.strip() if ok else d) or d, "path": p})
        self._refresh_bidders()
    def _refresh_bidders(self): fill_table(self.bid_table, [[b["name"], b["path"], Path(b["path"]).suffix.upper().lstrip(".")] for b in self.bidders], [200, 600, 60])
    def _remove_bidder(self):
        r = self.bid_table.currentRow()
        if 0 <= r < len(self.bidders): self.commercial.pop(self.bidders.pop(r)["name"], None); self._refresh_bidders()
    def _edit_commercial(self):
        r = self.bid_table.currentRow()
        if r < 0 or r >= len(self.bidders): QMessageBox.information(self, "Select a bidder", "Select a bidder row first."); return
        n = self.bidders[r]["name"]; d = CommercialDialog(self, n, self.commercial.get(n, {}))
        if d.exec(): self.commercial[n] = d.values()

    def _run_tender(self):
        if len(self.bidders) < 2: QMessageBox.warning(self, "Add bidders", "Select at least two bidder BOQs."); return
        if len(self.bidders) > 10: QMessageBox.warning(self, "Too many bidders", "SCOPE supports up to ten bidders."); return
        self._busy(True, self.t_stage, self.t_bar, self.run_tender_btn)
        opts = {"basis": "tax_exclusive" if self.t_basis.currentIndex() == 0 else "tax_inclusive", "apply_arithmetic_corrections": self.t_arith.isChecked(), "base_currency": self.t_ccy.currentText()}
        w = Worker(evaluate_tenders, list(self.bidders), self.t_ccy.currentText(), commercial=dict(self.commercial), options=opts); self.workers.append(w)
        w.progress.connect(lambda m, v: (self.t_stage.setText(m + "\u2026"), self.t_bar.setValue(v))); w.done.connect(self._tender_done); w.failed.connect(lambda e: self._fail("Evaluation failed", e, self.t_stage, self.t_bar, self.run_tender_btn)); w.start()

    def _tender_done(self, r):
        self._busy(False, self.t_stage, self.t_bar, self.run_tender_btn); self.tender_result = r; s = r["summary"]; T = self.t_tables
        lines = "".join(f"<tr><td>{escape(b['bidder'])}</td><td align=right>{b['total']:,.2f}</td><td align=right>{b['difference_vs_lowest']:,.2f}</td></tr>" for b in r["bidders"])
        self.t_summary.setHtml(f"<b>Evaluation summary</b> &middot; benchmark: {escape(s['benchmark_bidder'])} (lowest calculated total, not an award recommendation)<table cellspacing=6><tr><th align=left>Bidder</th><th>Calculated total</th><th>vs lowest</th></tr>{lines}</table>"
                               f"Risks: High {s['risks_high']}, Medium {s['risks_medium']}, Low {s['risks_low']} &middot; Missing {s['missing_items']} &middot; Unpriced {s['unpriced_items']} &middot; Outliers {s['rate_outliers']}<br><span style='color:#667085'>{escape(r['limitations'])}</span>")
        fill_table(T["Risk register"], [[x["id"], x["bidder"], x["area"], x["severity"], x["issue"], x["action"]] for x in r["risk_register"]], [60, 100, 100, 70, 520, 320])
        fill_table(T["Bid comparison"], [[x["description"], x["unit"], x["match_confidence"], x["rate_spread_pct"], x["quantity_spread_pct"]] for x in r["comparisons"]], [500, 60, 110, 100, 100])
        fill_table(T["Cost drivers"], [[x["bidder"], x["item"], x["rate_effect"], x["quantity_effect"], x["total_difference"]] for x in r["cost_drivers"]], [110, 500, 120, 120, 130])
        fill_table(T["Reconciliation"], [[x["bidder"], x["total_difference"], x["rate_effect"], x["quantity_effect"], x["recorded_amount_differences"], x["items_missing_quantity_or_rate"], x["bidder_only_items"], x["benchmark_only_items"], x["residual"]] for x in r["reconciliation"]])
        fill_table(T["Normalised bids"], [[n["bidder"], n["as_submitted"], "; ".join(f"{a['type']} {a['amount']:,.2f}" for a in n["adjustments"]) or "none", n["normalised_total"], n["rank_by_total"]] for n in r["normalised"]], [140, 140, 500, 140, 60])
        fill_table(T["Rate outliers"], [[x["bidder"], x["item"], x["rate"], x["median_rate"], x["deviation_pct"], x["direction"]] for x in r["rate_outliers"]], [110, 450, 100, 100, 100, 130])
        fill_table(T["Unbalanced pricing"], [[x["bidder"], x["indicator"], x["detail"], x["action"]] for x in r["unbalanced"]], [110, 220, 450, 350])
        fill_table(T["Missing / unpriced"], [["Missing", x["bidder"], x["item"], x["sheet"], x["row"]] for x in r["missing_items"]] + [["Unpriced", x["bidder"], x["item"], x["sheet"], x["row"]] for x in r["unpriced_items"]], [90, 110, 560, 120, 60])
        fill_table(T["Description changes"], [[x["bidder"], x["reference"], x["bidder_text"], x["reason"]] for x in r["description_changes"]], [110, 400, 400, 250])
        fill_table(T["Commercial"], [[x["bidder"], x["area"], x["severity"], x["detail"]] for x in r["commercial_flags"]], [110, 140, 80, 700])
        lq = [[x["rule"], b, f"{v['item_a']} / {v['qty_a']:g}", f"{v['item_b']} / {v['qty_b']:g}", v["gap_pct"], "Review" if x["flagged"] else ""] for x in r["linked_quantities"] for b, v in x["bidders"].items()]
        fill_table(T["Related quantities"], lq)
        fill_table(T["Arithmetic"], [[x["bidder"], x["sheet"], x["row"], x["description"], x["recorded_amount"], x["calculated_amount"], x["difference"]] for x in r["arithmetic"]])
        fill_table(T["Unmatched"], [[x["bidder"], x["sheet"], x["row"], x["description"], x["unit"], x["quantity"], x["rate"]] for x in r["unmatched"]])
        self.t_xl.setEnabled(True); self.t_pdf.setEnabled(True)


def launch():
    app = QApplication.instance() or QApplication(sys.argv)
    log = user_data_dir() / "scope_error.log"
    def hook(et, ev, tb):
        log.write_text("".join(traceback.format_exception(et, ev, tb))); QMessageBox.critical(None, "SCOPE", f"An unexpected error occurred. Details were saved to:\n{log}")
    sys.excepthook = hook
    mgr = licensing.LicenceManager(ROOT / "scope_licence.json", user_data_dir() / "licence_state.json", time_fetcher=licensing.http_time_fetcher())
    status = mgr.check(); w = MainWindow(status); w.show(); sys.exit(app.exec())
