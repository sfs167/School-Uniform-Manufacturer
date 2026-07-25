from __future__ import annotations

from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
STRESS_DIR = Path(__file__).resolve().parent
MODEL = ROOT / "nextmv_test" / "main.py"


def main() -> int:
    failures: list[str] = []
    inputs = sorted(STRESS_DIR.glob("[0-9][0-9]_*.xlsx"))
    inputs = [path for path in inputs if not path.stem.endswith("_output")]

    for workbook in inputs:
        output_json = workbook.with_name(f"{workbook.stem}_output.json")
        log_path = workbook.with_name(f"{workbook.stem}_run.log")
        command = [
            sys.executable,
            str(MODEL),
            "--workbook",
            str(workbook),
            "--output",
            str(output_json),
            "--include-excel-export",
            "--include-flow-summary",
            "--solver-time-limit",
            "180",
        ]
        print(f"Running {workbook.name}...", flush=True)
        result = subprocess.run(
            command,
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        log_path.write_text(
            result.stdout + ("\nSTDERR\n" + result.stderr if result.stderr else ""),
            encoding="utf-8",
        )
        if result.returncode:
            failures.append(workbook.name)
            print(f"  failed; see {log_path.name}", flush=True)
        else:
            print(f"  wrote {output_json.with_suffix('.xlsx').name}", flush=True)

    if failures:
        print("Failed scenarios: " + ", ".join(failures), flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
