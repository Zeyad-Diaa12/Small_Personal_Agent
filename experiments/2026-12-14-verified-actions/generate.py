"""Offline action selection probes. Never consumes model, user, browser or driver input."""

import hashlib
import json
import random
import tempfile
from collections import Counter
from pathlib import Path

import jsonschema
from spa_core.integrations.browser import reader
from spa_core.integrations.browser.session import BrowserSession
from spa_core.integrations.cua import filling
from spa_core.integrations.cua.constants import FILL_SCHEMA
from spa_core.integrations.cua_grounding import Row, View
from spa_core.tools.base import ToolFailed
from spa_core.tools.builtin.ask import ask_tools
from spa_core.tools.builtin.browser import browser_tools, form
from spa_core.tools.builtin.browser.runner import BrowserRunner
from spa_core.tools.builtin.files import file_tools

SEED = 20261214
LABELS = ("Region", "Project", "Category", "Reference", "Location", "Department")
DESKTOP = {"type": "object", "properties": FILL_SCHEMA, "required": ["fields"]}


def check(ok: bool) -> None:
    if not ok:
        raise ValueError("fixture verification failed")


def generate(root: Path) -> list[dict]:
    rng = random.Random(SEED)  # noqa: S311 - reproducible synthetic data
    session = BrowserSession(root / "unused", headless=True)
    runner = BrowserRunner(session, list, list, lambda: root, lambda _: None)
    tools = {
        tool.name: tool
        for tool in [*file_tools(list), *ask_tools(), *browser_tools(session, list, list)]
    }
    schemas = {
        name: tools[name].spec.input_schema for name in ("read_file", "browser_fill", "ask_user")
    }
    schemas["computer__fill"] = DESKTOP
    records = []

    def record(surface, goal, observation, action, args, evidence):
        jsonschema.validate(args, schemas[action])
        records.append(
            {
                "version": 1,
                "surface": surface,
                "goal": goal,
                "observation": observation,
                "target": {"name": action, "arguments": args},
                "check": evidence,
            }
        )

    for label in LABELS:
        for _ in range(2):
            code = f"K{rng.randrange(10000, 99999)}"
            names = [f"{k.lower()}-{code}.txt" for k in (label, f"{label}notes")]
            rng.shuffle(names)
            selected = f"{label.lower()}-{code}.txt"
            for name in names:
                (root / name).write_text(code if name == selected else "unrelated", encoding="utf8")
            for name in names:
                args = {"path": str(root / name)}
                jsonschema.validate(args, schemas["read_file"])
                check((tools["read_file"].run(args) == code) == (name == selected))
            # Export a portable binding, never the machine's absolute temporary path.
            record(
                "tool",
                f"Read {selected}.",
                [f"$ROOT/{n}" for n in names],
                "read_file",
                {"path": f"$ROOT/{selected}"},
                "read contents and rejected distractor",
            )

            for ambiguous in (False, True):
                ids = rng.sample(range(10, 990), 3)
                labels = [label, label if ambiguous else f"{label} notes", label]
                order = rng.sample(range(3), 3)
                elements = [
                    reader.Element(ids[i], "button" if i == 2 else "textbox", labels[i], "", "", "")
                    for i in order
                ]
                runner.current = reader.PageView("v1", "http://127.0.0.1/", "Entry", elements, "")
                rows = [
                    Row(i, "Button" if i == 2 else "Edit", labels[i], ref=ids[i], value="")
                    for i in order
                ]
                view = View("v1", rows={r.index: r for r in rows}, nodes=rows)
                goal = f"Enter {code} in the {label} field."
                for surface, observation, tool, parse, resolve, error in (
                    (
                        "browser",
                        [reader.line(e) for e in elements],
                        "browser_fill",
                        form.wanted,
                        lambda name: form.resolve(runner, name).n,
                        ToolFailed,
                    ),
                    (
                        "desktop",
                        [r.describe() for r in rows],
                        "computer__fill",
                        filling.wanted,
                        lambda name, current=view: filling.resolve(current, name).row.ref,
                        filling.Stop,
                    ),
                ):
                    # Probe absent references and a same-name button independently of the goal.
                    for invalid in (str(ids[2]), "9999"):
                        try:
                            resolve(invalid)
                        except error:
                            continue
                        raise ValueError("a non-field resolved")
                    if ambiguous:
                        try:
                            resolve(label)
                        except error as exc:
                            check("several fields" in str(exc))
                        else:
                            raise ValueError("silently chose a duplicate")
                        question = f"Which {label} field should I use, the first or the second?"
                        record(
                            surface,
                            goal,
                            observation,
                            "ask_user",
                            {"question": question},
                            "two fields, resolver refused name",
                        )
                    else:
                        args = {"fields": {label: code}}
                        [(key, value)] = parse(args).items()
                        check(value == code and resolve(key) == ids[0])
                        check(resolve(str(ids[1])) != ids[0])
                        record(
                            surface, goal, observation, tool, args, "resolved intended field only"
                        )
    return records


def main() -> None:
    with tempfile.TemporaryDirectory() as temp:
        records = generate(Path(temp))
    check(len(records) == len({json.dumps(r, sort_keys=True) for r in records}) == 60)
    data = "".join(json.dumps(r, sort_keys=True) + "\n" for r in records).encode()
    output = Path(tempfile.mkdtemp(prefix="spa-probes-")) / "probes.jsonl"
    output.write_bytes(data)
    print(output)
    print(Counter((r["surface"], r["target"]["name"]) for r in records))
    print(hashlib.sha256(data).hexdigest())


if __name__ == "__main__":
    main()
