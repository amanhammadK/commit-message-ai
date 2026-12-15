"""Conventional Commits 1.0.0 commit-msg linter."""

from __future__ import annotations

import re

from .models import LintIssue, LintResult

ALLOWED_TYPES: frozenset[str] = frozenset(
    {
        "feat",
        "fix",
        "refactor",
        "docs",
        "test",
        "ci",
        "chore",
        "perf",
        "build",
        "style",
        "revert",
    }
)

_HEADER_RE = re.compile(
    r"^(?P<type>[A-Za-z][A-Za-z0-9_-]*)"
    r"(?:\((?P<scope>[^()\r\n]+)\))?"
    r"(?P<breaking>!)?"
    r":\s*(?P<subject>.*)$"
)
_STRICT_HEADER_RE = re.compile(
    r"^(?P<type>[a-z]+)"
    r"(?:\((?P<scope>[a-z0-9][a-z0-9._/-]*)\))?"
    r"(?P<breaking>!)?"
    r": (?P<subject>\S.*)$"
)

_GIT_SKIP_PREFIXES = (
    "Merge ",
    "Revert ",
    "fixup! ",
    "squash! ",
    "amend! ",
)

_UPPERCASE_ALLOWED_TOKENS = {
    "CLI",
    "AST",
    "API",
    "HTTP",
    "HTTPS",
    "JSON",
    "YAML",
    "TOML",
    "SQL",
    "URL",
    "URI",
    "CI",
    "CD",
    "README",
    "LLM",
    "MCP",
    "OS",
    "UI",
    "UX",
    "ID",
    "TLS",
    "SSL",
    "DNS",
    "IP",
    "UTF",
    "POSIX",
}

# Common non-imperative leading verbs mapped to their imperative base form.
_NON_IMPERATIVE_VERBS: dict[str, str] = {
    "added": "add",
    "adding": "add",
    "adds": "add",
    "adjusted": "adjust",
    "adjusting": "adjust",
    "adjusts": "adjust",
    "allowed": "allow",
    "allowing": "allow",
    "allows": "allow",
    "applied": "apply",
    "applying": "apply",
    "applies": "apply",
    "bumped": "bump",
    "bumping": "bump",
    "bumps": "bump",
    "changed": "change",
    "changing": "change",
    "changes": "change",
    "cleaned": "clean",
    "cleaning": "clean",
    "cleans": "clean",
    "configured": "configure",
    "configuring": "configure",
    "configures": "configure",
    "converted": "convert",
    "converting": "convert",
    "converts": "convert",
    "corrected": "correct",
    "correcting": "correct",
    "corrects": "correct",
    "created": "create",
    "creating": "create",
    "creates": "create",
    "deleted": "delete",
    "deleting": "delete",
    "deletes": "delete",
    "deprecated": "deprecate",
    "deprecating": "deprecate",
    "deprecates": "deprecate",
    "disabled": "disable",
    "disabling": "disable",
    "disables": "disable",
    "documented": "document",
    "documenting": "document",
    "documents": "document",
    "dropped": "drop",
    "dropping": "drop",
    "drops": "drop",
    "enabled": "enable",
    "enabling": "enable",
    "enables": "enable",
    "enforced": "enforce",
    "enforcing": "enforce",
    "enforces": "enforce",
    "ensured": "ensure",
    "ensuring": "ensure",
    "ensures": "ensure",
    "extracted": "extract",
    "extracting": "extract",
    "extracts": "extract",
    "fixed": "fix",
    "fixing": "fix",
    "fixes": "fix",
    "formatted": "format",
    "formatting": "format",
    "formats": "format",
    "handled": "handle",
    "handling": "handle",
    "handles": "handle",
    "implemented": "implement",
    "implementing": "implement",
    "implements": "implement",
    "improved": "improve",
    "improving": "improve",
    "improves": "improve",
    "introduced": "introduce",
    "introducing": "introduce",
    "introduces": "introduce",
    "made": "make",
    "making": "make",
    "makes": "make",
    "migrated": "migrate",
    "migrating": "migrate",
    "migrates": "migrate",
    "moved": "move",
    "moving": "move",
    "moves": "move",
    "optimized": "optimize",
    "optimizing": "optimize",
    "optimizes": "optimize",
    "parsed": "parse",
    "parsing": "parse",
    "parses": "parse",
    "patched": "patch",
    "patching": "patch",
    "patches": "patch",
    "pinned": "pin",
    "pinning": "pin",
    "pins": "pin",
    "prevented": "prevent",
    "preventing": "prevent",
    "prevents": "prevent",
    "rebuilt": "rebuild",
    "rebuilding": "rebuild",
    "rebuilds": "rebuild",
    "refactored": "refactor",
    "refactoring": "refactor",
    "refactors": "refactor",
    "removed": "remove",
    "removing": "remove",
    "removes": "remove",
    "renamed": "rename",
    "renaming": "rename",
    "renames": "rename",
    "replaced": "replace",
    "replacing": "replace",
    "replaces": "replace",
    "resolved": "resolve",
    "resolving": "resolve",
    "resolves": "resolve",
    "restored": "restore",
    "restoring": "restore",
    "restores": "restore",
    "reverted": "revert",
    "reverting": "revert",
    "reverts": "revert",
    "rewrote": "rewrite",
    "rewriting": "rewrite",
    "rewrites": "rewrite",
    "simplified": "simplify",
    "simplifying": "simplify",
    "simplifies": "simplify",
    "skipped": "skip",
    "skipping": "skip",
    "skips": "skip",
    "sorted": "sort",
    "sorting": "sort",
    "sorts": "sort",
    "standardized": "standardize",
    "standardizing": "standardize",
    "standardizes": "standardize",
    "supported": "support",
    "supporting": "support",
    "supports": "support",
    "switched": "switch",
    "switching": "switch",
    "switches": "switch",
    "tested": "test",
    "testing": "test",
    "tests": "test",
    "trimmed": "trim",
    "trimming": "trim",
    "trims": "trim",
    "updated": "update",
    "updating": "update",
    "updates": "update",
    "upgraded": "upgrade",
    "upgrading": "upgrade",
    "upgrades": "upgrade",
    "used": "use",
    "using": "use",
    "uses": "use",
    "validated": "validate",
    "validating": "validate",
    "validates": "validate",
    "verified": "verify",
    "verifying": "verify",
    "verifies": "verify",
    "wired": "wire",
    "wiring": "wire",
    "wires": "wire",
    "wrote": "write",
    "writing": "write",
    "writes": "write",
}

# Valid imperative verbs / terms ending in -s, -ed, or -ing that must not be flagged.
_IMPERATIVE_WHITELIST = {
    "access",
    "address",
    "alias",
    "assess",
    "bleed",
    "breed",
    "bring",
    "bypass",
    "compress",
    "cross",
    "decompress",
    "dismiss",
    "embed",
    "express",
    "feed",
    "focus",
    "guess",
    "harness",
    "heed",
    "need",
    "pass",
    "ping",
    "press",
    "process",
    "progress",
    "reprocess",
    "ring",
    "seed",
    "shed",
    "sing",
    "speed",
    "spring",
    "stress",
    "string",
    "suppress",
    "swing",
    "toss",
    "uncompress",
    "weed",
}

_BREAKING_LINE_RE = re.compile(r"^BREAKING[ -]CHANGE(?::\s*(.*))?$", re.IGNORECASE)


def strip_git_comments(raw_message: str) -> str:
    """Strip git scissor sections and comment lines starting with `#`."""
    lines: list[str] = []
    for line in raw_message.splitlines():
        if line.startswith("# ------------------------ >8 ------------------------"):
            break
        if line.startswith("#"):
            continue
        lines.append(line.rstrip())

    # Trim leading and trailing blank lines
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join(lines)


def _check_imperative_mood(subject: str) -> tuple[bool, str | None]:
    """Return (is_imperative, suggested_verb) for the leading verb of a subject."""
    stripped = subject.strip()
    if not stripped:
        return True, None
    first_token = stripped.split()[0]
    cleaned = first_token.strip("`\"'()[]:,")
    if not cleaned or not cleaned.isalpha():
        return True, None

    lower = cleaned.lower()
    if lower in _IMPERATIVE_WHITELIST:
        return True, None

    if lower in _NON_IMPERATIVE_VERBS:
        return False, _NON_IMPERATIVE_VERBS[lower]

    # Heuristic fallback for uncommon past-tense / gerund verbs
    if len(lower) >= 6 and lower.endswith("ing"):
        return False, lower[:-3]
    if len(lower) >= 6 and lower.endswith("ied"):
        return False, lower[:-3] + "y"
    if len(lower) >= 6 and lower.endswith("ed") and not lower.endswith(("eed", "ted")):
        return False, lower[:-2]
    if len(lower) >= 6 and lower.endswith("ies"):
        return False, lower[:-3] + "y"

    return True, None


def lint_commit_message(
    raw_message: str,
    *,
    max_length: int = 72,
    allow_merge: bool = True,
    allowed_types: frozenset[str] = ALLOWED_TYPES,
) -> LintResult:
    """Validate a commit message against Conventional Commits 1.0.0 rules."""
    cleaned = strip_git_comments(raw_message)
    if not cleaned:
        return LintResult(
            valid=False,
            header="",
            issues=(
                LintIssue(
                    code="CC001",
                    severity="error",
                    message="Commit message is empty.",
                    line=1,
                    hint="Provide a Conventional Commit header like `feat(scope): add feature`.",
                ),
            ),
        )

    lines = cleaned.splitlines()
    header = lines[0]

    if allow_merge and header.startswith(_GIT_SKIP_PREFIXES):
        return LintResult(
            valid=True,
            header=header,
            skipped_reason="Git-generated merge, revert, or autosquash commit message.",
        )

    issues: list[LintIssue] = []
    commit_type: str | None = None
    scope: str | None = None
    breaking = False
    subject: str | None = None

    strict_match = _STRICT_HEADER_RE.match(header)
    loose_match = _HEADER_RE.match(header)

    if not loose_match:
        issues.append(
            LintIssue(
                code="CC002",
                severity="error",
                message="Header does not match Conventional Commits format `<type>[(<scope>)][!]: <description>`.",
                line=1,
                hint="Example: `fix(parser): handle empty diff input`",
            )
        )
    else:
        raw_type = loose_match.group("type")
        raw_scope = loose_match.group("scope")
        breaking = bool(loose_match.group("breaking"))
        raw_subject = loose_match.group("subject")

        commit_type = raw_type
        scope = raw_scope
        subject = raw_subject

        if raw_type != raw_type.lower():
            issues.append(
                LintIssue(
                    code="CC002",
                    severity="error",
                    message=f"Commit type `{raw_type}` must be lowercase.",
                    line=1,
                    hint=f"Use `{raw_type.lower()}` instead.",
                )
            )

        if raw_type.lower() not in allowed_types:
            issues.append(
                LintIssue(
                    code="CC003",
                    severity="error",
                    message=f"Unknown commit type `{raw_type}`.",
                    line=1,
                    hint=f"Allowed types: {', '.join(sorted(allowed_types))}.",
                )
            )

        if raw_scope is not None and not re.match(r"^[a-z0-9][a-z0-9._/-]*$", raw_scope):
            issues.append(
                LintIssue(
                    code="CC002",
                    severity="error",
                    message=f"Invalid scope `{raw_scope}`: scope must be lowercase alphanumeric (`a-z0-9._/-`).",
                    line=1,
                )
            )

        if not raw_subject.strip():
            issues.append(
                LintIssue(
                    code="CC002",
                    severity="error",
                    message="Commit description after `: ` must not be empty.",
                    line=1,
                )
            )
        elif not strict_match and ": " not in header:
            issues.append(
                LintIssue(
                    code="CC002",
                    severity="error",
                    message="Header must contain a single space after the colon (`: `).",
                    line=1,
                )
            )

    # Rule CC004: header length <= max_length
    if len(header) > max_length:
        issues.append(
            LintIssue(
                code="CC004",
                severity="error",
                message=f"Header is {len(header)} characters (maximum is {max_length}).",
                line=1,
                hint="Shorten the subject and move extra detail to the commit body.",
            )
        )

    # Subject-specific rules
    if subject and subject.strip():
        stripped_subject = subject.strip()

        # Rule CC005: no trailing period
        if stripped_subject.endswith("."):
            issues.append(
                LintIssue(
                    code="CC005",
                    severity="error",
                    message="Subject description must not end with a trailing period.",
                    line=1,
                    hint=f"Use `{stripped_subject.rstrip('.')}`.",
                )
            )

        # Rule CC006: imperative mood
        is_imp, suggestion = _check_imperative_mood(stripped_subject)
        if not is_imp:
            first_word = stripped_subject.split()[0]
            hint = (
                f"Use imperative mood, e.g. `{suggestion}` instead of `{first_word}`."
                if suggestion
                else "Use imperative mood (e.g. `add`, `fix`, `remove`)."
            )
            issues.append(
                LintIssue(
                    code="CC006",
                    severity="error",
                    message=f"Subject appears non-imperative (`{first_word}`).",
                    line=1,
                    hint=hint,
                )
            )

        # Rule CC007: lowercase description start (warning or error? Spec emphasizes Conventional Commits 1.0.0, <=72, imperative, no trailing period)
        first_token = stripped_subject.split()[0].strip("`\"'()[]:,")
        if (
            first_token
            and first_token[0].isupper()
            and first_token not in _UPPERCASE_ALLOWED_TOKENS
            and not first_token.isupper()
        ):
            issues.append(
                LintIssue(
                    code="CC007",
                    severity="warning",
                    message=f"Subject starts with an uppercase word (`{first_token}`).",
                    line=1,
                    hint=f"Consider starting with lowercase `{first_token[0].lower() + first_token[1:]}`.",
                )
            )

    # Rule CC008: blank line between header and body
    if len(lines) >= 2 and lines[1].strip() != "":
        issues.append(
            LintIssue(
                code="CC008",
                severity="error",
                message="Missing blank line between commit header and body.",
                line=2,
                hint="Insert an empty line after the first line.",
            )
        )

    # Rule CC009: BREAKING CHANGE footer format
    for idx, line in enumerate(lines[1:], start=2):
        bm = _BREAKING_LINE_RE.match(line)
        if bm:
            if not (line.startswith("BREAKING CHANGE:") or line.startswith("BREAKING-CHANGE:")):
                issues.append(
                    LintIssue(
                        code="CC009",
                        severity="error",
                        message="Breaking change footer must use exact uppercase token `BREAKING CHANGE: <description>` or `BREAKING-CHANGE: <description>`.",
                        line=idx,
                    )
                )
            elif not (bm.group(1) or "").strip():
                issues.append(
                    LintIssue(
                        code="CC009",
                        severity="error",
                        message="`BREAKING CHANGE:` footer must include a description.",
                        line=idx,
                    )
                )
            breaking = True

    has_errors = any(issue.severity == "error" for issue in issues)
    return LintResult(
        valid=not has_errors,
        header=header,
        commit_type=commit_type,
        scope=scope,
        breaking=breaking,
        subject=subject,
        issues=tuple(issues),
    )
