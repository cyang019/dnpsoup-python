"""``dnpsoup`` command line: validate, normalize, export the schema, examples, run."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from .input import DnpsoupInput


def _format_error(err: ValidationError) -> str:
    lines = []
    for e in err.errors(include_url=False):
        loc = ".".join(str(p) for p in e["loc"]) or "<root>"
        lines.append(f"  {loc}: {e['msg']}")
    return "\n".join(lines)


def _validate(args: argparse.Namespace) -> int:
    failed = 0
    for path in args.files:
        try:
            sim = DnpsoupInput.load(path)
        except ValidationError as err:
            failed += 1
            print(f"FAIL {path}\n{_format_error(err)}")
            continue
        except (OSError, json.JSONDecodeError) as err:
            failed += 1
            print(f"FAIL {path}\n  {err}")
            continue
        notes = sim.lint() if args.lint else []
        print(f"ok   {path}" + "".join(f"\n  note: {n}" for n in notes))
    if len(args.files) > 1:
        print(f"{len(args.files) - failed}/{len(args.files)} valid")
    return 1 if failed else 0


def _normalize(args: argparse.Namespace) -> int:
    try:
        sim = DnpsoupInput.load(args.input)
    except ValidationError as err:
        print(f"FAIL {args.input}\n{_format_error(err)}", file=sys.stderr)
        return 1
    text = sim.to_json()
    if args.output in (None, "-"):
        print(text)
    else:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    return 0


def _schema(args: argparse.Namespace) -> int:
    from .schema import write_schemas

    for path in write_schemas(args.directory):
        print(path)
    return 0


def _run(args: argparse.Namespace) -> int:
    from .runner import DnpsoupRunError, run

    sim = DnpsoupInput.load(args.input)
    try:
        r = run(sim, executable=args.executable, workdir=args.workdir, quiet=args.quiet)
    except DnpsoupRunError as err:
        print(err, file=sys.stderr)
        return 1
    print(f"{r.result.task}: {r.workdir / 'simulation.result'}")
    return 0


def _examples(args: argparse.Namespace) -> int:
    from .examples import EXAMPLES, get_example

    if args.name is None:
        width = max(map(len, EXAMPLES))
        for example in EXAMPLES.values():
            print(f"{example.name:<{width}}  {example.title}: {example.description}")
        return 0
    try:
        example = get_example(args.name)
    except KeyError as err:
        print(err.args[0], file=sys.stderr)
        return 1
    text = example.text()
    if args.output in (None, "-"):
        print(text, end="" if text.endswith("\n") else "\n")
    else:
        Path(args.output).write_text(text, encoding="utf-8")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dnpsoup", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("validate", help="check input files against the schema and rules")
    p.add_argument("files", nargs="+")
    p.add_argument("--lint", action="store_true", help="also print physics warnings")
    p.set_defaults(func=_validate)

    p = sub.add_parser(
        "normalize",
        help="rewrite an input so it passes the schema (drops a scan's empty spin;"
             " spellings are kept)",
    )
    p.add_argument("input")
    p.add_argument("-o", "--output", help="output file (default: stdout)")
    p.set_defaults(func=_normalize)

    p = sub.add_parser("schema", help="write the JSON Schema files")
    p.add_argument("directory", nargs="?", default="schema")
    p.set_defaults(func=_schema)

    p = sub.add_parser("examples", help="list the bundled examples, or write one out")
    p.add_argument("name", nargs="?", help="example to write (default: list them)")
    p.add_argument("-o", "--output", help="output file (default: stdout)")
    p.set_defaults(func=_examples)

    p = sub.add_parser("run", help="validate and run dnpsoup_exec")
    p.add_argument("input")
    p.add_argument("--executable", help="path to dnpsoup_exec (default: $DNPSOUP_EXEC or PATH)")
    p.add_argument("--workdir", help="folder for input, log and result (default: temp)")
    p.add_argument("-q", "--quiet", action="store_true",
                   help="don't print the engine's output while it runs (it is kept in the log)")
    p.set_defaults(func=_run)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
