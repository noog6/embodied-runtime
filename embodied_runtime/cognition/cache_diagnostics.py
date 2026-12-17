"""Opt-in measurements of application instructions, never a provider cache prediction."""

from collections import OrderedDict
from contextvars import ContextVar
from hashlib import blake2b
from itertools import zip_longest
import json
import logging
import os
from secrets import token_bytes

from embodied_runtime.pricing import BUILT_IN_PRICING
from . import prompt_cache

JOB_SAMPLE = ContextVar("cache_job_sample", default=None)

LOGGER = logging.getLogger(__name__)
BLOCK = 64
PREFIX_LIMIT = 65536


def enabled() -> bool:
    return os.environ.get("EMBODIED_CACHE_DIAGNOSTICS") == "1"


class _Instructions(str):
    """Only the renderer supplies section boundaries. Never parse user text for labels."""
    family: str
    boundary: int
    step: int = 0
    sections: tuple[tuple[str, int], ...]


def join_sections(family, parts, *, separator="\n\n") -> str:
    """Render intact sections and carry local metadata only when requested."""
    text = separator.join(value for _, value in parts)
    if (not enabled() and prompt_cache.order() == "original"
            and os.environ.get("EMBODIED_PROMPT_CACHE") in {"provider-default", "disabled"}):
        return text
    spans = []
    for index, (name, value) in enumerate(parts):
        if isinstance(value, _Instructions):
            nested = list(value.sections)
            if index:
                label, size = nested[0]
                nested[0] = (label, size + len(separator))
            spans.extend(nested)
        else:
            spans.append((name, len(value) + (len(separator) if index else 0)))
    boundary = 0
    if family not in {"context", "runtime", "compatible_final"}:
        text, spans, boundary = prompt_cache.arrange(text, spans)
    result = _Instructions(text)
    result.boundary = boundary
    result.family = family
    if family == "compatible_final" and isinstance(parts[0][1], _Instructions):
        result.family = parts[0][1].family
        result.step = parts[0][1].step
    result.sections = tuple(spans)
    return result


def join_stage(family, values, *, policy_index=None, step=0) -> str:
    result = join_sections(family, [
        ("stage_policy" if i == policy_index else f"part{i}", value)
        for i, value in enumerate(values)
    ])
    if isinstance(result, _Instructions):
        result.step = step
    return result


def boundary(text) -> int:
    return text.boundary if isinstance(text, _Instructions) else 0


def usage_fields(backend, model, counts):
    """Do not bill unknown reads/writes as zero, or infer prices for routers."""
    total, reads, writes, output = (
        counts.get(key) for key in ("input_tokens", "cached_input_tokens",
                                    "cache_write_tokens", "output_tokens"))
    valid = all(type(n) is int and n >= 0 for n in (total, reads, writes))
    ordinary = total - reads - writes if valid and total >= reads + writes else None
    result = dict(input_tokens=total, read_tokens=reads, write_tokens=writes,
                  ordinary_tokens=ordinary, output_tokens=output)
    price = BUILT_IN_PRICING.rates.get((backend, model))
    result["estimated_usd"] = None
    if (ordinary is not None and type(output) is int and output >= 0 and price
            and (price.max_input_tokens is None or total <= price.max_input_tokens)
            and (not writes or price.cache_write_per_million is not None)
            and counts.get("total_tokens") == total + output):
        costs = dict(read=reads * price.cached_input_per_million,
                     write=writes * (price.cache_write_per_million or 0),
                     ordinary=ordinary * price.input_per_million,
                     output=output * price.output_per_million)
        result["estimated_usd"] = {k: format(v / 1_000_000, 'f') for k, v in costs.items()}
    return result


class CacheDiagnostics:
    """Per-adapter, bounded, submission-ordered comparisons without retaining text."""

    def __init__(self):
        self.key = token_bytes(32)
        self.previous = OrderedDict()
        self.jobs = OrderedDict()
        self.ordinal = 0

    def _digest(self, text):
        return blake2b(text.encode(), key=self.key, digest_size=12).digest()

    def begin(self, stage, instructions, tools):
        if stage == "prewarm":
            return None
        try:
            self.ordinal += 1
            text = instructions or ""
            family = text.family if isinstance(text, _Instructions) else "other"
            sections = text.sections if isinstance(text, _Instructions) else (("instructions", len(text)),)
            schema = self._digest(json.dumps(tools or [], separators=(",", ":")))
            blocks = b"".join(self._digest(text[i:i+BLOCK])
                              for i in range(0, min(len(text), PREFIX_LIMIT), BLOCK))
            current = {}
            sizes = {}
            offset = 0
            for name, size in sections:
                sizes[name] = size
                current[name] = self._digest(text[offset:offset+size])
                offset += size
            key = (family, stage)
            prior = self.previous.pop(key, None)
            self.previous[key] = (self.ordinal, schema, blocks, current)
            if len(self.previous) > 12:
                self.previous.popitem(last=False)
            info = dict(sample=self.ordinal, family=family, stage=stage,
                        instruction_chars=len(text), sections=sizes, tool_fingerprint=schema.hex(),
                        tool_count=len(tools or []))
            info.update(prompt_order=prompt_cache.order(), stable_prefix_chars=boundary(text))
            if prior:
                info.update(self._compare(self.previous[key], prior, sizes))
            job = JOB_SAMPLE.get()
            if job is not None and family in {"initiative", "acquisition", "continuation", "job_outcome"}:
                job_id, run_id = job
                job_key = (job_id, family, stage, text.step)
                previous = self.jobs.pop(job_key, None)
                info.update(job_id=job_id, run_id=run_id, step=text.step)
                # Repeated work within one run must never count as a prior run.
                if previous and previous[0] != run_id:
                    info["same_job"] = dict(run_id=previous[0],
                        **self._compare(self.previous[key], previous[1], sizes))
                self.jobs[job_key] = (run_id, self.previous[key])
                if len(self.jobs) > 48:
                    self.jobs.popitem(last=False)
            return info
        except Exception:
            LOGGER.warning("[CACHE] measurement unavailable")
            return None

    @staticmethod
    def _compare(snapshot, prior, sizes):
        _, schema, blocks, current = snapshot
        sample, previous_schema, previous_blocks, previous_sections = prior
        prefix = 0
        for i in range(0, min(len(blocks), len(previous_blocks)), 12):
            if blocks[i:i+12] != previous_blocks[i:i+12]:
                break
            prefix += BLOCK
        same = [name for name in current if current[name] == previous_sections.get(name)]
        changed = [name for name in dict.fromkeys((*current, *previous_sections))
                   if name not in same]
        unchanged = sum(sizes[name] for name in same)
        first = next((new if new in changed else old
                      for new, old in zip_longest(current, previous_sections)
                      if new != old or new in changed), None)
        return dict(compared_to=sample, tools_changed=schema != previous_schema,
                    prefix_chars_min=min(prefix, sum(sizes.values())),
                    first_difference=first,
                    changed_sections=changed, unchanged_chars=unchanged,
                    changed_chars=sum(sizes.values())-unchanged)


def emit(info, backend, model, counts, *, ordinal=None):
    if info is None:
        return
    try:
        fields = dict(info, backend=backend, ordinal=ordinal, **usage_fields(backend, model, counts))
        LOGGER.info("[CACHE] %s", json.dumps(fields, separators=(",", ":")))
    except Exception:
        LOGGER.warning("[CACHE] usage measurement unavailable")
