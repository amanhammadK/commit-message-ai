"""Optional local Ollama and OpenAI-compatible LLM commit message refiner."""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass

from .linter import lint_commit_message
from .models import CommitProposal

DEFAULT_OLLAMA_URL = "http://localhost:11434/api/chat"
DEFAULT_OLLAMA_MODEL = "llama3.2"
DEFAULT_OPENAI_URL = "http://localhost:11434/v1/chat/completions"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"

_CODE_FENCE_RE = re.compile(r"^```[a-zA-Z0-9_-]*\s*\n(.*?)\n```$", re.DOTALL)


class LLMRefinementError(RuntimeError):
    """Raised when optional LLM refinement fails in strict mode."""


@dataclass(frozen=True)
class LLMConfig:
    """Configuration for optional LLM commit message refinement."""

    provider: str  # ollama, openai
    url: str | None = None
    model: str | None = None
    api_key: str | None = None
    timeout: float = 20.0
    max_diff_chars: int = 6000


def _resolve_endpoint(config: LLMConfig) -> tuple[str, str, str | None]:
    provider = config.provider.lower().strip()
    if provider == "ollama":
        base = config.url or os.environ.get("OLLAMA_HOST") or DEFAULT_OLLAMA_URL
        if not base.endswith("/api/chat"):
            base = base.rstrip("/") + "/api/chat"
        model = config.model or os.environ.get("COMMIT_CRAFT_MODEL") or DEFAULT_OLLAMA_MODEL
        return base, model, None

    if provider == "openai":
        base = config.url or os.environ.get("OPENAI_BASE_URL") or DEFAULT_OPENAI_URL
        if not base.endswith("/chat/completions"):
            base = base.rstrip("/") + "/chat/completions"
        model = config.model or os.environ.get("COMMIT_CRAFT_MODEL") or DEFAULT_OPENAI_MODEL
        api_key = (
            config.api_key
            or os.environ.get("COMMIT_CRAFT_API_KEY")
            or os.environ.get("OPENAI_API_KEY")
        )
        return base, model, api_key

    raise ValueError(
        f"Unsupported LLM provider `{config.provider}`. Expected `ollama` or `openai`."
    )


def _build_prompts(
    proposal: CommitProposal, diff_text: str, max_length: int, max_diff_chars: int
) -> tuple[str, str]:
    system_prompt = (
        "You refine Conventional Commit messages from static diff/AST analysis.\n"
        "Output ONLY the final git commit message with no prose, markdown fences, or explanations.\n"
        "Rules:\n"
        f"- Header format: <type>[(<scope>)][!]: <imperative description> (<= {max_length} chars).\n"
        "- Imperative mood, lowercase start (except acronyms), no trailing period.\n"
        "- Include a concise bulleted body only when helpful, separated by one blank line.\n"
        "- Preserve `!` and `BREAKING CHANGE:` footer if breaking changes are present."
    )

    condensed_diff = diff_text[:max_diff_chars]
    if len(diff_text) > max_diff_chars:
        condensed_diff += "\n... [diff truncated]"

    breaking_summary = (
        "\n".join(f"- {b.detail}" for b in proposal.analysis.breaking_changes)
        if proposal.analysis.breaking_changes
        else "None"
    )

    user_prompt = (
        f"Heuristic draft commit message:\n{proposal.message}\n\n"
        f"Detected change type: {proposal.change_type}\n"
        f"Inferred scope: {proposal.scope or 'none'}\n"
        f"Detected breaking changes:\n{breaking_summary}\n\n"
        f"Unified diff:\n{condensed_diff}"
    )
    return system_prompt, user_prompt


def _clean_llm_output(text: str) -> str:
    stripped = text.strip()
    fence = _CODE_FENCE_RE.match(stripped)
    if fence:
        stripped = fence.group(1).strip()
    return stripped


def _post_json(
    url: str, payload: dict[str, object], headers: dict[str, str], timeout: float
) -> dict[str, object]:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise LLMRefinementError("LLM endpoint returned a non-object JSON payload.")
    return parsed


def _extract_response_text(provider: str, data: dict[str, object]) -> str:
    if provider == "ollama":
        msg = data.get("message")
        if isinstance(msg, dict) and isinstance(msg.get("content"), str):
            return msg["content"]
        if isinstance(data.get("response"), str):
            return str(data["response"])
        raise LLMRefinementError("Unexpected Ollama response structure.")

    choices = data.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0]
        if isinstance(first, dict):
            msg = first.get("message")
            if isinstance(msg, dict) and isinstance(msg.get("content"), str):
                return msg["content"]
    raise LLMRefinementError("Unexpected OpenAI-compatible response structure.")


def refine_proposal_with_llm(
    proposal: CommitProposal,
    diff_text: str,
    config: LLMConfig,
    *,
    max_length: int = 72,
    strict: bool = False,
) -> CommitProposal:
    """Refine a deterministic `CommitProposal` with an Ollama or OpenAI-compatible model."""
    provider = config.provider.lower().strip()
    url, model, api_key = _resolve_endpoint(config)
    system_prompt, user_prompt = _build_prompts(
        proposal, diff_text, max_length=max_length, max_diff_chars=config.max_diff_chars
    )

    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    if provider == "ollama":
        payload: dict[str, object] = {
            "model": model,
            "stream": False,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
    else:
        payload = {
            "model": model,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }

    try:
        data = _post_json(url, payload, headers, config.timeout)
        raw_reply = _extract_response_text(provider, data)
    except (
        urllib.error.URLError,
        TimeoutError,
        OSError,
        json.JSONDecodeError,
        LLMRefinementError,
    ) as exc:
        if strict:
            raise LLMRefinementError(f"LLM refinement via {provider} failed: {exc}") from exc
        return CommitProposal(
            change_type=proposal.change_type,
            scope=proposal.scope,
            breaking=proposal.breaking,
            subject=proposal.subject,
            body=proposal.body,
            footers=proposal.footers,
            header=proposal.header,
            message=proposal.message,
            analysis=proposal.analysis,
            refined_by_llm=False,
            llm_provider=provider,
            llm_warning=f"Fell back to offline heuristics ({provider} request failed: {exc})",
        )

    candidate = _clean_llm_output(raw_reply)
    lint_res = lint_commit_message(candidate, max_length=max_length, allow_merge=False)
    if not lint_res.valid:
        err_summary = "; ".join(f"{e.code}: {e.message}" for e in lint_res.errors)
        if strict:
            raise LLMRefinementError(
                f"LLM output failed Conventional Commits validation: {err_summary}"
            )
        return CommitProposal(
            change_type=proposal.change_type,
            scope=proposal.scope,
            breaking=proposal.breaking,
            subject=proposal.subject,
            body=proposal.body,
            footers=proposal.footers,
            header=proposal.header,
            message=proposal.message,
            analysis=proposal.analysis,
            refined_by_llm=False,
            llm_provider=provider,
            llm_warning=f"Fell back to offline heuristics (LLM output failed lint: {err_summary})",
        )

    # Preserve BREAKING CHANGE footer if AST analysis detected breaking changes and LLM dropped it
    final_message = candidate
    if (
        proposal.breaking
        and "BREAKING CHANGE:" not in final_message
        and "BREAKING-CHANGE:" not in final_message
    ):
        if proposal.footers:
            final_message = final_message.rstrip() + "\n\n" + "\n\n".join(proposal.footers)

    lines = final_message.splitlines()
    final_header = lines[0]
    rest = "\n".join(lines[2:]).strip() if len(lines) > 2 else ""

    return CommitProposal(
        change_type=lint_res.commit_type or proposal.change_type,
        scope=lint_res.scope,
        breaking=lint_res.breaking or proposal.breaking,
        subject=lint_res.subject or proposal.subject,
        body=rest,
        footers=proposal.footers if proposal.breaking else (),
        header=final_header,
        message=final_message,
        analysis=proposal.analysis,
        refined_by_llm=True,
        llm_provider=provider,
        llm_warning=None,
    )
