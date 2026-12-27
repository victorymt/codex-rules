#!/usr/bin/env python3
"""Manage Codex prefix_rule entries without rewriting unrelated rules."""

from __future__ import annotations

import argparse
import ast
import os
import shlex
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


DECISIONS = ("allow", "prompt", "forbidden")
DECISION_RANK = {decision: rank for rank, decision in enumerate(DECISIONS)}


@dataclass(frozen=True)
class Rule:
    pattern: tuple[str, ...]
    decision: str
    justification: str | None
    start: int
    end: int
    line: int


@dataclass(frozen=True)
class AddResult:
    action: str
    removed: tuple[Rule, ...]
    retained: bool


class RulesError(RuntimeError):
    """Raised for invalid rule files or command arguments."""


def default_rules_path() -> Path:
    codex_home = os.environ.get("CODEX_HOME")
    root = Path(codex_home).expanduser() if codex_home else Path.home() / ".codex"
    return root / "rules" / "default.rules"


def _skip_string(text: str, index: int) -> int:
    quote = text[index]
    triple = text[index : index + 3] == quote * 3
    width = 3 if triple else 1
    index += width
    while index < len(text):
        if text[index] == "\\":
            index += 2
            continue
        if text[index : index + width] == quote * width:
            return index + width
        index += 1
    raise RulesError(f"unterminated string starting at byte {index}")


def _matching_paren(text: str, opening: int) -> int:
    depth = 0
    index = opening
    while index < len(text):
        char = text[index]
        if char in "'\"":
            index = _skip_string(text, index)
            continue
        if char == "#":
            newline = text.find("\n", index)
            index = len(text) if newline < 0 else newline + 1
            continue
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    raise RulesError("unterminated prefix_rule(...) block")


def _iter_rule_blocks(text: str) -> Iterable[tuple[int, int, str]]:
    cursor = 0
    token = "prefix_rule"
    while cursor < len(text):
        char = text[cursor]
        if char == "#":
            newline = text.find("\n", cursor)
            cursor = len(text) if newline < 0 else newline + 1
            continue
        if char in "'\"":
            cursor = _skip_string(text, cursor)
            continue
        if not text.startswith(token, cursor):
            cursor += 1
            continue
        start = cursor
        cursor += len(token)
        if start and (text[start - 1].isalnum() or text[start - 1] in "_."):
            continue
        opening = cursor
        while opening < len(text) and text[opening].isspace():
            opening += 1
        if opening >= len(text) or text[opening] != "(":
            continue
        closing = _matching_paren(text, opening)
        yield start, closing + 1, text[opening : closing + 1]
        cursor = closing + 1


def parse_rules(text: str) -> list[Rule]:
    rules: list[Rule] = []
    for start, end, arguments in _iter_rule_blocks(text):
        line = text.count("\n", 0, start) + 1
        try:
            # Parse only this call. Never evaluate the file or unrelated fields.
            call = ast.parse("prefix_rule" + arguments, mode="eval").body
            fields = {kw.arg: kw.value for kw in call.keywords}
            if len(fields) != len(call.keywords):
                raise RulesError("duplicate keyword argument")
            if "pattern" not in fields:
                raise RulesError("prefix_rule is missing pattern=...")
            pattern = ast.literal_eval(fields["pattern"])
            if not isinstance(pattern, list) or not pattern or not all(
                isinstance(item, str) for item in pattern
            ):
                raise RulesError("pattern must be a non-empty list of strings")
            decision = ast.literal_eval(fields["decision"]) if "decision" in fields else "allow"
            if decision not in DECISIONS:
                raise RulesError(f"decision must be one of: {', '.join(DECISIONS)}")
            justification = None
            if "justification" in fields:
                justification = ast.literal_eval(fields["justification"])
                if not isinstance(justification, str):
                    raise RulesError("justification must be a string")
        except (SyntaxError, ValueError, RulesError) as exc:
            raise RulesError(f"invalid prefix_rule at line {line}: {exc}") from exc
        rules.append(Rule(tuple(pattern), decision, justification, start, end, line))
    return rules


def read_rules(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""
    except OSError as exc:
        raise RulesError(f"cannot read {path}: {exc}") from exc


def write_rules(path: Path, text: str) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        mode = path.stat().st_mode & 0o777 if path.exists() else 0o600
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False
        ) as handle:
            handle.write(text)
            temp_name = handle.name
        os.chmod(temp_name, mode)
        os.replace(temp_name, path)
    except OSError as exc:
        try:
            if "temp_name" in locals():
                Path(temp_name).unlink(missing_ok=True)
        except OSError:
            pass
        raise RulesError(f"cannot write {path}: {exc}") from exc


def rule_block(pattern: list[str], decision: str, justification: str | None) -> str:
    lines = [f"prefix_rule(pattern={pattern!r}, decision={decision!r}"]
    if justification:
        lines[0] += f", justification={justification!r}"
    lines[0] += ")"
    return lines[0]


def _remove_range(text: str, start: int, end: int) -> tuple[int, int]:
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    if line_end < 0:
        line_end = len(text)
    if not text[line_start:start].strip() and not text[end:line_end].strip():
        if line_end < len(text):
            line_end += 1
        return line_start, line_end
    return start, end


def _remove_rules_from_text(text: str, rules: Iterable[Rule]) -> str:
    for rule in sorted(rules, key=lambda item: item.start, reverse=True):
        start, end = _remove_range(text, rule.start, rule.end)
        text = text[:start] + text[end:]
    return text


def redundant_descendant_rules(rules: list[Rule]) -> list[Rule]:
    by_pattern: dict[tuple[str, ...], list[Rule]] = {}
    for rule in rules:
        by_pattern.setdefault(rule.pattern, []).append(rule)

    redundant: list[Rule] = []
    for rule in rules:
        for depth in range(1, len(rule.pattern)):
            ancestors = by_pattern.get(rule.pattern[:depth], ())
            if any(
                DECISION_RANK[ancestor.decision] >= DECISION_RANK[rule.decision]
                for ancestor in ancestors
            ):
                redundant.append(rule)
                break
    return redundant


def organize_rules_text(text: str) -> tuple[str, list[Rule]]:
    redundant = redundant_descendant_rules(parse_rules(text))
    return _remove_rules_from_text(text, redundant), redundant


def organize_rules(path: Path) -> list[Rule]:
    text, redundant = organize_rules_text(read_rules(path))
    if redundant:
        write_rules(path, text)
    return redundant


def redundant_rules_after_add(rules: list[Rule], added: Rule) -> list[Rule]:
    for depth in range(1, len(added.pattern)):
        ancestors = (
            rule for rule in rules if rule.pattern == added.pattern[:depth]
        )
        if any(
            DECISION_RANK[ancestor.decision] >= DECISION_RANK[added.decision]
            for ancestor in ancestors
        ):
            return [added]

    return [
        rule
        for rule in rules
        if rule is not added
        and len(rule.pattern) > len(added.pattern)
        and rule.pattern[: len(added.pattern)] == added.pattern
        and DECISION_RANK[added.decision] >= DECISION_RANK[rule.decision]
    ]


def add_rule_text(
    text: str,
    pattern: list[str],
    decision: str,
    justification: str | None,
    replace: bool,
) -> tuple[str, AddResult]:
    if not pattern or any(not item for item in pattern):
        raise RulesError("pattern must contain at least one non-empty argument")
    if decision not in DECISIONS:
        raise RulesError(f"decision must be one of: {', '.join(DECISIONS)}")
    rules = parse_rules(text)
    matches = [rule for rule in rules if rule.pattern == tuple(pattern)]
    if matches and not replace:
        raise RulesError(f"rule already exists for: {' '.join(pattern)} (use --replace)")
    if matches:
        text = _remove_rules_from_text(text, matches)
    block = rule_block(pattern, decision, justification)
    if text and not text.endswith("\n"):
        text += "\n"
    text += block + "\n"
    updated_rules = parse_rules(text)
    redundant = redundant_rules_after_add(updated_rules, updated_rules[-1])
    if redundant:
        text = _remove_rules_from_text(text, redundant)
    target = tuple(pattern)
    retained = any(
        rule.pattern == target and rule.decision == decision
        for rule in parse_rules(text)
    )
    return text, AddResult(
        action="replaced" if matches else "added",
        removed=tuple(redundant),
        retained=retained,
    )


def add_rule(
    path: Path,
    pattern: list[str],
    decision: str,
    justification: str | None,
    replace: bool,
) -> AddResult:
    text, result = add_rule_text(read_rules(path), pattern, decision, justification, replace)
    write_rules(path, text)
    return result


def remove_rule_text(text: str, pattern: list[str]) -> tuple[str, int]:
    matches = [rule for rule in parse_rules(text) if rule.pattern == tuple(pattern)]
    return _remove_rules_from_text(text, matches), len(matches)


def remove_rule(path: Path, pattern: list[str]) -> int:
    text, count = remove_rule_text(read_rules(path), pattern)
    if count:
        write_rules(path, text)
    return count


def command_list(path: Path) -> int:
    text = read_rules(path)
    rules = parse_rules(text)
    if not rules:
        print(f"No prefix_rule entries in {path}")
        return 0
    for index, rule in enumerate(rules, 1):
        pattern = " ".join(rule.pattern)
        suffix = f"; {rule.justification}" if rule.justification else ""
        print(f"{index:>3}. {rule.decision:<9} {pattern}{suffix}")
    print(f"\n{len(rules)} rule(s) in {path}")
    return 0


def command_check(path: Path, command: list[str]) -> int:
    if not command:
        raise RulesError("check requires a command after --")
    result = subprocess.run(
        ["codex", "execpolicy", "check", "--pretty", "--rules", str(path), "--", *command],
        check=False,
    )
    return result.returncode


@dataclass
class TreeNode:
    parts: tuple[str, ...]
    rule: Rule | None = None


def build_tree(rules: list[Rule]) -> dict[tuple[str, ...], TreeNode]:
    nodes: dict[tuple[str, ...], TreeNode] = {}
    for rule in rules:
        for depth in range(1, len(rule.pattern) + 1):
            parts = rule.pattern[:depth]
            nodes.setdefault(parts, TreeNode(parts))
        nodes[rule.pattern].rule = rule
    return nodes


def _children(nodes: dict[tuple[str, ...], TreeNode], parent: tuple[str, ...]) -> list[TreeNode]:
    depth = len(parent) + 1
    return sorted(
        (
            node
            for parts, node in nodes.items()
            if len(parts) == depth and parts[: len(parent)] == parent
        ),
        key=lambda node: tuple(part.casefold() for part in node.parts),
    )


def _display_command(parts: tuple[str, ...]) -> str:
    return shlex.join(list(parts))


def _set_cursor(visible: bool) -> None:
    import curses

    try:
        curses.curs_set(1 if visible else 0)
    except curses.error:
        pass


def _prompt(stdscr, label: str, default: str = "") -> str:
    import curses

    height, width = stdscr.getmaxyx()
    prompt = f"{label}" + (f" [{default}]" if default else "") + ": "
    y = max(0, height - 2)
    stdscr.move(y, 0)
    stdscr.clrtoeol()
    stdscr.addnstr(y, 0, prompt, max(1, width - 1))
    stdscr.refresh()
    curses.echo()
    _set_cursor(True)
    input_x = min(len(prompt), max(0, width - 2))
    input_width = max(1, width - input_x - 1)
    try:
        value = stdscr.getstr(y, input_x, input_width)
    finally:
        curses.noecho()
        _set_cursor(False)
    answer = value.decode("utf-8", errors="replace").strip()
    return answer if answer else default


def _confirm(stdscr, message: str) -> bool:
    import curses

    height, width = stdscr.getmaxyx()
    y = max(0, height - 2)
    stdscr.move(y, 0)
    stdscr.clrtoeol()
    stdscr.addnstr(y, 0, f"{message} [y/N]", max(1, width - 1))
    stdscr.refresh()
    key = stdscr.getch()
    return key in (ord("y"), ord("Y"))


def _tree_status(node: TreeNode, nodes: dict[tuple[str, ...], TreeNode]) -> str:
    if node.rule:
        return node.rule.decision
    return f"unconfigured; {len(_children(nodes, node.parts))} child(s)"


def _render_tree(
    stdscr,
    path: Path,
    nodes: dict[tuple[str, ...], TreeNode],
    current: tuple[str, ...],
    selected: int,
    status: str,
) -> list[TreeNode]:
    import curses

    stdscr.erase()
    height, width = stdscr.getmaxyx()
    title = "Codex prefix_rule manager"
    stdscr.addnstr(0, 0, title, max(1, width - 1), curses.A_BOLD)
    location = "/" if not current else "$ " + _display_command(current)
    stdscr.addnstr(1, 0, f"Rules: {path}   Location: {location}", max(1, width - 1))

    children = _children(nodes, current)
    if not children:
        empty = "No configured or inferred child commands. Press 'a' to add a prefix."
        stdscr.addnstr(3, 0, empty, max(1, width - 1))
    else:
        status_y = max(0, height - 4)
        capacity = max(0, status_y - 3)
        offset = max(0, min(selected - capacity + 1, len(children) - capacity)) if capacity else 0
        visible = children[offset : offset + capacity]
        counter = f"Items: {selected + 1}/{len(children)}"
        stdscr.addnstr(2, 0, counter, max(1, width - 1))
        for row, node in enumerate(visible):
            index = offset + row
            marker = "*" if node.rule else " "
            token = node.parts[-1]
            status_text = _tree_status(node, nodes)
            line = f"{marker} {token:<24} [{status_text}]"
            attr = curses.A_REVERSE if index == selected else 0
            stdscr.addnstr(3 + row, 0, line, max(1, width - 1), attr)

    status_y = max(0, height - 4)
    stdscr.move(status_y, 0)
    stdscr.clrtoeol()
    if status:
        stdscr.addnstr(status_y, 0, status, max(1, width - 1), curses.A_BOLD)
    footer = "j/k: move | Enter: open | c: configure | a: add | d: delete | o: organize | Backspace: up | ?: help | q: quit"
    stdscr.addnstr(max(0, height - 1), 0, footer, max(1, width - 1))
    stdscr.refresh()
    return children


def _show_help(stdscr) -> None:
    import curses

    stdscr.erase()
    height, width = stdscr.getmaxyx()
    lines = [
        "Codex prefix_rule manager",
        "",
        "The tree contains every prefix found in default.rules.",
        "A node can be visible even when that exact prefix is unconfigured.",
        "",
        "Enter       open the selected command and see its children",
        "c           configure selected node, or edit its existing rule",
        "a           add a new full command prefix (use shell-style quoting)",
        "d           delete the selected configured rule",
        "o           remove semantically redundant descendant rules",
        "Backspace   move to the parent command",
        "r           reload the rules file",
        "q           quit",
        "",
        "Press any key to return.",
    ]
    for row, line in enumerate(lines):
        if row >= height - 1:
            break
        stdscr.addnstr(row, 0, line, max(1, width - 1))
    stdscr.refresh()
    stdscr.getch()


def _configure_node(stdscr, path: Path, node: TreeNode) -> str:
    current = node.rule
    decision = _prompt(stdscr, "Decision: allow/prompt/forbidden", current.decision if current else "allow")
    decision = decision.lower()
    if decision not in DECISIONS:
        return f"Invalid decision: {decision}"
    justification = _prompt(stdscr, "Justification", current.justification if current else "")
    if justification == "-":
        justification = ""
    result = add_rule(
        path,
        list(node.parts),
        decision,
        justification or None,
        replace=current is not None,
    )
    command = _display_command(node.parts)
    if not result.retained:
        return (
            f"Not stored {command} -> {decision}: an equal or stricter parent "
            f"rule already applies; removed {len(result.removed)} redundant rule(s)."
        )
    suffix = (
        f"; removed {len(result.removed)} redundant descendant rule(s)"
        if result.removed
        else ""
    )
    return f"Configured {command} -> {decision}{suffix}"


def _add_from_prompt(stdscr, path: Path, current: tuple[str, ...]) -> str:
    hint = _display_command(current) if current else "git add"
    value = _prompt(stdscr, f"Command prefix (e.g. {hint})")
    if not value:
        return "Add cancelled"
    try:
        pattern = shlex.split(value)
    except ValueError as exc:
        return f"Invalid command prefix: {exc}"
    if not pattern:
        return "Add cancelled"
    decision = _prompt(stdscr, "Decision: allow/prompt/forbidden", "allow").lower()
    if decision not in DECISIONS:
        return f"Invalid decision: {decision}"
    justification = _prompt(stdscr, "Justification", "")
    result = add_rule(path, pattern, decision, justification or None, replace=False)
    command = _display_command(tuple(pattern))
    if not result.retained:
        return (
            f"Not stored {command} -> {decision}: an equal or stricter parent "
            f"rule already applies; removed {len(result.removed)} redundant rule(s)."
        )
    suffix = (
        f"; removed {len(result.removed)} redundant descendant rule(s)"
        if result.removed
        else ""
    )
    return f"Added {command} -> {decision}{suffix}"


def run_tui(path: Path) -> int:
    import curses

    try:
        rules = parse_rules(read_rules(path))
    except RulesError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    def loop(stdscr) -> None:
        nonlocal rules
        stdscr.keypad(True)
        _set_cursor(False)
        current: tuple[str, ...] = ()
        selected = 0
        status = "Press '?' for help."
        while True:
            nodes = build_tree(rules)
            children = _render_tree(stdscr, path, nodes, current, selected, status)
            key = stdscr.getch()
            if key in (ord("q"), ord("Q")):
                return
            if key in (curses.KEY_RESIZE,):
                continue
            if key in (curses.KEY_DOWN, ord("j")):
                selected = min(selected + 1, max(0, len(children) - 1))
                continue
            if key in (curses.KEY_UP, ord("k")):
                selected = max(0, selected - 1)
                continue
            if key in (curses.KEY_LEFT, curses.KEY_BACKSPACE, 127, 8):
                if current:
                    leaving = current
                    current = current[:-1]
                    parent_children = _children(nodes, current)
                    selected = next(
                        (
                            index
                            for index, node in enumerate(parent_children)
                            if node.parts == leaving
                        ),
                        0,
                    )
                    status = ""
                continue
            if key in (curses.KEY_ENTER, ord("\n"), ord("\r")):
                if children:
                    current = children[selected].parts
                    selected = 0
                    status = ""
                continue
            if key in (ord("?"),):
                _show_help(stdscr)
                status = ""
                continue
            if key in (ord("r"), ord("R")):
                try:
                    rules = parse_rules(read_rules(path))
                    status = "Reloaded rules."
                except RulesError as exc:
                    status = f"Reload failed: {exc}"
                continue
            if key in (ord("o"), ord("O")):
                try:
                    removed = organize_rules(path)
                    rules = parse_rules(read_rules(path))
                    selected = min(
                        selected,
                        max(0, len(_children(build_tree(rules), current)) - 1),
                    )
                    status = (
                        f"Removed {len(removed)} semantically redundant descendant rule(s)."
                        if removed
                        else "Rules are already organized."
                    )
                except RulesError as exc:
                    status = f"Organize failed: {exc}"
                continue
            if key in (ord("c"), ord("C")):
                if not children:
                    status = "Nothing selected. Press 'a' to add a prefix."
                    continue
                try:
                    status = _configure_node(stdscr, path, children[selected])
                    rules = parse_rules(read_rules(path))
                except (RulesError, EOFError) as exc:
                    status = f"Configure failed: {exc}"
                continue
            if key in (ord("a"), ord("A")):
                try:
                    status = _add_from_prompt(stdscr, path, current)
                    rules = parse_rules(read_rules(path))
                except (RulesError, EOFError) as exc:
                    status = f"Add failed: {exc}"
                continue
            if key in (ord("d"), ord("D")):
                if not children:
                    status = "Nothing selected."
                    continue
                node = children[selected]
                if not node.rule:
                    status = "This prefix is not configured. Press 'c' to configure it."
                    continue
                if _confirm(stdscr, f"Delete {_display_command(node.parts)}?"):
                    try:
                        remove_rule(path, list(node.parts))
                        rules = parse_rules(read_rules(path))
                        selected = min(selected, max(0, len(_children(build_tree(rules), current)) - 1))
                        status = f"Deleted {_display_command(node.parts)}"
                    except RulesError as exc:
                        status = f"Delete failed: {exc}"
                else:
                    status = "Delete cancelled."

    try:
        curses.wrapper(loop)
    except KeyboardInterrupt:
        return 130
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Manage Codex prefix_rule entries in default.rules."
    )
    parser.add_argument(
        "--file",
        type=Path,
        default=default_rules_path(),
        help="rules file (default: CODEX_HOME/rules/default.rules)",
    )
    subparsers = parser.add_subparsers(dest="subcommand", required=True)

    subparsers.add_parser("path", help="print the active rules file path")
    subparsers.add_parser("list", help="list configured prefix rules")
    web = subparsers.add_parser("web", help="serve the local web UI on 127.0.0.1")
    web.add_argument("--port", type=int, default=8765, help="HTTP port (default: 8765, 0: auto)")
    subparsers.add_parser("tui", help="open the hierarchical terminal UI")
    subparsers.add_parser(
        "organize", help="remove descendant rules already covered by parent rules"
    )

    add = subparsers.add_parser("add", help="add or replace a prefix rule")
    add.add_argument("--decision", choices=DECISIONS, default="allow")
    add.add_argument("--justification")
    add.add_argument("--replace", action="store_true", help="replace an existing pattern")
    add.add_argument("pattern", nargs="+", help="exact command prefix; use -- before flags")

    remove = subparsers.add_parser("remove", help="remove a prefix rule")
    remove.add_argument("pattern", nargs="+", help="exact command prefix; use -- before flags")

    check = subparsers.add_parser("check", help="ask Codex how a command will be evaluated")
    check.add_argument("command", nargs=argparse.REMAINDER)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    path = args.file.expanduser()
    try:
        if args.subcommand == "path":
            print(path)
            return 0
        if args.subcommand == "list":
            return command_list(path)
        if args.subcommand == "web":
            from codex_rules_web import serve

            return serve(path, args.port, sys.modules[__name__])
        if args.subcommand == "tui":
            return run_tui(path)
        if args.subcommand == "organize":
            removed = organize_rules(path)
            if not removed:
                print(f"already organized: {path}")
                return 0
            print(f"removed {len(removed)} redundant descendant rule(s):")
            for rule in removed:
                print(f"  {rule.decision:<9} {_display_command(rule.pattern)}")
            return 0
        if args.subcommand == "add":
            result = add_rule(path, args.pattern, args.decision, args.justification, args.replace)
            command = _display_command(tuple(args.pattern))
            if not result.retained:
                print(
                    f"redundant, not stored: {command} -> {args.decision}; "
                    "an equal or stricter parent rule already applies"
                )
            else:
                print(f"{result.action}: {command} -> {args.decision} ({path})")
            if result.removed:
                print(f"removed {len(result.removed)} redundant rule(s)")
            return 0
        if args.subcommand == "remove":
            count = remove_rule(path, args.pattern)
            if not count:
                print(f"no matching rule: {' '.join(args.pattern)}", file=sys.stderr)
                return 1
            print(f"removed {count} rule(s): {' '.join(args.pattern)}")
            return 0
        if args.subcommand == "check":
            command = args.command[1:] if args.command and args.command[0] == "--" else args.command
            return command_check(path, command)
    except RulesError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
