"""Keep prompts as Markdown files in a directory, then list, search and fill them in."""

import argparse
import json
import os
import re
import stat
import sys
from dataclasses import asdict, dataclass
from importlib.metadata import version
from pathlib import Path

KEYS = ("title", "tags", "variables")
LIST_ITEM = {"tags": re.compile(r"[\w-]+"), "variables": re.compile(r"[A-Za-z_][A-Za-z0-9_]*")}
PLACEHOLDER = re.compile(r"\{\{([A-Za-z_][A-Za-z0-9_]*)\}\}")
NEW_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
TEMPLATE = "---\ntitle: {title}\ntags:\nvariables:\n---\nWrite the prompt here.\n"


class PromptError(Exception):
    """A problem with a prompt file or the arguments, shown to the user as is."""


@dataclass(frozen=True)
class Prompt:
    name: str
    title: str
    tags: tuple[str, ...]
    variables: tuple[str, ...]
    body: str


def split(value: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in value.split(",")) if value else ()


def printable(text: str) -> str:
    """Replace control characters, so file names and titles cannot write escape codes."""
    return "".join(char if char.isprintable() else "?" for char in text)


def parse(path: Path, text: str) -> Prompt:
    """Read the front matter and body. Anything outside the documented format is an error."""
    lines = text.removesuffix("\n").split("\n")
    if lines[0] != "---":
        raise PromptError(f"{path}:1: expected '---' to start the front matter")
    found: dict[str, str] = {}
    for end, line in enumerate(lines[1:], 2):
        if line == "---":
            break
        key, colon, value = line.partition(":")
        if not colon or key not in KEYS:
            raise PromptError(f"{path}:{end}: expected 'title:', 'tags:', 'variables:' or '---'")
        if key in found:
            raise PromptError(f"{path}:{end}: {key} is set twice")
        found[key] = value = value.strip()
        pattern = LIST_ITEM.get(key)
        if pattern and (bad := [item for item in split(value) if not pattern.fullmatch(item)]):
            raise PromptError(f"{path}:{end}: invalid {key.removesuffix('s')} {bad[0]!r}")
    else:
        raise PromptError(f"{path}:1: the front matter is not closed with '---'")
    if not found.get("title"):
        raise PromptError(f"{path}:1: the front matter has no title")
    return Prompt(
        name=path.stem,
        title=found["title"],
        tags=split(found.get("tags", "")),
        variables=split(found.get("variables", "")),
        body="\n".join(lines[end:]).strip("\n"),
    )


def read(path: Path) -> str:
    try:
        path.name.encode()
    except UnicodeEncodeError:
        # Linux hands over undecodable bytes as surrogates, which cannot be printed.
        shown = os.fsencode(path).decode(errors="replace")
        raise PromptError(f"{shown} is not a valid UTF-8 file name") from None
    try:
        mode = path.lstat().st_mode
        if stat.S_ISLNK(mode):
            raise PromptError(f"{path} is a symbolic link; links are not followed")
        if not stat.S_ISREG(mode):
            raise PromptError(f"{path} is not a regular file")
        return path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise PromptError(f"cannot read {path}: {exc.strerror}") from None
    except UnicodeDecodeError:
        raise PromptError(f"{path} is not UTF-8 text") from None


def library(directory: Path) -> dict[str, Path]:
    """Prompt files by name. Hidden files, such as editor lock files, are skipped."""
    try:
        files = [p for p in directory.iterdir() if p.name.endswith(".md")]
    except (FileNotFoundError, NotADirectoryError):
        raise PromptError(
            f"{directory} is not a directory; use --dir or set PROMPT_VAULT_DIR"
        ) from None
    except OSError as exc:
        raise PromptError(f"cannot read {directory}: {exc.strerror}") from None
    paths = {p.stem: p for p in files if not p.name.startswith(".")}
    return dict(sorted(paths.items()))


def create(directory: Path, name: str) -> Path:
    """Write a new prompt file from the template. Existing files and links are never replaced."""
    if not NEW_NAME.fullmatch(name):
        raise PromptError(f"invalid prompt name {name!r}: use letters, digits, '-' and '_'")
    path = directory / f"{name}.md"
    title = name.replace("-", " ").replace("_", " ")
    try:
        directory.mkdir(exist_ok=True)
        with path.open("x", encoding="utf-8") as file:
            file.write(TEMPLATE.format(title=title[0].upper() + title[1:]))
    except OSError as exc:
        raise PromptError(f"cannot create {exc.filename}: {exc.strerror}") from None
    return path


def render(prompt: Prompt, pairs: list[str]) -> str:
    """Replace each {{variable}} in one pass. Values are inserted as is, never expanded again."""
    values: dict[str, str] = {}
    for pair in pairs:
        name, equals, value = pair.partition("=")
        if not equals:
            raise PromptError(f"expected VARIABLE=VALUE, got {pair!r}")
        if name in values:
            raise PromptError(f"{name} is given more than once")
        values[name] = value
    declared = set(prompt.variables)
    if undeclared := sorted(set(PLACEHOLDER.findall(prompt.body)) - declared):
        names = ", ".join(f"{{{{{name}}}}}" for name in undeclared)
        raise PromptError(f"{prompt.name} uses {names}, missing from its variables")
    if unknown := sorted(values.keys() - declared):
        takes = ", ".join(prompt.variables) or "none"
        raise PromptError(f"{prompt.name} has no variable {', '.join(unknown)} (it takes: {takes})")
    if missing := [name for name in prompt.variables if name not in values]:
        raise PromptError(f"{prompt.name} needs a value for {', '.join(missing)}")
    return PLACEHOLDER.sub(lambda match: values[match[1]], prompt.body)


def lint(path: Path) -> list[str]:
    """Every problem in one prompt file, prefixed with its path and, if it has one, its line."""
    try:
        text = read(path)
        prompt = parse(path, text)
    except PromptError as exc:
        return [str(exc)]
    lines = text.split("\n")
    end = lines.index("---", 1)
    first_use: dict[str, int] = {}
    for number, line in enumerate(lines[end + 1 :], end + 2):
        for name in PLACEHOLDER.findall(line):
            first_use.setdefault(name, number)
    problems = []
    if unused := [name for name in prompt.variables if name not in first_use]:
        declared_at = next(n for n, line in enumerate(lines, 1) if line.startswith("variables:"))
        problems += [f"{path}:{declared_at}: variable {name} is never used" for name in unused]
    for name, number in first_use.items():
        if name not in prompt.variables:
            problems.append(f"{path}:{number}: {{{{{name}}}}} is not listed in variables")
    return problems


def table(prompts: list[Prompt]) -> None:
    name_width = max((len(p.name) for p in prompts), default=0)
    title_width = max((len(p.title) for p in prompts), default=0)
    for p in prompts:
        row = f"{p.name:<{name_width}}  {p.title:<{title_width}}  {', '.join(p.tags)}"
        print(printable(row.rstrip()))


def run(args: argparse.Namespace) -> int:
    if args.command == "new":
        print(create(args.dir, args.name))
        return 0
    paths = library(args.dir)
    if args.command == "lint":
        problems = [problem for path in paths.values() for problem in lint(path)]
        for problem in problems:
            print(printable(problem))
        if not problems:
            print(f"{len(paths)} prompts, no problems")
        return 1 if problems else 0
    if args.command == "export":
        prompts = [asdict(parse(path, read(path))) for path in paths.values()]
        print(json.dumps(prompts, indent=2, ensure_ascii=False))
        return 0
    if args.command in ("list", "search"):
        prompts = [parse(path, read(path)) for path in paths.values()]
        if args.command == "list":
            tag = args.tag.casefold() if args.tag else None
            found = [p for p in prompts if tag is None or tag in (t.casefold() for t in p.tags)]
        else:
            text = args.text.casefold()
            found = [
                p
                for p in prompts
                if text in "\n".join((p.name, p.title, *p.tags, p.body)).casefold()
            ]
        table(found)
        return 0 if found else 1
    if args.name not in paths:
        raise PromptError(f"no prompt named {args.name!r} in {args.dir}")
    text = read(paths[args.name])
    prompt = parse(paths[args.name], text)
    print(text.rstrip("\n") if args.command == "show" else render(prompt, args.values))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="prompt-vault",
        description="List, search and fill in prompts kept as Markdown files in a directory.",
        epilog="Exit status: 0 on success, 1 when list or search find nothing or lint finds"
        " problems, 2 on errors.",
    )
    parser.add_argument(
        "--dir",
        type=Path,
        default=Path(os.environ.get("PROMPT_VAULT_DIR") or "prompts"),
        help="the prompt directory (default: $PROMPT_VAULT_DIR, else ./prompts)",
    )
    parser.add_argument("--version", action="version", version=version("isumitjha-prompt-vault"))
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    list_parser = commands.add_parser("list", help="list prompts with their titles and tags")
    list_parser.add_argument("--tag", help="only prompts with this tag")
    commands.add_parser("show", help="print a prompt file").add_argument("name", metavar="NAME")
    commands.add_parser(
        "search", help="find prompts whose name, title, tags or text contain TEXT"
    ).add_argument("text", metavar="TEXT")
    render_parser = commands.add_parser(
        "render", help="print a prompt with its variables filled in"
    )
    render_parser.add_argument("name", metavar="NAME")
    render_parser.add_argument("values", nargs="*", metavar="VARIABLE=VALUE")
    commands.add_parser("lint", help="check every prompt file and report all problems")
    commands.add_parser("new", help="create a prompt file from a template").add_argument(
        "name", metavar="NAME"
    )
    commands.add_parser("export", help="print every prompt as JSON")
    args = parser.parse_args(argv)
    try:
        return run(args)
    except PromptError as exc:
        print(f"prompt-vault: {printable(str(exc))}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
