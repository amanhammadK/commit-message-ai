"""Python AST diffing and breaking-change detection."""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass

from .models import BreakingChange, DiffFile, SymbolChanges

_TOP_DEF_RE = re.compile(r"^(?:async\s+)?def\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(([^)]*)\)?")
_TOP_CLASS_RE = re.compile(r"^class\s+([A-Za-z_][A-Za-z0-9_]*)\b")
_HUNK_DEF_RE = re.compile(r"(?:async\s+)?def\s+([A-Za-z_][A-Za-z0-9_]*)")
_HUNK_CLASS_RE = re.compile(r"class\s+([A-Za-z_][A-Za-z0-9_]*)")
_CLI_FLAG_CALL_RE = re.compile(r"\.add_argument\s*\(([^)]*)\)")
_CLI_FLAG_STR_RE = re.compile(r"""['"](-[A-Za-z0-9]|--[A-Za-z0-9][A-Za-z0-9_-]*)['"]""")


@dataclass(frozen=True)
class _FunctionSig:
    name: str
    pos_args: tuple[str, ...]
    required_pos_count: int
    kwonly_args: tuple[str, ...]
    required_kwonly: frozenset[str]
    has_vararg: bool
    has_kwarg: bool
    body_dump: str


@dataclass(frozen=True)
class _ClassInfo:
    name: str
    methods: dict[str, _FunctionSig]
    body_dump: str


@dataclass(frozen=True)
class _ModuleAPI:
    functions: dict[str, _FunctionSig]
    classes: dict[str, _ClassInfo]
    cli_flags: frozenset[str]
    exports: frozenset[str] | None


def _is_public(name: str) -> bool:
    return not name.startswith("_")


def _extract_func_sig(
    node: ast.FunctionDef | ast.AsyncFunctionDef, *, is_method: bool
) -> _FunctionSig:
    args = node.args
    pos_nodes = list(args.posonlyargs) + list(args.args)
    pos_names = [a.arg for a in pos_nodes]
    if is_method and pos_names and pos_names[0] in ("self", "cls"):
        pos_names = pos_names[1:]
        pos_count = len(pos_names)
    else:
        pos_count = len(pos_names)

    defaults_count = len(args.defaults)
    required_pos = max(0, pos_count - defaults_count)

    kwonly_names = tuple(a.arg for a in args.kwonlyargs)
    required_kwonly = frozenset(
        arg.arg for arg, default in zip(args.kwonlyargs, args.kw_defaults) if default is None
    )

    body_dump = ast.dump(node, include_attributes=False)
    return _FunctionSig(
        name=node.name,
        pos_args=tuple(pos_names),
        required_pos_count=required_pos,
        kwonly_args=kwonly_names,
        required_kwonly=required_kwonly,
        has_vararg=args.vararg is not None,
        has_kwarg=args.kwarg is not None,
        body_dump=body_dump,
    )


def _extract_cli_flags(tree: ast.AST) -> frozenset[str]:
    flags: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            func_name = ""
            if isinstance(func, ast.Attribute):
                func_name = func.attr
            elif isinstance(func, ast.Name):
                func_name = func.id

            if func_name in ("add_argument", "add_option", "option"):
                for arg in node.args:
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        val = arg.value.strip()
                        if val.startswith("-") and len(val) >= 2:
                            flags.add(val)
    return frozenset(flags)


def _extract_all_exports(tree: ast.Module) -> frozenset[str] | None:
    for node in tree.body:
        value: ast.expr | None = None
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "__all__":
                    value = node.value
                    break
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "__all__"
        ):
            value = node.value

        if isinstance(value, (ast.List, ast.Tuple, ast.Set)):
            items = {
                elt.value
                for elt in value.elts
                if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
            }
            return frozenset(items)
    return None


def _parse_module_api(source: str) -> _ModuleAPI | None:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None

    functions: dict[str, _FunctionSig] = {}
    classes: dict[str, _ClassInfo] = {}

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if _is_public(node.name):
                functions[node.name] = _extract_func_sig(node, is_method=False)
        elif isinstance(node, ast.ClassDef):
            if _is_public(node.name):
                methods: dict[str, _FunctionSig] = {}
                for child in node.body:
                    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        if _is_public(child.name) or child.name == "__init__":
                            methods[child.name] = _extract_func_sig(child, is_method=True)
                classes[node.name] = _ClassInfo(
                    name=node.name,
                    methods=methods,
                    body_dump=ast.dump(node, include_attributes=False),
                )

    return _ModuleAPI(
        functions=functions,
        classes=classes,
        cli_flags=_extract_cli_flags(tree),
        exports=_extract_all_exports(tree),
    )


def _check_signature_breaking(
    before: _FunctionSig,
    after: _FunctionSig,
    qualified_name: str,
    file_path: str,
) -> list[BreakingChange]:
    issues: list[BreakingChange] = []

    # 1. Removed positional/keyword parameter
    before_all = set(before.pos_args) | set(before.kwonly_args)
    after_all = set(after.pos_args) | set(after.kwonly_args)
    removed_params = sorted(before_all - after_all)
    if removed_params and not after.has_kwarg:
        issues.append(
            BreakingChange(
                kind="signature_changed",
                symbol=qualified_name,
                file_path=file_path,
                detail=f"Removed parameter(s) {', '.join(removed_params)} from `{qualified_name}`",
            )
        )

    # 2. Increased required positional parameters
    if after.required_pos_count > before.required_pos_count:
        new_required = list(after.pos_args[before.required_pos_count : after.required_pos_count])
        detail_params = ", ".join(new_required) if new_required else "new positional parameter"
        issues.append(
            BreakingChange(
                kind="signature_changed",
                symbol=qualified_name,
                file_path=file_path,
                detail=f"Added required parameter(s) {detail_params} to `{qualified_name}`",
            )
        )

    # 3. Added required keyword-only parameters
    new_req_kw = sorted(after.required_kwonly - before.required_kwonly - set(before.pos_args))
    if new_req_kw:
        issues.append(
            BreakingChange(
                kind="signature_changed",
                symbol=qualified_name,
                file_path=file_path,
                detail=f"Added required keyword-only parameter(s) {', '.join(new_req_kw)} to `{qualified_name}`",
            )
        )

    return issues


def analyze_python_ast_pair(
    file_path: str,
    before_source: str | None,
    after_source: str | None,
) -> SymbolChanges | None:
    """Compare before/after Python source trees via AST to extract symbol and breaking changes."""
    before_api = _parse_module_api(before_source) if before_source is not None else None
    after_api = _parse_module_api(after_source) if after_source is not None else None

    if before_source is not None and before_api is None:
        return None
    if after_source is not None and after_api is None:
        return None

    empty = _ModuleAPI(functions={}, classes={}, cli_flags=frozenset(), exports=None)
    b = before_api or empty
    a = after_api or empty

    added_funcs = sorted(set(a.functions) - set(b.functions))
    removed_funcs = sorted(set(b.functions) - set(a.functions))
    modified_funcs = sorted(
        name
        for name in (set(a.functions) & set(b.functions))
        if a.functions[name].body_dump != b.functions[name].body_dump
    )

    added_classes = sorted(set(a.classes) - set(b.classes))
    removed_classes = sorted(set(b.classes) - set(a.classes))
    modified_classes = sorted(
        name
        for name in (set(a.classes) & set(b.classes))
        if a.classes[name].body_dump != b.classes[name].body_dump
    )

    added_flags = sorted(a.cli_flags - b.cli_flags)
    removed_flags = sorted(b.cli_flags - a.cli_flags)

    breaking: list[BreakingChange] = []

    for name in removed_funcs:
        breaking.append(
            BreakingChange(
                kind="removed_function",
                symbol=name,
                file_path=file_path,
                detail=f"Removed public function `{name}` from `{file_path}`",
            )
        )

    for name in removed_classes:
        breaking.append(
            BreakingChange(
                kind="removed_class",
                symbol=name,
                file_path=file_path,
                detail=f"Removed public class `{name}` from `{file_path}`",
            )
        )

    for name in sorted(set(a.functions) & set(b.functions)):
        breaking.extend(
            _check_signature_breaking(b.functions[name], a.functions[name], name, file_path)
        )

    for cls_name in sorted(set(a.classes) & set(b.classes)):
        b_cls = b.classes[cls_name]
        a_cls = a.classes[cls_name]
        for method_name in sorted(set(b_cls.methods) - set(a_cls.methods)):
            if _is_public(method_name):
                breaking.append(
                    BreakingChange(
                        kind="removed_method",
                        symbol=f"{cls_name}.{method_name}",
                        file_path=file_path,
                        detail=f"Removed public method `{cls_name}.{method_name}` from `{file_path}`",
                    )
                )
        for method_name in sorted(set(b_cls.methods) & set(a_cls.methods)):
            breaking.extend(
                _check_signature_breaking(
                    b_cls.methods[method_name],
                    a_cls.methods[method_name],
                    f"{cls_name}.{method_name}",
                    file_path,
                )
            )

    for flag in removed_flags:
        breaking.append(
            BreakingChange(
                kind="removed_cli_flag",
                symbol=flag,
                file_path=file_path,
                detail=f"Removed CLI flag `{flag}` in `{file_path}`",
            )
        )

    if b.exports is not None and a.exports is not None:
        already_reported = {bc.symbol for bc in breaking}
        for sym in sorted(b.exports - a.exports):
            if sym not in already_reported:
                breaking.append(
                    BreakingChange(
                        kind="removed_export",
                        symbol=sym,
                        file_path=file_path,
                        detail=f"Removed `{sym}` from `__all__` in `{file_path}`",
                    )
                )

    return SymbolChanges(
        added_functions=tuple(added_funcs),
        removed_functions=tuple(removed_funcs),
        modified_functions=tuple(modified_funcs),
        added_classes=tuple(added_classes),
        removed_classes=tuple(removed_classes),
        modified_classes=tuple(modified_classes),
        added_cli_flags=tuple(added_flags),
        removed_cli_flags=tuple(removed_flags),
        breaking_changes=tuple(breaking),
    )


def _extract_flags_from_lines(lines: list[str]) -> set[str]:
    flags: set[str] = set()
    for line in lines:
        for match in _CLI_FLAG_CALL_RE.finditer(line):
            flags.update(_CLI_FLAG_STR_RE.findall(match.group(1)))
        if "add_argument" in line and not _CLI_FLAG_CALL_RE.search(line):
            flags.update(_CLI_FLAG_STR_RE.findall(line))
    return flags


def _parse_params_simple(raw_params: str) -> list[tuple[str, bool]]:
    """Parse simple single-line function parameter list into (name, has_default)."""
    result: list[tuple[str, bool]] = []
    if not raw_params.strip():
        return result
    # Strip annotations crudely only if balanced; skip complex multiline signatures
    depth = 0
    buf: list[str] = []
    parts: list[str] = []
    for ch in raw_params:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            parts.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)

    for part in parts:
        if not part or part in ("*", "/"):
            continue
        has_default = "=" in part
        left = part.split("=", 1)[0].strip()
        name = left.split(":", 1)[0].strip()
        if name in ("self", "cls"):
            continue
        if name:
            result.append((name, has_default))
    return result


def analyze_python_diff_file(diff_file: DiffFile) -> SymbolChanges:
    """Fallback diff-based Python symbol and breaking-change analyzer when full blobs are absent."""
    added_defs: dict[str, str] = {}
    removed_defs: dict[str, str] = {}
    added_classes: set[str] = set()
    removed_classes: set[str] = set()
    modified_funcs: set[str] = set()
    modified_classes: set[str] = set()

    for line in diff_file.added_lines:
        m_def = _TOP_DEF_RE.match(line)
        if m_def and _is_public(m_def.group(1)):
            added_defs[m_def.group(1)] = m_def.group(2) or ""
        m_cls = _TOP_CLASS_RE.match(line)
        if m_cls and _is_public(m_cls.group(1)):
            added_classes.add(m_cls.group(1))

    for line in diff_file.removed_lines:
        m_def = _TOP_DEF_RE.match(line)
        if m_def and _is_public(m_def.group(1)):
            removed_defs[m_def.group(1)] = m_def.group(2) or ""
        m_cls = _TOP_CLASS_RE.match(line)
        if m_cls and _is_public(m_cls.group(1)):
            removed_classes.add(m_cls.group(1))

    # Hunk headers identify modified enclosing functions/classes
    for hunk in diff_file.hunks:
        ctx = hunk.header_context
        m_def = _HUNK_DEF_RE.search(ctx)
        if m_def and _is_public(m_def.group(1)):
            modified_funcs.add(m_def.group(1))
        m_cls = _HUNK_CLASS_RE.search(ctx)
        if m_cls and _is_public(m_cls.group(1)):
            modified_classes.add(m_cls.group(1))

    added_func_names = sorted(set(added_defs) - set(removed_defs))
    removed_func_names = sorted(set(removed_defs) - set(added_defs))
    changed_sig_funcs = sorted(set(added_defs) & set(removed_defs))
    modified_funcs.update(changed_sig_funcs)
    modified_funcs.difference_update(added_func_names)
    modified_funcs.difference_update(removed_func_names)

    added_cls_names = sorted(added_classes - removed_classes)
    removed_cls_names = sorted(removed_classes - added_classes)
    modified_classes.update(added_classes & removed_classes)
    modified_classes.difference_update(added_cls_names)
    modified_classes.difference_update(removed_cls_names)

    added_flags_set = _extract_flags_from_lines(diff_file.added_lines)
    removed_flags_set = _extract_flags_from_lines(diff_file.removed_lines)
    added_flags = sorted(added_flags_set - removed_flags_set)
    removed_flags = sorted(removed_flags_set - added_flags_set)

    breaking: list[BreakingChange] = []
    file_path = diff_file.path

    for name in removed_func_names:
        breaking.append(
            BreakingChange(
                kind="removed_function",
                symbol=name,
                file_path=file_path,
                detail=f"Removed public function `{name}` from `{file_path}`",
            )
        )

    for name in removed_cls_names:
        breaking.append(
            BreakingChange(
                kind="removed_class",
                symbol=name,
                file_path=file_path,
                detail=f"Removed public class `{name}` from `{file_path}`",
            )
        )

    for name in changed_sig_funcs:
        old_params = _parse_params_simple(removed_defs[name])
        new_params = _parse_params_simple(added_defs[name])
        old_names = {p for p, _ in old_params if not p.startswith("*")}
        new_names = {p for p, _ in new_params if not p.startswith("*")}
        has_kwargs = any(p.startswith("**") for p, _ in new_params)
        dropped = sorted(old_names - new_names)
        if dropped and not has_kwargs:
            breaking.append(
                BreakingChange(
                    kind="signature_changed",
                    symbol=name,
                    file_path=file_path,
                    detail=f"Removed parameter(s) {', '.join(dropped)} from `{name}`",
                )
            )
        new_required = sorted(
            p
            for p, has_def in new_params
            if not has_def and not p.startswith("*") and p not in old_names
        )
        if new_required:
            breaking.append(
                BreakingChange(
                    kind="signature_changed",
                    symbol=name,
                    file_path=file_path,
                    detail=f"Added required parameter(s) {', '.join(new_required)} to `{name}`",
                )
            )

    for flag in removed_flags:
        breaking.append(
            BreakingChange(
                kind="removed_cli_flag",
                symbol=flag,
                file_path=file_path,
                detail=f"Removed CLI flag `{flag}` in `{file_path}`",
            )
        )

    return SymbolChanges(
        added_functions=tuple(added_func_names),
        removed_functions=tuple(removed_func_names),
        modified_functions=tuple(sorted(modified_funcs)),
        added_classes=tuple(added_cls_names),
        removed_classes=tuple(removed_cls_names),
        modified_classes=tuple(sorted(modified_classes)),
        added_cli_flags=tuple(added_flags),
        removed_cli_flags=tuple(removed_flags),
        breaking_changes=tuple(breaking),
    )


def merge_symbol_changes(items: list[SymbolChanges]) -> SymbolChanges:
    """Aggregate per-file `SymbolChanges` across an entire diff."""
    added_funcs: list[str] = []
    removed_funcs: list[str] = []
    modified_funcs: list[str] = []
    added_classes: list[str] = []
    removed_classes: list[str] = []
    modified_classes: list[str] = []
    added_flags: list[str] = []
    removed_flags: list[str] = []
    breaking: list[BreakingChange] = []

    for item in items:
        added_funcs.extend(item.added_functions)
        removed_funcs.extend(item.removed_functions)
        modified_funcs.extend(item.modified_functions)
        added_classes.extend(item.added_classes)
        removed_classes.extend(item.removed_classes)
        modified_classes.extend(item.modified_classes)
        added_flags.extend(item.added_cli_flags)
        removed_flags.extend(item.removed_cli_flags)
        breaking.extend(item.breaking_changes)

    def _dedup(values: list[str]) -> tuple[str, ...]:
        seen: set[str] = set()
        out: list[str] = []
        for v in values:
            if v not in seen:
                seen.add(v)
                out.append(v)
        return tuple(out)

    return SymbolChanges(
        added_functions=_dedup(added_funcs),
        removed_functions=_dedup(removed_funcs),
        modified_functions=_dedup(modified_funcs),
        added_classes=_dedup(added_classes),
        removed_classes=_dedup(removed_classes),
        modified_classes=_dedup(modified_classes),
        added_cli_flags=_dedup(added_flags),
        removed_cli_flags=_dedup(removed_flags),
        breaking_changes=tuple(breaking),
    )
