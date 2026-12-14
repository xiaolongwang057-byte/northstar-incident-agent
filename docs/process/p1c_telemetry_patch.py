from pathlib import Path


ROOT = Path(__file__).resolve().parent
TARGET = ROOT / "agent" / "telemetry.py"


REPLACEMENTS = (
    (
        'TOOL_SPAN_NAME = f"execute_tool {TOOL_NAME}"\n',
        '''TOOL_SPAN_NAME = f"execute_tool {TOOL_NAME}"

ALLOWED_TOOL_NAMES = frozenset(
    {
        TOOL_NAME,
        "compare_manifests",
        "inspect_skip_reasons",
        "compare_symbol_sets",
        "verify_recovery",
    }
)

TOOL_SPAN_NAMES = {
    f"execute_tool {name}": name
    for name in ALLOWED_TOOL_NAMES
}
''',
    ),
    (
        '''TERMINAL_STATES = frozenset(
    {
        "insufficient_evidence",''',
        '''TERMINAL_STATES = frozenset(
    {
        "diagnosed",
        "collected",
        "insufficient_evidence",''',
    ),
    (
        "if type(call_index) is int and call_index in {1, 2, 3, 4}:",
        "if type(call_index) is int and 1 <= call_index <= 8:",
    ),
    (
        '''    elif op == TOOL_OP:
        result["gen_ai.operation.name"] = "execute_tool"
        result["gen_ai.tool.name"] = TOOL_NAME''',
        '''    elif op == TOOL_OP:
        result["gen_ai.operation.name"] = "execute_tool"
        tool_name = data.get("gen_ai.tool.name", TOOL_NAME)
        if type(tool_name) is str and tool_name in ALLOWED_TOOL_NAMES:
            result["gen_ai.tool.name"] = tool_name''',
    ),
    (
        '''                name = (
                    f"chat {model}"
                    if op == MODEL_OP
                    else TOOL_SPAN_NAME
                )

                if span.get("description") != name:
                    continue''',
        '''                if op == MODEL_OP:
                    name = f"chat {model}"
                    if span.get("description") != name:
                        continue
                else:
                    name = span.get("description")
                    if type(name) is not str or name not in TOOL_SPAN_NAMES:
                        continue

                    tool_name = TOOL_SPAN_NAMES[name]
                    raw_data = span.get("data")
                    if not isinstance(raw_data, dict):
                        raw_data = {}

                    if raw_data.get("gen_ai.tool.name", TOOL_NAME) != tool_name:
                        continue''',
    ),
    (
        '''        call_index: int | None = None,
    ) -> Iterator[SpanRecord]:''',
        '''        call_index: int | None = None,
        tool_name: str | None = None,
    ) -> Iterator[SpanRecord]:''',
    ),
    (
        '''        if call_index is not None:
            record.data["northstar.call_index"] = call_index

        self.children.append(record)''',
        '''        if call_index is not None:
            record.data["northstar.call_index"] = call_index

        if tool_name is not None:
            record.data["gen_ai.tool.name"] = tool_name

        self.children.append(record)''',
    ),
    (
        '''    def model_span(self, call_index: int):
        return self._child(''',
        '''    def model_span(self, call_index: int):
        if type(call_index) is not int or not 1 <= call_index <= 8:
            raise ValueError("Invalid model call index")

        return self._child(''',
    ),
    (
        '''    def tool_span(self):
        return self._child(TOOL_OP, TOOL_SPAN_NAME)''',
        '''    def tool_span(self, tool_name: str = TOOL_NAME):
        if type(tool_name) is not str or tool_name not in ALLOWED_TOOL_NAMES:
            raise ValueError("Invalid telemetry tool name")

        return self._child(
            TOOL_OP,
            f"execute_tool {tool_name}",
            tool_name=tool_name,
        )''',
    ),
)


def main() -> None:
    original = TARGET.read_text(encoding="utf-8")
    updated = original

    for index, (before, after) in enumerate(REPLACEMENTS, 1):
        if updated.count(after) == 1:
            continue

        if updated.count(before) != 1:
            raise RuntimeError(
                f"telemetry.py replacement {index}: unexpected source"
            )

        updated = updated.replace(before, after, 1)

    compile(updated, str(TARGET), "exec")

    if updated == original:
        print("agent/telemetry.py: unchanged")
        return

    temporary = TARGET.with_suffix(".py.p1c.tmp")

    with temporary.open("x", encoding="utf-8") as handle:
        handle.write(updated)

    temporary.replace(TARGET)
    print("agent/telemetry.py: patched")


if __name__ == "__main__":
    main()
