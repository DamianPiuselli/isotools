"""
CLI entry point (`isotools-app`) to launch the local Streamlit IRMS workbench.
"""

import subprocess
import sys
from pathlib import Path


def main() -> None:
    """Launches the isotools interactive Streamlit workbench locally."""
    try:
        import streamlit  # noqa: F401
    except ImportError:
        print(
            "Streamlit is required for the local workbench. Install the optional extra:\n  pip install 'isotools[app]'",
            file=sys.stderr,
        )
        raise SystemExit(1) from None

    app_path = Path(__file__).with_name("streamlit_app.py")
    user_args = list(sys.argv[1:])
    default_theme_flags = {
        "--theme.base": "light",
        "--theme.primaryColor": "#0F766E",
        "--theme.backgroundColor": "#F8FAFC",
        "--theme.secondaryBackgroundColor": "#EEF2F6",
        "--theme.textColor": "#0F172A",
    }
    theme_args: list[str] = []
    for flag, val in default_theme_flags.items():
        if not any(a == flag or a.startswith(f"{flag}=") for a in user_args):
            theme_args.append(f"{flag}={val}")

    cmd = [sys.executable, "-m", "streamlit", "run", str(app_path), *theme_args, *user_args]
    result = subprocess.run(cmd, check=False)
    raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
