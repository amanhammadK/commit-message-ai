# commit-craft (`commit-message-ai`)

Diff-aware Conventional Commit generator and `commit-msg` hook linter. Runs 100% offline using Python AST diffing and static diff heuristics, with optional refinement through local Ollama or OpenAI-compatible endpoints. Zero third-party runtime dependencies (Python 3.10+ stdlib only).

## Architecture

```
  git diff --cached / --stdin / --rev
                  |
                  v
       +--------------------+
       |   diff_parser.py   |  Unified diff -> file status, hunks, line stats
       +--------------------+
                  |
                  +-------------------------------+
                  |                               |
                  v                               v
       +--------------------+          +--------------------+
       |  ast_analyzer.py   |          |    analyzer.py     |
       |  HEAD vs index AST |          |  Path + content    |
       |  public API & CLI  |--------->|  type classifier   |
       |  breaking detector |          |  & scope inferrer  |
       +--------------------+          +--------------------+
                                                  |
                                                  v
                                       +--------------------+
                                       |    generator.py    |
                                       |  Header, body, and |
                                       |  BREAKING CHANGE   |
                                       +--------------------+
                                                  |
                          +-----------------------+-----------------------+
                          | (default: offline)                            | (--llm ollama|openai)
                          v                                               v
                 Conventional Commit                           +--------------------+
                 output / git commit                           |       llm.py       |
                                                               | Optional refiner + |
                                                               | linter.py fallback |
                                                               +--------------------+
```

## Features

- **Offline diff classification:** Classifies changes into `feat`, `fix`, `refactor`, `docs`, `test`, `ci`, `chore`, `perf`, and `build` using path rules, symbol changes, and diff content heuristics.
- **Automatic scope inference:** Derives clean Conventional Commit scopes from changed directories and modules while suppressing redundant scopes (such as `docs(docs)` or `ci(ci)`).
- **Python AST breaking-change detection:** Compares `HEAD` and staged index ASTs (with a unified-diff fallback for stdin) to flag removed public functions, classes, methods, `__all__` exports, removed/tightened parameters, and removed `argparse` CLI flags with `!` and `BREAKING CHANGE:` footers.
- **Conventional Commits 1.0.0 linter (`lint`):** Enforces header syntax, allowed types, header length (`<= 72` by default), imperative mood, no trailing period, blank-line body separation, and `BREAKING CHANGE:` footer formatting.
- **Portable git hooks (`install-hook`):** Installs and uninstalls managed `commit-msg` and `prepare-commit-msg` hooks without overwriting existing custom hooks unless `--force` is passed.
- **Optional LLM refinement:** Refines the heuristic draft via Ollama or any OpenAI-compatible `/v1/chat/completions` endpoint, validating the response against `linter.py` and falling back to offline output if validation or network requests fail.

## Installation

```bash
pip install git+https://github.com/amanhammadK/commit-message-ai.git
```

Verify the installation:

```bash
commit-craft --version
commit-craft --help
```

## Usage Examples

### Generate a commit message from staged changes

```bash
git add src/commit_craft/parser.py tests/test_parser.py
commit-craft generate
```

Sample output:

```text
fix(parser): handle edge cases in parse_header

- Update functions: parse_header
- Update `src/commit_craft/parser.py` (+4/-0)
- Update `tests/test_parser.py` (+3/-0)
```

### Pipe any unified diff from stdin with breaking-change detection

```bash
git diff HEAD~1..HEAD | commit-craft generate --stdin
```

Sample output when a public function or CLI flag is removed:

```text
refactor(client)!: remove deprecated fetch_v1

- Remove functions: fetch_v1

BREAKING CHANGE: Removed public function `fetch_v1` from `src/pkg/client.py`
```

### Inspect heuristic scores and AST analysis

```bash
commit-craft analyze --stdin --json < changes.diff
```

### Lint a commit message (or `commit-msg` hook file)

```bash
commit-craft lint -m "feat(parser): add hunk context extraction"
# ok: `feat(parser): add hunk context extraction`

commit-craft lint -m "Fixed the parser bug."
# invalid commit message: `Fixed the parser bug.`
#   error [CC002] line 1: Header does not match Conventional Commits format `<type>[(<scope>)][!]: <description>`.
#     hint: Example: `fix(parser): handle empty diff input`
```

### Install git hooks

```bash
# Install commit-msg validator into .git/hooks/commit-msg
commit-craft install-hook

# Install both commit-msg and prepare-commit-msg hooks
commit-craft install-hook --all-hooks

# Remove managed hooks
commit-craft install-hook --all-hooks --uninstall
```

### Optional local Ollama or OpenAI-compatible refinement

```bash
# Local Ollama (defaults to http://localhost:11434/api/chat and model llama3.2)
commit-craft generate --llm ollama --llm-model qwen2.5-coder:7b

# OpenAI-compatible endpoint
OPENAI_API_KEY=... commit-craft generate --llm openai --llm-url https://api.openai.com/v1 --llm-model gpt-4o-mini
```

## CLI Reference

| Command | Key Flags | Description |
| --- | --- | --- |
| `commit-craft generate` (`gen`) | `--stdin`, `--diff-file PATH`, `--rev RANGE`, `--type TYPE`, `--scope SCOPE`, `--no-scope`, `--no-body`, `--max-length N`, `--explain`, `--json`, `--commit`, `--llm {none,ollama,openai}`, `--llm-url URL`, `--llm-model MODEL`, `--strict-llm` | Generate a Conventional Commit message from staged changes, a revision range, a diff file, or stdin. |
| `commit-craft analyze` | `--stdin`, `--diff-file PATH`, `--rev RANGE`, `--repo DIR`, `--json` | Print inferred type, scope, heuristic scores, symbol changes, and detected breaking changes. |
| `commit-craft lint` | `[FILE]`, `-m/--message TEXT`, `--stdin`, `--max-length N`, `--no-allow-merge`, `--json`, `-q/--quiet` | Validate a commit message against Conventional Commits 1.0.0 rules. Exits `0` on pass, `1` on lint errors, `2` on input errors. |
| `commit-craft install-hook` | `--hook {commit-msg,prepare-commit-msg}`, `--all-hooks`, `--repo DIR`, `--max-length N`, `--no-allow-merge`, `--force`, `--uninstall`, `--dry-run`, `--json` | Install, update, preview, or uninstall managed git hooks. |

### Lint Rules

| Code | Severity | Rule |
| --- | --- | --- |
| `CC001` | error | Commit message must not be empty after stripping git comments. |
| `CC002` | error | Header must match `<type>[(<scope>)][!]: <description>` with lowercase type and valid scope. |
| `CC003` | error | Commit type must be one of `feat`, `fix`, `refactor`, `docs`, `test`, `ci`, `chore`, `perf`, `build`, `style`, `revert`. |
| `CC004` | error | Header length must not exceed `--max-length` (default `72`). |
| `CC005` | error | Subject description must not end with a trailing period. |
| `CC006` | error | Subject must start with an imperative verb (rejects past tense, gerunds, and 3rd-person singular forms). |
| `CC007` | warning | Subject should start with a lowercase word unless it is a recognized acronym. |
| `CC008` | error | Header and body must be separated by a blank line. |
| `CC009` | error | Breaking change footer must use exact uppercase `BREAKING CHANGE: <description>` or `BREAKING-CHANGE: <description>`. |

## Development

```bash
git clone https://github.com/amanhammadK/commit-message-ai.git
cd commit-message-ai
python -m venv .venv
.venv/bin/pip install -e ".[dev]"

ruff format --check src tests
ruff check src tests
pytest -q
```

## License

MIT License. See [LICENSE](LICENSE).
