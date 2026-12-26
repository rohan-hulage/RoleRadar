"""LLM providers. Choose one with the ROLERADAR_LLM environment variable."""

import os

from roleradar.llm.base import LLM, FormReader, LLMError, PayFinder
from roleradar.llm.claude import ClaudeLLM
from roleradar.llm.claude_code import ClaudeCode, find_claude_code
from roleradar.llm.mock import MockLLM

__all__ = ["LLM", "ClaudeLLM", "FormReader", "LLMError", "MockLLM", "PayFinder", "make_form_reader", "make_llm", "make_pay_finder"]


def make_llm() -> LLM:
    provider = os.environ.get("ROLERADAR_LLM", "mock").strip().lower()
    if provider == "mock":
        return MockLLM()
    if provider == "anthropic":
        return ClaudeLLM(model=os.environ.get("ROLERADAR_MODEL") or "claude-opus-5-6")
    raise LLMError(f"Unknown ROLERADAR_LLM '{provider}'. Use 'mock' or 'anthropic'.")


def make_pay_finder() -> PayFinder | None:
    """What searches the web for salaries."""
    return _claude()


def make_form_reader() -> FormReader | None:
    """What answers the form questions that no rule covers."""
    return _claude()


def _claude() -> ClaudeLLM | ClaudeCode | None:
    """The Claude API if you use it, or else Claude Code if it is installed."""
    llm = make_llm()
    if isinstance(llm, ClaudeLLM):
        return llm
    program = find_claude_code()
    return ClaudeCode(program) if program else None
