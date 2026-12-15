"""Command-line interface for `commit-craft`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from . import __version__
from .analyzer import ContentProvider, analyze_diff
from .generator import generate_commit_message
from .git_utils import (
    GitError,
    get_rev_diff,
    get_staged_diff,
    make_rev_content_provider,
    make_staged_content_provider,
    run_git_commit,
)
from .hooks import install_git_hook, uninstall_git_hook
from .linter import ALLOWED_TYPES, lint_commit_message
from .llm import LLMConfig, LLMRefinementError, refine_proposal_with_llm


def _load_diff_source(
    *,
    use_stdin: bool,
    diff_file: str | None,
    rev_range: str | None,
    repo: str | None,
) -> tuple[str, ContentProvider | None]:
    if diff_file:
        path = Path(diff_file)
        if not path.is_file():
            raise FileNotFoundError(f"Diff file not found: {diff_file}")
        return path.read_text(encoding="utf-8", errors="replace"), None

    if use_stdin:
        return sys.stdin.read(), None

    if rev_range:
        diff_text = get_rev_diff(rev_range, cwd=repo)
        provider = make_rev_content_provider(rev_range, cwd=repo)
        return diff_text, provider

    diff_text = get_staged_diff(cwd=repo)
    provider = make_staged_content_provider(cwd=repo)
    return diff_text, provider


def _cmd_generate(args: argparse.Namespace) -> int:
    try:
        diff_text, provider = _load_diff_source(
            use_stdin=args.stdin,
            diff_file=args.diff_file,
            rev_range=args.rev,
            repo=args.repo,
        )
    except (FileNotFoundError, GitError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if not diff_text.strip():
        print(
            "error: no diff content found (stage changes with `git add` or pass `--stdin`).",
            file=sys.stderr,
        )
        return 1

    proposal = generate_commit_message(
        diff_text,
        content_provider=provider,
        type_override=args.type,
        scope_override=args.scope,
        no_scope=args.no_scope,
        include_body=not args.no_body,
        max_length=args.max_length,
    )

    if args.llm != "none":
        llm_cfg = LLMConfig(
            provider=args.llm,
            url=args.llm_url,
            model=args.llm_model,
            timeout=args.llm_timeout,
        )
        try:
            proposal = refine_proposal_with_llm(
                proposal,
                diff_text,
                llm_cfg,
                max_length=args.max_length,
                strict=args.strict_llm,
            )
        except LLMRefinementError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1

    if args.commit:
        try:
            out = run_git_commit(proposal.message, cwd=args.repo)
        except GitError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if args.json:
            payload = proposal.to_dict()
            payload["committed"] = True
            payload["git_output"] = out
            print(json.dumps(payload, indent=2))
        else:
            print(proposal.message)
            if out:
                print(f"\n{out}", file=sys.stderr)
        return 0

    if args.json:
        print(json.dumps(proposal.to_dict(), indent=2))
    else:
        print(proposal.message)
        if proposal.llm_warning:
            print(f"\nwarning: {proposal.llm_warning}", file=sys.stderr)
        if args.explain:
            print("\n--- analysis ---", file=sys.stderr)
            print(
                f"type: {proposal.change_type} (scores: {proposal.analysis.type_scores})",
                file=sys.stderr,
            )
            print(f"scope: {proposal.scope or '(none)'}", file=sys.stderr)
            print(f"breaking: {proposal.breaking}", file=sys.stderr)
            for reason in proposal.analysis.reasons:
                print(f"  - {reason}", file=sys.stderr)

    return 0


def _cmd_analyze(args: argparse.Namespace) -> int:
    try:
        diff_text, provider = _load_diff_source(
            use_stdin=args.stdin,
            diff_file=args.diff_file,
            rev_range=args.rev,
            repo=args.repo,
        )
    except (FileNotFoundError, GitError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if not diff_text.strip():
        print("error: no diff content found.", file=sys.stderr)
        return 1

    analysis = analyze_diff(diff_text, content_provider=provider)
    if args.json:
        print(json.dumps(analysis.to_dict(), indent=2))
        return 0

    print(f"Change type : {analysis.change_type}")
    print(f"Scope       : {analysis.scope or '(none)'}")
    print(f"Breaking    : {'yes' if analysis.is_breaking else 'no'}")
    print(
        f"Files       : {len(analysis.files)} (+{analysis.total_additions}/-{analysis.total_deletions})"
    )
    if analysis.type_scores:
        scores_str = ", ".join(
            f"{k}={v}" for k, v in sorted(analysis.type_scores.items(), key=lambda kv: -kv[1])
        )
        print(f"Scores      : {scores_str}")
    if analysis.reasons:
        print("Signals:")
        for reason in analysis.reasons:
            print(f"  - {reason}")
    if analysis.breaking_changes:
        print("Breaking changes:")
        for bc in analysis.breaking_changes:
            print(f"  - [{bc.kind}] {bc.detail}")
    return 0


def _cmd_lint(args: argparse.Namespace) -> int:
    raw_message: str
    if args.message is not None:
        raw_message = args.message
    elif args.stdin:
        raw_message = sys.stdin.read()
    elif args.file:
        path = Path(args.file)
        if not path.is_file():
            print(f"error: commit message file not found: {args.file}", file=sys.stderr)
            return 2
        raw_message = path.read_text(encoding="utf-8", errors="replace")
    else:
        print(
            "error: provide a commit message file path, `-m/--message`, or `--stdin`.",
            file=sys.stderr,
        )
        return 2

    result = lint_commit_message(
        raw_message,
        max_length=args.max_length,
        allow_merge=not args.no_allow_merge,
    )

    if args.json:
        print(json.dumps(result.to_dict(), indent=2))
        return 0 if result.valid else 1

    if args.quiet:
        return 0 if result.valid else 1

    if result.skipped_reason:
        print(f"ok (skipped): {result.skipped_reason}")
        return 0

    if result.valid:
        print(f"ok: `{result.header}`")
        for warn in result.warnings:
            print(f"  warning [{warn.code}] line {warn.line}: {warn.message}")
            if warn.hint:
                print(f"    hint: {warn.hint}")
        return 0

    print(f"invalid commit message: `{result.header}`", file=sys.stderr)
    for issue in result.issues:
        print(
            f"  {issue.severity} [{issue.code}] line {issue.line}: {issue.message}",
            file=sys.stderr,
        )
        if issue.hint:
            print(f"    hint: {issue.hint}", file=sys.stderr)
    return 1


def _cmd_install_hook(args: argparse.Namespace) -> int:
    hook_names = ["commit-msg", "prepare-commit-msg"] if args.all_hooks else [args.hook]
    results = []
    try:
        for name in hook_names:
            if args.uninstall:
                res = uninstall_git_hook(hook_name=name, repo_path=args.repo, force=args.force)
            else:
                res = install_git_hook(
                    hook_name=name,
                    repo_path=args.repo,
                    max_length=args.max_length,
                    allow_merge=not args.no_allow_merge,
                    force=args.force,
                    dry_run=args.dry_run,
                )
            results.append(res)
    except (GitError, FileExistsError, PermissionError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps([r.to_dict() for r in results], indent=2))
        return 0

    for res in results:
        print(f"{res.action}: {res.hook_name} -> {res.hook_path}")
        if args.dry_run and res.script:
            print(res.script)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="commit-craft",
        description=(
            "Diff-aware Conventional Commit generator and commit-msg hook linter "
            "(works 100% offline via AST/diff heuristics or optional local LLMs)."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    subparsers = parser.add_subparsers(dest="command", required=True)

    # generate
    gen = subparsers.add_parser(
        "generate",
        aliases=["gen"],
        help="Generate a Conventional Commit message from staged changes or unified diff",
    )
    gen_src = gen.add_mutually_exclusive_group()
    gen_src.add_argument("--stdin", action="store_true", help="Read unified diff from stdin")
    gen_src.add_argument("--diff-file", metavar="PATH", help="Read unified diff from a file")
    gen_src.add_argument(
        "--rev", metavar="RANGE", help="Analyze a git revision range (e.g. HEAD~1..HEAD)"
    )
    gen.add_argument(
        "--repo", metavar="DIR", help="Path to git repository (defaults to current directory)"
    )
    gen.add_argument("--type", choices=sorted(ALLOWED_TYPES), help="Override inferred commit type")
    gen.add_argument("--scope", help="Override inferred scope")
    gen.add_argument("--no-scope", action="store_true", help="Omit scope from the commit header")
    gen.add_argument(
        "--no-body", action="store_true", help="Output only the header (and breaking footer if any)"
    )
    gen.add_argument(
        "--max-length", type=int, default=72, help="Maximum header length (default: 72)"
    )
    gen.add_argument(
        "--explain", action="store_true", help="Print heuristic scores and AST signals to stderr"
    )
    gen.add_argument("--json", action="store_true", help="Emit structured JSON output")
    gen.add_argument(
        "--commit", action="store_true", help="Run `git commit` with the generated message"
    )
    gen.add_argument(
        "--llm",
        choices=("none", "ollama", "openai"),
        default="none",
        help="Optional LLM refinement backend (default: none / offline)",
    )
    gen.add_argument("--llm-url", help="Override Ollama or OpenAI-compatible endpoint URL")
    gen.add_argument("--llm-model", help="Override LLM model name")
    gen.add_argument(
        "--llm-timeout", type=float, default=20.0, help="HTTP timeout in seconds (default: 20)"
    )
    gen.add_argument(
        "--strict-llm",
        action="store_true",
        help="Fail instead of falling back to offline heuristics when LLM refinement fails",
    )
    gen.set_defaults(func=_cmd_generate)

    # analyze
    ana = subparsers.add_parser(
        "analyze",
        help="Inspect diff classification, inferred scope, AST symbol changes, and breaking changes",
    )
    ana_src = ana.add_mutually_exclusive_group()
    ana_src.add_argument("--stdin", action="store_true", help="Read unified diff from stdin")
    ana_src.add_argument("--diff-file", metavar="PATH", help="Read unified diff from a file")
    ana_src.add_argument("--rev", metavar="RANGE", help="Analyze a git revision range")
    ana.add_argument("--repo", metavar="DIR", help="Path to git repository")
    ana.add_argument("--json", action="store_true", help="Emit structured JSON output")
    ana.set_defaults(func=_cmd_analyze)

    # lint
    lnt = subparsers.add_parser(
        "lint",
        help="Validate a commit message against Conventional Commits 1.0.0 rules",
    )
    lnt.add_argument(
        "file", nargs="?", help="Path to commit message file (e.g. .git/COMMIT_EDITMSG)"
    )
    lnt.add_argument("-m", "--message", help="Commit message text to validate directly")
    lnt.add_argument("--stdin", action="store_true", help="Read commit message from stdin")
    lnt.add_argument(
        "--max-length", type=int, default=72, help="Maximum header length (default: 72)"
    )
    lnt.add_argument(
        "--no-allow-merge",
        action="store_true",
        help="Do not skip validation for git merge/revert/fixup commits",
    )
    lnt.add_argument("--json", action="store_true", help="Emit structured JSON output")
    lnt.add_argument(
        "-q", "--quiet", action="store_true", help="Suppress output and rely on exit code only"
    )
    lnt.set_defaults(func=_cmd_lint)

    # install-hook
    ih = subparsers.add_parser(
        "install-hook",
        help="Install or uninstall git commit-msg / prepare-commit-msg hooks",
    )
    ih.add_argument(
        "--hook",
        choices=("commit-msg", "prepare-commit-msg"),
        default="commit-msg",
        help="Hook to install (default: commit-msg)",
    )
    ih.add_argument(
        "--all-hooks",
        action="store_true",
        help="Install or uninstall both commit-msg and prepare-commit-msg hooks",
    )
    ih.add_argument(
        "--repo", metavar="DIR", help="Path to git repository (defaults to current directory)"
    )
    ih.add_argument(
        "--max-length",
        type=int,
        default=72,
        help="Max header length enforced by hook (default: 72)",
    )
    ih.add_argument(
        "--no-allow-merge",
        action="store_true",
        help="Enforce strict linting on merge/revert/fixup commits in commit-msg hook",
    )
    ih.add_argument(
        "--force", action="store_true", help="Overwrite or remove non-managed existing hook"
    )
    ih.add_argument(
        "--uninstall", action="store_true", help="Remove installed commit-craft hook(s)"
    )
    ih.add_argument(
        "--dry-run", action="store_true", help="Print generated hook script without writing files"
    )
    ih.add_argument("--json", action="store_true", help="Emit structured JSON output")
    ih.set_defaults(func=_cmd_install_hook)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    return int(args.func(args))
