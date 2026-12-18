"""Inspect recent Project A tool calls & traces captured in Arize Phoenix.

Prerequisites:
    1. Start Phoenix:  start_phoenix.bat  (http://127.0.0.1:6006)
    2. Start ADK UI:   start_adk.bat      (http://127.0.0.1:8000)
    3. Chat with the agent at least once so traces appear in Phoenix.
    4. Run this script:
           .venv\\Scripts\\python.exe evals\\run_tool_eval.py
"""

from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / "account_creation_agent" / ".env")
os.environ.setdefault("NO_PROXY", "127.0.0.1,localhost")

from phoenix.client import Client


def main() -> None:
    project_name = os.getenv("PHOENIX_PROJECT_NAME", "eperolehan-adk")
    base_url = os.getenv("PHOENIX_URL", "http://127.0.0.1:6006")
    client = Client(base_url=base_url)

    df = client.spans.get_spans_dataframe(project_identifier=project_name)
    if df is None or df.empty:
        print(f"No spans found yet in project '{project_name}'.")
        print("Send at least 1 message in the ADK UI (http://127.0.0.1:8000) first, then re-run.")
        return

    cols = [c for c in ["name", "span_kind", "status_code"] if c in df.columns]
    print(f"Found {len(df)} span(s) in '{project_name}':")
    print(df[cols].head(15).to_string())
    print(f"\nOpen {base_url} -> Projects -> {project_name} to inspect every trace, prompt, and tool JSON!")


if __name__ == "__main__":
    main()
