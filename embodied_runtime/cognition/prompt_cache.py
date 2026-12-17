"""Prompt layout and Responses wire controls for text cognition."""

import os
import re

from embodied_runtime.config import ConfigurationError


def order() -> str:
    value = os.environ.get("EMBODIED_PROMPT_ORDER", "stable-first")
    if value not in {"original", "stable-first"}:
        raise ConfigurationError("EMBODIED_PROMPT_ORDER must be original or stable-first")
    return value


def mode(backend: str, model: str | None) -> str:
    order()
    supported = backend == "openai-responses" and re.fullmatch(
        r"gpt-(?:5\.[6-9]|6(?:\.\d+)?)(?:-[a-z0-9.-]+)?", model or ""
    )
    value = os.environ.get("EMBODIED_PROMPT_CACHE")
    if value is None:
        # Custom endpoints may accept the model name without supporting breakpoints.
        endpoint = (os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        return "explicit" if supported and endpoint == "https://api.openai.com/v1" else "provider-default"
    if value not in {"provider-default", "explicit", "disabled"}:
        raise ConfigurationError("EMBODIED_PROMPT_CACHE must be provider-default, explicit or disabled")
    if value != "provider-default" and not supported:
        raise ConfigurationError(
            "Explicit cache controls require direct Responses cognition with GPT-5.6+ or GPT-6")
    return value


# Only renderer-owned labels. Never search for headings in user text.
_FIXED = {"startup", "identity", "images", "policy", "capabilities", "job_policy",
          "guidance", "shared", "stage_policy"}


def arrange(text, spans):
    """Move only complete policy blocks ahead of grounding, preserving their order."""
    if order() == "stable-first":
        fixed, live = [], []
        offset = 0
        for name, size in spans:
            block = text[offset:offset + size]
            offset += size
            if name in _FIXED and name not in {"identity", "startup"} and block:
                fixed.append((name, block))
            else:
                live.append((name, block))
        if fixed and live:
            # All movable blocks own their leading blank line. Keep the runtime
            # header immediately adjacent to its power/platform/body fields.
            if live[0][0] == "startup":
                blocks = live[:1] + fixed + live[1:]
            else:
                blocks = fixed + live
                first, body = blocks[0]
                blocks[0] = (first, body.removeprefix("\n\n"))
                name, body = blocks[len(fixed)]
                blocks[len(fixed)] = (name, "\n\n" + body)
            text = "".join(body for _, body in blocks)
            spans = [(name, len(body)) for name, body in blocks]
    boundary = 0
    for name, size in spans:
        if name not in _FIXED:
            break
        boundary += size
    return text, spans, boundary


def configure_request(arguments, cache_mode, boundary, inherited_prefix=""):
    """Set explicit-only writes via SDK extra_body, never replay a rejected call."""
    if cache_mode == "provider-default":
        return
    arguments["extra_body"] = {"prompt_cache_options": {"mode": "explicit"}}
    if cache_mode != "explicit":
        return
    if "previous_response_id" in arguments:
        # Developer input persists through a tool call. Give the fresh snapshot
        # the last word and keep it out of additional cache writes.
        if not inherited_prefix:
            return
        fresh = arguments.pop("instructions")
        if boundary and fresh[:boundary] == inherited_prefix:
            fresh = fresh[boundary:]
        if not fresh:
            return
        arguments["input"].append({
            "role": "developer",
            "content": "Updated instructions for this response. The following snapshot "
                       "supersedes earlier runtime state. Only currently offered tools are available.\n\n" + fresh,
        })
        return
    if not boundary:
        return
    text = arguments.pop("instructions")
    original = arguments["input"]
    if isinstance(original, str):
        original = [{"role": "user", "content": original}]
    prefix = {"role": "developer", "content": [{
        "type": "input_text", "text": text[:boundary],
        "prompt_cache_breakpoint": {"mode": "explicit"},
    }]}
    items = [prefix]
    if text[boundary:]:
        items.append({"role": "developer", "content": text[boundary:]})
    arguments["input"] = items + original
