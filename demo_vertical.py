from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import sentry_sdk
from dotenv import load_dotenv

from agent.config import Settings
from agent.runner import run_vertical
from agent.telemetry import init_sentry, telemetry_model
from agent.tools import Snapshot


OUTPUT_DIR = Path("runs")


def write_local_run(
    payload: dict[str, object],
    *,
    mock: bool,
) -> Path:
    if OUTPUT_DIR.is_symlink():
        raise ValueError("Unsafe output directory")

    OUTPUT_DIR.mkdir(exist_ok=True)

    filename = "mock_vertical.json" if mock else "qwen_vertical.json"
    destination = OUTPUT_DIR / filename
    temporary = OUTPUT_DIR / f"{filename}.tmp"

    if destination.is_symlink() or temporary.is_symlink():
        raise ValueError("Unsafe output file")

    text = json.dumps(
        payload,
        ensure_ascii=False,
        allow_nan=False,
        indent=2,
    )

    with temporary.open("x", encoding="utf-8") as handle:
        handle.write(text)
        handle.write("\n")

    temporary.replace(destination)
    return destination


async def main() -> int:
    load_dotenv(dotenv_path=Path(".env"), override=False)
    settings = Settings.from_env()

    sentry_guard = None
    sentry_enabled = bool(settings.sentry_dsn)

    if sentry_enabled:
        sentry_guard = init_sentry(
            settings.sentry_dsn,
            telemetry_model(settings.model),
            "mock" if settings.mock_llm else "openai",
        )

    try:
        fixture_path = Path(__file__).resolve().parent / "fixtures/vertical_health.json"
        fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
        snapshot = Snapshot(
            expected_count=fixture["expected_count"],
            observed_count=fixture["observed_count"],
            opaque_label=fixture.get("opaque_label", ""),
        )
        run = await run_vertical(
            settings,
            sentry_enabled=sentry_enabled,
            snapshot=snapshot,
        )

        summary: dict[str, object] = {
            "mode": "mock" if settings.mock_llm else "qwen",
            "result": run.result.to_dict(),
            "trace_id": run.trace.root.trace_id,
        }

        if not sentry_enabled:
            path = write_local_run(
                run.to_dict(),
                mock=settings.mock_llm,
            )
            summary["telemetry"] = "local_json"
            summary["trace_file"] = path.as_posix()
        else:
            summary["telemetry"] = "sentry_attempted"
            summary["delivery_verified"] = False

            try:
                sentry_sdk.flush(timeout=5)
            except Exception:
                run.trace.telemetry_error = True

        summary["telemetry_error"] = run.trace.telemetry_error

        print(
            json.dumps(
                summary,
                ensure_ascii=False,
                allow_nan=False,
                indent=2,
            )
        )

        if run.result.status != "insufficient_evidence":
            return 1

        if run.trace.telemetry_error:
            return 2

        return 0

    finally:
        if sentry_guard is not None:
            try:
                sentry_sdk.get_client().close(timeout=5)
            except Exception:
                pass


if __name__ == "__main__":
    try:
        exit_code = asyncio.run(main())
    except KeyboardInterrupt:
        exit_code = 130
    except Exception:
        # Never print upstream exceptions, credentials or raw payloads.
        print(
            json.dumps({"error": "demo_failed"}),
            file=sys.stderr,
        )
        exit_code = 2

    raise SystemExit(exit_code)
