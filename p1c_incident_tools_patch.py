from pathlib import Path


ROOT = Path(__file__).resolve().parent
TARGET = ROOT / "agent" / "incident_tools.py"

SIGNATURES = (
    "def inspect_snapshot_health(fixture_dir):",
    "def compare_manifests(fixture_dir):",
    "def inspect_skip_reasons(fixture_dir):",
    "def compare_symbol_sets(fixture_dir):",
    "def verify_recovery(fixture_dir, *, diagnosis_frozen=False):",
)


def main() -> None:
    original = TARGET.read_text(encoding="utf-8")
    updated = original

    before = "from pathlib import Path\n"
    after = (
        "from pathlib import Path\n"
        "\n"
        "from agent.tool_telemetry import trace_tool\n"
    )

    if after not in updated:
        if updated.count(before) != 1:
            raise RuntimeError("Unexpected incident_tools.py imports")

        updated = updated.replace(before, after, 1)

    for signature in SIGNATURES:
        decorated = f"@trace_tool\n{signature}"

        if updated.count(decorated) == 1:
            continue

        if updated.count(signature) != 1:
            raise RuntimeError(
                f"Unexpected incident_tools.py signature: {signature}"
            )

        updated = updated.replace(signature, decorated, 1)

    compile(updated, str(TARGET), "exec")

    if updated == original:
        print("agent/incident_tools.py: unchanged")
        return

    temporary = TARGET.with_suffix(".py.p1c.tmp")

    with temporary.open("x", encoding="utf-8") as handle:
        handle.write(updated)

    temporary.replace(TARGET)
    print("agent/incident_tools.py: patched")


if __name__ == "__main__":
    main()
