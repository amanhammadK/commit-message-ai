"""Tests for optional Ollama and OpenAI-compatible LLM refinement."""

from __future__ import annotations

import json
import urllib.error
from typing import Any
from unittest.mock import patch

import pytest

from commit_craft.generator import generate_commit_message
from commit_craft.llm import LLMConfig, LLMRefinementError, refine_proposal_with_llm

_SAMPLE_DIFF = """diff --git a/src/pkg/auth.py b/src/pkg/auth.py
--- a/src/pkg/auth.py
+++ b/src/pkg/auth.py
@@ -1,5 +1,2 @@
-def legacy_login(user: str) -> bool:
-    return True
-
 def verify_token(token: str) -> bool:
     return bool(token)
"""


class _FakeResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._data = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._data

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def test_ollama_refinement_preserves_breaking_footer() -> None:
    draft = generate_commit_message(_SAMPLE_DIFF)
    fake_resp = _FakeResponse(
        {
            "message": {
                "role": "assistant",
                "content": "```\nrefactor(auth)!: remove legacy login helper\n\n- Drop unused legacy_login entrypoint\n```",
            }
        }
    )
    with patch("urllib.request.urlopen", return_value=fake_resp):
        refined = refine_proposal_with_llm(
            draft,
            _SAMPLE_DIFF,
            LLMConfig(provider="ollama", model="llama3.2"),
        )

    assert refined.refined_by_llm is True
    assert refined.llm_provider == "ollama"
    assert refined.header == "refactor(auth)!: remove legacy login helper"
    assert "BREAKING CHANGE:" in refined.message


def test_openai_compatible_refinement_success() -> None:
    draft = generate_commit_message(_SAMPLE_DIFF)
    fake_resp = _FakeResponse(
        {
            "choices": [
                {
                    "message": {
                        "content": (
                            "refactor(auth)!: drop legacy_login function\n\n"
                            "BREAKING CHANGE: Removed public function `legacy_login`."
                        )
                    }
                }
            ]
        }
    )
    with patch("urllib.request.urlopen", return_value=fake_resp):
        refined = refine_proposal_with_llm(
            draft,
            _SAMPLE_DIFF,
            LLMConfig(provider="openai", url="http://localhost:8000/v1", api_key="test-key"),
        )

    assert refined.refined_by_llm is True
    assert refined.llm_provider == "openai"
    assert refined.header == "refactor(auth)!: drop legacy_login function"


def test_invalid_llm_output_falls_back_to_offline_heuristics() -> None:
    draft = generate_commit_message(_SAMPLE_DIFF)
    fake_resp = _FakeResponse({"message": {"content": "Removed the old login function."}})
    with patch("urllib.request.urlopen", return_value=fake_resp):
        result = refine_proposal_with_llm(draft, _SAMPLE_DIFF, LLMConfig(provider="ollama"))

    assert result.refined_by_llm is False
    assert result.message == draft.message
    assert result.llm_warning is not None
    assert "failed lint" in result.llm_warning


def test_network_error_fallback_and_strict_mode() -> None:
    draft = generate_commit_message(_SAMPLE_DIFF)
    with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("connection refused")):
        fallback = refine_proposal_with_llm(draft, _SAMPLE_DIFF, LLMConfig(provider="ollama"))
        assert fallback.refined_by_llm is False
        assert fallback.message == draft.message
        assert fallback.llm_warning is not None

        with pytest.raises(LLMRefinementError):
            refine_proposal_with_llm(draft, _SAMPLE_DIFF, LLMConfig(provider="ollama"), strict=True)
