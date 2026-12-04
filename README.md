# prompt-vault

[![CI](https://github.com/isumitjha/prompt-vault/actions/workflows/ci.yml/badge.svg)](https://github.com/isumitjha/prompt-vault/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Prompts that work get lost in chat histories and scratch files, teammates paste slightly different copies of the same one, and nobody can tell what changed or why. `prompt-vault` keeps prompts as plain Markdown files in a directory of your repository, so they are reviewed, versioned and diffed like code, and gives you a small command line to list, search and fill them in. It works with prompts for any language model, runs entirely offline and has no third-party dependencies.

## Install

Requires Python 3.13+.

```sh
uv tool install git+https://github.com/isumitjha/prompt-vault
```

## Prompt files

Each prompt is a Markdown file in `./prompts`, or in the directory given with `--dir` or the `PROMPT_VAULT_DIR` environment variable. The file name without `.md` is the prompt's name. A short front matter block comes first, then the prompt text. This is `prompts/code-review.md`:

```markdown
---
title: Review a pull request
tags: code, review
variables: language, diff
---
You are reviewing a pull request written in {{language}}.

List real problems first (bugs, missing tests, unclear names), then smaller suggestions.
Quote the lines you mean. If the change looks good, say so in one sentence.

{{diff}}
```

The front matter is a small, strict format of its own, not YAML:

- The file starts with a line that is exactly `---`, and the next such line ends the front matter.
- Every line in between is `key: value`, with no indentation, comments or blank lines.
- `title` is required. `tags` and `variables` are optional, comma-separated lists.
- Tags use letters, digits, `-` and `_`. Variable names use letters, digits and `_` and do not start with a digit.
- Each key appears at most once, and there are no other keys.

`{{name}}` in the text is a placeholder for the variable `name`, which must be listed in `variables`. Anything else in braces, such as `{{ name }}` with spaces, `{{user.name}}` or `{{1 + 1}}`, is plain text.

A file that breaks these rules is rejected with its path and line number:

```console
$ prompt-vault list
prompt-vault: prompts/release-notes.md:3: expected 'title:', 'tags:', 'variables:' or '---'
```

Files and their names must be UTF-8; a byte order mark and Windows line endings are fine. Files whose names start with `.` are ignored. `prompt-vault lint` checks every file at once.

## Usage

`new` starts a prompt from a template and prints the new file's path, so you can open it in your editor straight away. Names use ASCII letters, digits, `-` and `_`, and an existing file is never replaced. The prompt directory is created if it is missing, but its parent must exist, so a mistyped `--dir` fails instead of creating directories:

```console
$ prompt-vault new summarize-incident
prompts/summarize-incident.md
$ cat prompts/summarize-incident.md
---
title: Summarize incident
tags:
variables:
---
Write the prompt here.
$ "$EDITOR" "$(prompt-vault new commit-message)"
```

`list` prints every prompt's name, title and tags. `--tag` keeps the prompts with that tag, ignoring case:

```console
$ prompt-vault list
code-review    Review a pull request     code, review
explain-error  Explain an error message  debugging
release-notes  Draft release notes       release, writing
$ prompt-vault list --tag writing
release-notes  Draft release notes  release, writing
```

`search` finds prompts whose name, title, tags or text contain the given text, ignoring case:

```console
$ prompt-vault search "stack trace"
explain-error  Explain an error message  debugging
```

`show` prints a prompt file as it is stored:

```console
$ prompt-vault show release-notes
---
title: Draft release notes
tags: release, writing
variables: version, changes
---
Write release notes for version {{version}} from the changes below.

Group them under Added, Changed and Fixed, one short line each, written for users.

Changes:
{{changes}}
```

`render` fills in the variables and prints the prompt text, ready to paste or pipe into another tool:

```console
$ prompt-vault render release-notes version=1.4.0 changes="$(git log --format='- %s' v1.3.0..)"
Write release notes for version 1.4.0 from the changes below.

Group them under Added, Changed and Fixed, one short line each, written for users.

Changes:
- Add retries to the upload client
- Fix a crash on empty config files
```

Every listed variable needs a value, and nothing else is accepted, so a typo fails loudly instead of leaving a gap in the prompt:

```console
$ prompt-vault render code-review language=Go
prompt-vault: code-review needs a value for diff
$ prompt-vault render code-review language=Go diff="$(git diff main)" tone=friendly
prompt-vault: code-review has no variable tone (it takes: language, diff)
```

Values are inserted exactly as given, in a single pass: a value that itself contains `{{diff}}` is not expanded again. To copy the result, pipe it to your clipboard tool, such as `pbcopy` on macOS or `wl-copy` on Linux.

`lint` checks every prompt file and reports all problems, not just the first: anything the other commands would reject, placeholders that are not listed in `variables`, and variables the text never uses.

```console
$ prompt-vault lint
prompts/code-review.md:4: variable tone is never used
prompts/explain-error.md:4: variable error is never used
prompts/explain-error.md:9: {{eror}} is not listed in variables
$ echo $?
1
```

`export` prints the whole library as a JSON array, sorted by name, for scripts and other tools. The body is the prompt text without the front matter, with placeholders left in place. If any file is malformed or cannot be read, nothing is printed and the exit code is 2.

```console
$ prompt-vault export
[
  {
    "name": "code-review",
    "title": "Review a pull request",
    "tags": [
      "code",
      "review"
    ],
    "variables": [
      "language",
      "diff"
    ],
    "body": "You are reviewing a pull request written in {{language}}.\n\nList real problems first (bugs, missing tests, unclear names), then smaller suggestions.\nQuote the lines you mean. If the change looks good, say so in one sentence.\n\n{{diff}}"
  },
  ...
]
$ prompt-vault export | jq -r '.[] | select(.tags | index("review")) | .name'
code-review
```

| Exit code | Meaning |
| --------- | ------- |
| 0 | Success |
| 1 | `list` or `search` found no prompts, or `lint` found problems |
| 2 | Invalid arguments, a prompt directory or file that cannot be read, an unknown or malformed prompt, a missing or unknown variable, or a file `new` cannot create |

## Working with git

Keep the prompt directory in the repository it serves, or give the team a repository of its own. A change to a prompt then goes through the same review as code, `git log -p prompts/code-review.md` shows how it evolved, and the one-key-per-line format keeps diffs small. Run `lint` in CI so a broken prompt never reaches the main branch. `lint` is new in 0.2.0, so pin that release or a later one:

```yaml
- run: uvx --from git+https://github.com/isumitjha/prompt-vault@v0.2.0 prompt-vault lint
```

To use a shared library from anywhere, point the environment variable at a checkout of it:

```sh
export PROMPT_VAULT_DIR=~/src/team-prompts/prompts
```

## Privacy and safety

- Everything stays on your machine. There are no network requests and no telemetry.
- Prompt files are read and printed, never executed. Rendering is plain text substitution; nothing in a prompt or a value is evaluated.
- `show` and `render` print the prompt text exactly as it is stored, including any terminal escape codes, so open a prompt from a source you do not trust in an editor first. File names and titles are shown with control characters replaced by `?` in `list`, `search`, `lint` and error messages.
- `new` is the only command that writes. It creates the prompt directory if needed, but not its parents, and never replaces an existing file.
- Prompt names are looked up among the files in the prompt directory, and `new` accepts only plain names, so `../` or an absolute path cannot reach other files. Symbolic links, named pipes and anything else that is not a regular file are refused.
- Prompts are meant to be committed and shared. Do not put secrets, tokens or personal data in them: they stay in the git history even after you delete them.

## Development

```sh
uv sync
uv run ruff check . && uv run ruff format --check . && uv run ty check
uv run pytest
```

Tests work on prompt files in temporary directories. See [CONTRIBUTING.md](CONTRIBUTING.md) and [CHANGELOG.md](CHANGELOG.md).

## License

[MIT](LICENSE)
