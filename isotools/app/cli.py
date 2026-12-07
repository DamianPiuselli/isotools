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
    cmd = [sys.executable, "-m", "streamlit", "run", str(app_path), *sys.argv[1:]]
    result = subprocess.run(cmd, check=False)
    raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
