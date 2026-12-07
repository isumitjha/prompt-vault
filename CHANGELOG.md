# Changelog

Notable changes to this project. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.2.0]

### Added

- `lint` checks every prompt file and reports all problems, each with its file and, where there is one, its line: malformed or unreadable files, placeholders missing from `variables`, and variables the text never uses.
- `new NAME` creates a prompt file from a template and prints its path. It creates the prompt directory if needed, but not its parents, and never replaces an existing file.
- `export` prints every prompt (name, title, tags, variables and body) as JSON, sorted by name, for scripts and other tools.

## [0.1.0]

### Added

- Prompts are Markdown files with a small, strictly parsed front matter (`title`, `tags`, `variables`); a malformed file is reported with its path and line number.
- `list` (with `--tag`), `show` and `search` commands; `list` and `search` exit 1 when nothing matches.
- `render` fills `{{variable}}` placeholders by plain text substitution and fails on missing, unknown or undeclared variables.
- The prompt directory is `./prompts` by default, or `--dir` or `PROMPT_VAULT_DIR`; one that cannot be read is an error, not an empty library. Prompt names are never used as paths, and symbolic links, named pipes and other files that are not regular files or whose names are not UTF-8 are refused.
- File names and titles are shown with control characters replaced by `?` in `list`, `search` and error messages; `show` and `render` print the prompt text as stored.
