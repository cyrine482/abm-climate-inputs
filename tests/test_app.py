"""Smoke tests: every Streamlit page renders without an exception."""

from pathlib import Path

import pytest

st_testing = pytest.importorskip("streamlit.testing.v1")
APP = Path(__file__).resolve().parents[1] / "app"
PAGES = [APP / "Home.py", *sorted((APP / "pages").glob("*.py"))]


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.stem)
def test_page_renders(page, synthetic_project, monkeypatch):
    monkeypatch.setenv("CLIMPIPE_CONFIG", str(synthetic_project))
    monkeypatch.syspath_prepend(str(APP))
    at = st_testing.AppTest.from_file(str(page), default_timeout=60).run()
    assert not at.exception, at.exception


def test_run_button_executes_step(synthetic_project, monkeypatch):
    """Clicking 'Run' on the Layers & SDM page runs align-layers through the CLI subprocess."""
    monkeypatch.setenv("CLIMPIPE_CONFIG", str(synthetic_project))
    monkeypatch.syspath_prepend(str(APP))
    at = st_testing.AppTest.from_file(str(APP / "pages" / "3_Layers_and_SDM.py"), default_timeout=300).run()
    btn = next(b for b in at.button if b.label.endswith("align-layers"))
    at = btn.click().run()
    assert not at.exception, at.exception
    assert any("finished" in s.value for s in at.success), [e.value for e in at.error]


def test_read_only_mode_disables_run(synthetic_project, monkeypatch):
    monkeypatch.setenv("CLIMPIPE_CONFIG", str(synthetic_project))
    monkeypatch.setenv("CLIMPIPE_READONLY", "1")
    monkeypatch.syspath_prepend(str(APP))
    at = st_testing.AppTest.from_file(str(APP / "pages" / "2_Process.py"), default_timeout=60).run()
    assert not at.exception
    runs = [b for b in at.button if b.label.startswith("▶ Run")]
    assert runs and all(b.disabled for b in runs)
