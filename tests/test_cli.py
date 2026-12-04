import json
import os
from pathlib import Path

import pytest

from prompt_vault.cli import Prompt, PromptError, main, parse

PROMPTS = {
    "code-review": """\
---
title: Review a pull request
tags: code, review
variables: language, diff
---
You are reviewing a pull request written in {{language}}.

List real problems first (bugs, missing tests, unclear names), then smaller suggestions.

{{diff}}
""",
    "explain-error": """\
---
title: Explain an error message
tags: debugging
variables: error
---
Explain what the error below means and how to confirm the most likely cause.
If a stack trace is included, point to the frame that matters.

{{error}}
""",
    "release-notes": """\
---
title: Draft release notes
tags: release, writing
variables: version, changes
---
Write release notes for version {{version}} from the changes below.

Changes:
{{changes}}
""",
}


@pytest.fixture
def vault(tmp_path, monkeypatch):
    directory = tmp_path / "prompts"
    directory.mkdir()
    for name, text in PROMPTS.items():
        (directory / f"{name}.md").write_text(text, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PROMPT_VAULT_DIR", raising=False)
    return directory


def test_parse_reads_front_matter_and_body():
    assert parse(Path("prompts/code-review.md"), PROMPTS["code-review"]) == Prompt(
        name="code-review",
        title="Review a pull request",
        tags=("code", "review"),
        variables=("language", "diff"),
        body="You are reviewing a pull request written in {{language}}.\n\n"
        "List real problems first (bugs, missing tests, unclear names), then smaller suggestions."
        "\n\n{{diff}}",
    )


def test_tags_and_variables_are_optional():
    prompt = parse(Path("plain.md"), "---\ntitle: Plain\ntags:\n---\n\nHello\n\n")
    assert (prompt.tags, prompt.variables, prompt.body) == ((), (), "Hello")


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("", "x.md:1: expected '---' to start the front matter"),
        ("title: No markers\n", "x.md:1: expected '---' to start the front matter"),
        ("---\ntitle: Open\nbody\n", "x.md:3: expected 'title:', 'tags:', 'variables:' or '---'"),
        ("---\ntitle: Open\n", "x.md:1: the front matter is not closed with '---'"),
        ("---\ntags: a\n---\n", "x.md:1: the front matter has no title"),
        ("---\ntitle:\n---\n", "x.md:1: the front matter has no title"),
        ("---\ntitle: A\nauthor: someone\n---\n", "x.md:3: expected 'title:', 'tags:',"),
        ("---\ntitle: A\n\n---\n", "x.md:3: expected 'title:', 'tags:', 'variables:' or '---'"),
        ("---\n  title: A\n---\n", "x.md:2: expected 'title:', 'tags:', 'variables:' or '---'"),
        ("---\ntitle: A\ntitle: B\n---\n", "x.md:3: title is set twice"),
        ("---\ntitle: A\ntags: [code, review]\n---\n", "x.md:3: invalid tag '[code'"),
        ("---\ntitle: A\ntags: code,,review\n---\n", "x.md:3: invalid tag ''"),
        ("---\ntitle: A\nvariables: 2nd\n---\n", "x.md:3: invalid variable '2nd'"),
        ("---\ntitle: A\nvariables: user-name\n---\n", "x.md:3: invalid variable 'user-name'"),
    ],
)
def test_parse_rejects_what_it_does_not_understand(text, error):
    with pytest.raises(PromptError) as exc:
        parse(Path("x.md"), text)
    assert str(exc.value).startswith(error)


def test_list_shows_name_title_and_tags(vault, capsys):
    assert main(["list"]) == 0
    assert capsys.readouterr().out == (
        "code-review    Review a pull request     code, review\n"
        "explain-error  Explain an error message  debugging\n"
        "release-notes  Draft release notes       release, writing\n"
    )


def test_list_filters_by_tag_ignoring_case(vault, capsys):
    assert main(["list", "--tag", "Review"]) == 0
    assert capsys.readouterr().out == "code-review  Review a pull request  code, review\n"
    assert main(["list", "--tag", "security"]) == 1
    assert capsys.readouterr().out == ""


def test_directory_comes_from_the_flag_then_the_environment(tmp_path, monkeypatch, capsys):
    for name in ("team", "mine"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "hello.md").write_text(f"---\ntitle: From {name}\n---\nHi\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PROMPT_VAULT_DIR", "team")
    assert main(["list"]) == 0
    assert main(["--dir", "mine", "list"]) == 0
    assert capsys.readouterr().out == "hello  From team\nhello  From mine\n"


def test_prompts_are_sorted_by_name(tmp_path, capsys):
    for name in ("a-b", "a", "B"):
        (tmp_path / f"{name}.md").write_text(f"---\ntitle: Prompt {name}\n---\n")
    assert main(["--dir", str(tmp_path), "list"]) == 0
    assert capsys.readouterr().out == "B    Prompt B\na    Prompt a\na-b  Prompt a-b\n"


def test_missing_directory_exits_two(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PROMPT_VAULT_DIR", raising=False)
    assert main(["list"]) == 2
    assert "prompts is not a directory" in capsys.readouterr().err


def test_show_prints_the_file_as_stored(vault, capsys):
    assert main(["show", "release-notes"]) == 0
    assert capsys.readouterr().out == PROMPTS["release-notes"]


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("explain-error", "explain-error"),
        ("PULL REQUEST", "code-review"),
        ("writing", "release-notes"),
        ("stack trace", "explain-error"),
    ],
)
def test_search_looks_at_name_title_tags_and_body(vault, capsys, text, found):
    assert main(["search", text]) == 0
    assert capsys.readouterr().out.split()[0] == found


def test_search_without_matches_exits_one(vault, capsys):
    assert main(["search", "kubernetes"]) == 1
    assert capsys.readouterr().out == ""


def test_render_fills_in_every_variable(vault, capsys):
    changes = "changes=- Add retries to the upload client\n- Fix a crash on empty config files"
    assert main(["render", "release-notes", "version=1.4.0", changes]) == 0
    assert capsys.readouterr().out == (
        "Write release notes for version 1.4.0 from the changes below.\n"
        "\n"
        "Changes:\n"
        "- Add retries to the upload client\n"
        "- Fix a crash on empty config files\n"
    )


def test_values_are_inserted_literally_and_never_expanded(vault, capsys):
    value = r"{{language}} {{ 7 * 7 }} $(touch pwned) \1 \g<0>"
    assert main(["render", "code-review", "language=Go", f"diff={value}"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("You are reviewing a pull request written in Go.\n")
    assert out.endswith(f"\n\n{value}\n")
    assert not Path("pwned").exists()


def test_only_plain_placeholders_are_replaced(vault, capsys):
    text = "---\ntitle: T\nvariables: name\n---\n{{name}} {{ name }} {{user.name}} {{7*7}} {name}\n"
    (vault / "literal.md").write_text(text)
    assert main(["render", "literal", "name=Ada"]) == 0
    assert capsys.readouterr().out == "Ada {{ name }} {{user.name}} {{7*7}} {name}\n"


@pytest.mark.parametrize(
    ("values", "error"),
    [
        ([], "code-review needs a value for language, diff"),
        (["language=Go"], "code-review needs a value for diff"),
        (["language=Go", "diff=", "tone=kind"], "code-review has no variable tone (it takes: "),
        (["language=Go", "diff"], "expected VARIABLE=VALUE, got 'diff'"),
        (["language=Go", "language=Rust", "diff="], "language is given more than once"),
    ],
)
def test_missing_or_unknown_variables_exit_two(vault, capsys, values, error):
    assert main(["render", "code-review", *values]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith(f"prompt-vault: {error}")


def test_render_refuses_placeholders_that_are_not_declared(vault, capsys):
    (vault / "typo.md").write_text("---\ntitle: Typo\nvariables: language\n---\n{{langauge}}\n")
    assert main(["render", "typo", "language=Go"]) == 2
    err = capsys.readouterr().err
    assert err == "prompt-vault: typo uses {{langauge}}, missing from its variables\n"


def test_names_are_never_used_as_paths(vault, capsys):
    outside = vault.parent / "secret.md"
    outside.write_text("---\ntitle: Outside\n---\nnot for printing\n")
    for name in ("missing", "../secret", str(outside.with_suffix("")), "code-review.md"):
        assert main(["show", name]) == 2
        captured = capsys.readouterr()
        assert f"no prompt named {name!r} in prompts" in captured.err
        assert "not for printing" not in captured.out + captured.err


def test_malformed_file_is_reported_with_file_and_line(vault, capsys):
    (vault / "broken.md").write_text("---\ntitle: Broken\nauthor: someone\n---\n")
    assert main(["list"]) == 2
    assert capsys.readouterr().err == (
        "prompt-vault: prompts/broken.md:3: expected 'title:', 'tags:', 'variables:' or '---'\n"
    )
    assert main(["show", "code-review"]) == 0


def test_non_utf8_file_exits_two(vault, capsys):
    (vault / "latin.md").write_bytes("---\ntitle: Café\n---\n".encode("latin-1"))
    assert main(["show", "latin"]) == 2
    assert capsys.readouterr().err == "prompt-vault: prompts/latin.md is not UTF-8 text\n"


def test_byte_order_mark_and_windows_line_endings_are_accepted(vault, capsys):
    text = "﻿---\r\ntitle: Windows\r\nvariables: name\r\n---\r\nHello {{name}}\r\n"
    (vault / "windows.md").write_bytes(text.encode())
    assert main(["render", "windows", "name=Ada"]) == 0
    assert capsys.readouterr().out == "Hello Ada\n"


def test_hidden_files_are_skipped_and_links_are_refused(vault, capsys):
    (vault / ".#code-review.md").write_text("editor lock file")
    assert main(["list"]) == 0
    assert ".#" not in capsys.readouterr().out
    (vault / "linked.md").symlink_to(vault / "code-review.md")
    assert main(["show", "linked"]) == 2
    assert "prompts/linked.md is a symbolic link" in capsys.readouterr().err


@pytest.mark.parametrize(
    "command", [["list"], ["search", "review"], ["show", "code-review"], ["lint"], ["export"]]
)
def test_unreadable_directory_exits_two(vault, capsys, command):
    vault.chmod(0)
    try:
        if os.access(vault, os.R_OK):
            pytest.skip("running with permissions that ignore file modes")
        assert main(command) == 2
        assert capsys.readouterr().err == "prompt-vault: cannot read prompts: Permission denied\n"
    finally:
        vault.chmod(0o755)


def test_named_pipes_are_refused_without_reading_them(vault, capsys):
    os.mkfifo(vault / "pipe.md")
    for command in (["list"], ["show", "pipe"], ["export"]):
        assert main(command) == 2
        assert capsys.readouterr().err == "prompt-vault: prompts/pipe.md is not a regular file\n"


def test_file_names_that_are_not_utf8_are_refused(vault, monkeypatch, capsys):
    # On Linux such a name arrives with surrogate escapes; macOS cannot create one at all.
    name = os.fsdecode(b"caf\xe9")
    monkeypatch.setattr(Path, "iterdir", lambda self: iter([self / f"{name}.md"]))
    for command in (["list"], ["show", name], ["export"]):
        assert main(command) == 2
        assert capsys.readouterr().err == (
            "prompt-vault: prompts/caf\ufffd.md is not a valid UTF-8 file name\n"
        )


def test_names_titles_and_errors_are_printed_without_control_characters(vault, capsys):
    (vault / "red\x1b[31m.md").write_text("---\ntitle: \x1b]0;Owned\x07Escape\x1b[2J\n---\n")
    assert main(["search", "escape"]) == 0
    assert capsys.readouterr().out == "red?[31m  ?]0;Owned?Escape?[2J\n"
    (vault / "red\x1b[31m.md").write_text("---\ntitle: Unclosed\n")
    assert main(["list"]) == 2
    assert capsys.readouterr().err == (
        "prompt-vault: prompts/red?[31m.md:1: the front matter is not closed with '---'\n"
    )


def test_lint_passes_a_clean_library(vault, capsys):
    assert main(["lint"]) == 0
    assert capsys.readouterr().out == "3 prompts, no problems\n"


def test_lint_reports_every_problem_in_one_run(vault, capsys):
    typo = (
        "---\ntitle: Typo\nvariables: language, tone\n---\n\nIn {{langauge}}.\n{{langauge}} {{x}}\n"
    )
    (vault / "typo.md").write_text(typo)
    (vault / "broken.md").write_text("---\ntitle: Broken\nauthor: someone\n---\n")
    (vault / "latin.md").write_bytes("---\ntitle: Café\n---\n".encode("latin-1"))
    os.mkfifo(vault / "pipe.md")
    (vault / "red\x1b[31m.md").write_text("---\ntitle: Unclosed\n")
    assert main(["lint"]) == 1
    assert capsys.readouterr().out.splitlines() == [
        "prompts/broken.md:3: expected 'title:', 'tags:', 'variables:' or '---'",
        "prompts/latin.md is not UTF-8 text",
        "prompts/pipe.md is not a regular file",
        "prompts/red?[31m.md:1: the front matter is not closed with '---'",
        "prompts/typo.md:3: variable language is never used",
        "prompts/typo.md:3: variable tone is never used",
        "prompts/typo.md:6: {{langauge}} is not listed in variables",
        "prompts/typo.md:7: {{x}} is not listed in variables",
    ]


def test_lint_reports_file_names_that_are_not_utf8(vault, monkeypatch, capsys):
    name = os.fsdecode(b"caf\xe9.md")
    monkeypatch.setattr(Path, "iterdir", lambda self: iter([self / name, self / "code-review.md"]))
    assert main(["lint"]) == 1
    assert capsys.readouterr().out == "prompts/caf\ufffd.md is not a valid UTF-8 file name\n"


def test_lint_ignores_placeholders_in_the_front_matter(vault, capsys):
    (vault / "title.md").write_text("---\ntitle: About {{x}}\nvariables: x\n---\n{{x}}\n")
    assert main(["lint"]) == 0
    capsys.readouterr()
    (vault / "title.md").write_text("---\ntitle: About {{x}}\n---\nNo placeholders\n")
    assert main(["lint"]) == 0


def test_lint_without_a_directory_exits_two(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PROMPT_VAULT_DIR", raising=False)
    assert main(["lint"]) == 2
    assert "prompts is not a directory" in capsys.readouterr().err


def test_new_creates_a_valid_prompt_and_prints_its_path(vault, capsys):
    assert main(["new", "summarize_incident-report"]) == 0
    assert capsys.readouterr().out == "prompts/summarize_incident-report.md\n"
    assert (vault / "summarize_incident-report.md").read_text() == (
        "---\ntitle: Summarize incident report\ntags:\nvariables:\n---\nWrite the prompt here.\n"
    )
    assert main(["lint"]) == 0
    assert main(["render", "summarize_incident-report"]) == 0


def test_new_creates_the_directory_but_not_its_parents(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PROMPT_VAULT_DIR", "team/prompts")
    assert main(["new", "first"]) == 2
    assert "cannot create team/prompts: No such file or directory" in capsys.readouterr().err
    assert not (tmp_path / "team").exists()
    (tmp_path / "team").mkdir()
    assert main(["new", "first"]) == 0
    assert (tmp_path / "team" / "prompts" / "first.md").is_file()


def test_new_never_overwrites_files_or_follows_links(vault, capsys):
    assert main(["new", "code-review"]) == 2
    assert "cannot create prompts/code-review.md: File exists" in capsys.readouterr().err
    assert (vault / "code-review.md").read_text() == PROMPTS["code-review"]
    (vault / "dangling.md").symlink_to(vault.parent / "elsewhere.md")
    assert main(["new", "dangling"]) == 2
    assert not (vault.parent / "elsewhere.md").exists()


def test_new_only_accepts_plain_names(vault, capsys):
    before = sorted(vault.parent.rglob("*"))
    for name in ("../outside", str(vault.parent / "outside"), "a/b", ".hidden", "x.md", "", "é"):
        assert main(["new", name]) == 2
        assert f"invalid prompt name {name!r}" in capsys.readouterr().err
    assert sorted(vault.parent.rglob("*")) == before


def test_export_prints_every_prompt_as_json(vault, capsys):
    assert main(["export"]) == 0
    exported = json.loads(capsys.readouterr().out)
    assert [prompt["name"] for prompt in exported] == list(PROMPTS)
    assert exported[2] == {
        "name": "release-notes",
        "title": "Draft release notes",
        "tags": ["release", "writing"],
        "variables": ["version", "changes"],
        "body": "Write release notes for version {{version}} from the changes below.\n\n"
        "Changes:\n{{changes}}",
    }


def test_export_keeps_text_readable_and_stable(vault, capsys):
    (vault / "café.md").write_text("---\ntitle: Résumé\n---\nDéjà vu\n")
    assert main(["export"]) == 0
    first = capsys.readouterr().out
    assert '"title": "Résumé"' in first
    assert main(["export"]) == 0
    assert capsys.readouterr().out == first


def test_export_of_an_empty_library_is_an_empty_list(tmp_path, capsys):
    assert main(["--dir", str(tmp_path), "export"]) == 0
    assert capsys.readouterr().out == "[]\n"


def test_export_fails_on_a_malformed_file_without_partial_output(vault, capsys):
    (vault / "broken.md").write_text("---\ntitle: Broken\n")
    assert main(["export"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "prompts/broken.md:1: the front matter is not closed with '---'" in captured.err


def test_export_escapes_control_characters(vault, capsys):
    (vault / "title.md").write_text("---\ntitle: \x1b]0;Owned\x07\n---\n")
    assert main(["export"]) == 0
    out = capsys.readouterr().out
    assert "\x1b" not in out
    assert json.loads(out)[-1]["title"] == "\x1b]0;Owned\x07"
