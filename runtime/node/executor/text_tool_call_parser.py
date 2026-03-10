"""Parse tool calls from plain text when the model lacks native tool-calling support.

Some models (e.g. NVIDIA Nemotron on Bedrock) emit tool-call intentions as JSON
text instead of structured ``tool_calls`` in the API response.  This module
extracts those JSON blocks and converts them to ``ToolCallPayload`` objects so
the standard agentic loop can execute them.

Supported JSON formats (inside markdown code fences or raw)::

    {"action": "<tool_name>", "parameters": {...}}
    {"name": "<tool_name>", "arguments": {...}}
    {"function": "<tool_name>", "parameters": {...}}
"""

import json
import re
import uuid
from typing import Dict, List, Optional, Set, Tuple

from entity.messages import Message, MessageRole, ToolCallPayload
from entity.tool_spec import ToolSpec
from runtime.node.agent import ModelResponse

# Regex: fenced JSON code block  (```json ... ``` or ``` ... ```)
_CODE_FENCE_RE = re.compile(
    r"```(?:json)?\s*\n(.*?)```",
    re.DOTALL,
)

# Regex: bare top-level JSON object not inside a fence
_BARE_JSON_RE = re.compile(
    r"(?:^|\n)\s*(\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\})",
    re.DOTALL,
)

# Recognised key combos that signal a tool-call intent
_TOOL_CALL_SCHEMAS: List[Tuple[str, str]] = [
    ("action", "parameters"),
    ("name", "arguments"),
    ("function", "parameters"),
]


def _extract_json_candidates(text: str) -> List[Tuple[str, str]]:
    """Return (json_string, original_span) pairs found in *text*.

    Fenced code blocks are preferred over bare JSON objects.
    """
    candidates: List[Tuple[str, str]] = []
    seen_ranges: Set[Tuple[int, int]] = set()

    for m in _CODE_FENCE_RE.finditer(text):
        candidates.append((m.group(1).strip(), m.group(0)))
        seen_ranges.add((m.start(), m.end()))

    for m in _BARE_JSON_RE.finditer(text):
        overlap = any(m.start(1) >= s and m.end(1) <= e for s, e in seen_ranges)
        if not overlap:
            candidates.append((m.group(1).strip(), m.group(1)))

    return candidates


def _try_parse_tool_call(
    json_str: str,
    known_tools: Set[str],
) -> Optional[ToolCallPayload]:
    """Try to interpret *json_str* as a tool-call dict.

    Returns a ``ToolCallPayload`` if the JSON matches a recognised schema and
    the tool name is in *known_tools*; otherwise ``None``.
    """
    try:
        obj = json.loads(json_str)
    except (json.JSONDecodeError, ValueError):
        return None

    if not isinstance(obj, dict):
        return None

    for name_key, args_key in _TOOL_CALL_SCHEMAS:
        tool_name = obj.get(name_key)
        if not isinstance(tool_name, str):
            continue
        if known_tools and tool_name not in known_tools:
            continue
        arguments = obj.get(args_key, {})
        if not isinstance(arguments, dict):
            arguments = {}
        call_id = f"text_tc_{uuid.uuid4().hex[:12]}"
        return ToolCallPayload(
            id=call_id,
            function_name=tool_name,
            arguments=json.dumps(arguments),
            type="function",
        )
    return None


def parse_text_tool_calls(
    response: ModelResponse,
    tool_specs: List[ToolSpec],
) -> ModelResponse:
    """If *response* has no native tool calls, try to parse them from text.

    Returns the original *response* unchanged if no text tool calls are found
    or if the response already contains native tool calls.
    """
    if response.has_tool_calls():
        return response

    text = response.message.text_content()
    if not text or not text.strip():
        return response

    known_tools: Set[str] = {spec.name for spec in tool_specs} if tool_specs else set()
    candidates = _extract_json_candidates(text)

    parsed_calls: List[ToolCallPayload] = []
    spans_to_remove: List[str] = []

    for json_str, original_span in candidates:
        tc = _try_parse_tool_call(json_str, known_tools)
        if tc is not None:
            parsed_calls.append(tc)
            spans_to_remove.append(original_span)

    if not parsed_calls:
        return response

    # Strip the parsed JSON blocks from the text content, keeping preamble
    cleaned_text = text
    for span in spans_to_remove:
        cleaned_text = cleaned_text.replace(span, "")
    cleaned_text = cleaned_text.strip()

    new_message = Message(
        role=MessageRole.ASSISTANT,
        content=cleaned_text,
        tool_calls=parsed_calls,
        metadata=dict(response.message.metadata) if response.message.metadata else {},
    )

    return ModelResponse(
        message=new_message,
        raw_response=response.raw_response,
    )
