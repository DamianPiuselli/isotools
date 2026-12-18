"""
Streamlit AppTest smoke verification for the isotools CF-IRMS Workbench.
"""

from pathlib import Path

import pytest

st_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = st_testing.AppTest

APP_PATH = str(Path(__file__).resolve().parents[1] / "isotools" / "app" / "streamlit_app.py")

TAB_LABELS = [
    ":material/tune: 0. Method & import",
    ":material/checklist: 1. Triage & exclusions",
    ":material/auto_fix_high: 2. Pre-calibration",
    ":material/straighten: 3. Calibration & QA/QC",
    ":material/analytics: 4. Results & uncertainty",
    ":material/download: 5. Export & recipe",
]


def test_landing_page_renders_cleanly() -> None:
    """Workbench boots cleanly without data uploaded and exposes landing dropzone, template, and demo buttons."""
    at = AppTest.from_file(APP_PATH, default_timeout=30)
    at.run()
    assert not at.exception
    assert len(at.title) == 1
    assert "isotools" in at.title[0].value
    button_keys = {b.key for b in at.button if b.key}
    assert {"hero_demo_n", "hero_demo_o", "hero_demo_carb"} <= button_keys
    assert any("Drop your CF-IRMS sequence file" in u.label for u in at.get("file_uploader"))
    assert len(at.get("download_button")) >= 1


def test_guided_step_navigation_and_reset_home() -> None:
    """Guided Previous/Next step buttons and sidebar Reset/Home operate without exceptions."""
    at = AppTest.from_file(APP_PATH, default_timeout=30)
    at.run()
    at.button(key="hero_demo_n").click().run()
    assert not at.exception

    # Click Next on Tab 0 -> navigates cleanly to Tab 1
    at.button(key="nav_next_0").click().run()
    assert not at.exception
    assert at.session_state["active_tab"] == TAB_LABELS[1]

    # Click Previous on Tab 1 -> navigates cleanly back to Tab 0
    at.button(key="nav_prev_1").click().run()
    assert not at.exception
    assert at.session_state["active_tab"] == TAB_LABELS[0]

    # Click Close sequence / Home -> clears data and returns to landing page
    at.button(key="sidebar_reset_home").click().run()
    assert not at.exception
    assert at.session_state["data_bytes"] is None
    assert {"hero_demo_n", "hero_demo_o", "hero_demo_carb"} <= {b.key for b in at.button if b.key}


@pytest.mark.parametrize("demo_key", ["hero_demo_n", "hero_demo_o", "hero_demo_carb"])
def test_demos_and_all_dynamic_tabs_execute_cleanly(demo_key: str) -> None:
    """Every built-in CF-IRMS demo loads and renders all 6 dynamic tabs with zero errors."""
    at = AppTest.from_file(APP_PATH, default_timeout=30)
    at.run()
    at.button(key=demo_key).click().run()
    assert not at.exception
    assert len(at.tabs) == 6

    for lbl in TAB_LABELS:
        at.session_state["active_tab"] = lbl
        at.run()
        assert not at.exception


def test_tab4_monte_carlo_and_tab5_export_smoke() -> None:
    """Monte Carlo runner (Tab 4) and cached Excel/HTML/TOML export generation (Tab 5) succeed."""
    at = AppTest.from_file(APP_PATH, default_timeout=30)
    at.run()
    at.button(key="hero_demo_n").click().run()
    assert not at.exception

    # Tab 4: open Results & Uncertainty and trigger Monte Carlo
    at.session_state["active_tab"] = TAB_LABELS[4]
    at.run()
    assert not at.exception
    mc_btn = [b for b in at.button if "Monte Carlo" in b.label]
    assert len(mc_btn) == 1
    mc_btn[0].click().run()
    assert not at.exception
    assert at.session_state["mc_result"] is not None

    # Tab 5: open Export & Recipe and verify code preview renders cleanly
    at.session_state["active_tab"] = TAB_LABELS[5]
    at.run()
    assert not at.exception
    assert len(at.code) == 1
    assert 'system = "d15n"' in at.code[0].value
