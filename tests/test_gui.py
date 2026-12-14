import os, time
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from pathlib import Path
import pytest
pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication, QMessageBox
from app.ui.main_window import MainWindow
from app.core.licensing import Status
BASE = Path(__file__).resolve().parents[1] / "sample_data"

@pytest.fixture(scope="module")
def app(): return QApplication.instance() or QApplication([])
def wait(app, cond, t=90):
    t0 = time.time()
    while not cond() and time.time() - t0 < t: app.processEvents(); time.sleep(0.03)
    assert cond()

def test_home_has_two_primary_options_and_branding(app):
    w = MainWindow(); w.show(); texts = [b.text() for b in w.findChildren(type(w.home_btn))]
    assert any("Start BOQ Audit" in t for t in texts) and any("Start Tender Evaluation" in t for t in texts)
    assert "SCOPE" in w.windowTitle() and not w.windowIcon().isNull()

def test_audit_flow_progress_and_detail_panel(app):
    w = MainWindow(); w.show(); w.audit_path.setText(str(BASE / "SCOPE_Test_Audit_Deliberate_Errors.xlsx")); w._run_audit()
    wait(app, lambda: w.audit_result is not None); assert w.a_table.rowCount() == w.audit_result["summary"]["findings"] and w.a_xl.isEnabled()
    w.a_table.selectRow(2); app.processEvents(); html = w.a_detail.toPlainText(); assert "Why it was flagged" in html and "What to check" in html
    w.a_tabs.setCurrentIndex(5); assert w.a_table.rowCount() == w.audit_result["summary"]["by_category"]["Review Warnings"]

def test_audit_error_does_not_crash(app, monkeypatch):
    shown = []; monkeypatch.setattr(QMessageBox, "critical", staticmethod(lambda *a: shown.append(a)))
    w = MainWindow(); w.show(); bad = BASE / "README.md"; w.audit_path.setText(str(bad)); w._run_audit(); wait(app, lambda: shown); assert w.run_audit_btn.isEnabled()

def test_tender_flow(app):
    w = MainWindow(); w.show(); w.bidders = [{"name": n, "path": str(BASE / f"Sample_Bidder_{n}.xlsx")} for n in "ABCD"]; w._refresh_bidders(); w._run_tender()
    wait(app, lambda: w.tender_result is not None); assert w.t_tables["Cost drivers"].rowCount() > 0 and w.t_xl.isEnabled()

def test_locked_screen_when_licence_blocks(app):
    w = MainWindow(Status("EXPIRED", False, "upgrade needed")); assert w.stack.currentIndex() == 3 and "upgrade" in w.lock_msg.text()
