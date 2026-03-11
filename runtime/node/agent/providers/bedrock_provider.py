"""AWS Bedrock provider implementation using the Converse API."""

import hashlib
import json
import logging
import os
from typing import Any, Dict, List, Optional

from entity.messages import (
    FunctionCallOutputEvent,
    Message,
    MessageBlock,
    MessageBlockType,
    MessageRole,
    ToolCallPayload,
)
from entity.tool_spec import ToolSpec
from runtime.node.agent import ModelProvider
from runtime.node.agent import ModelResponse
from utils.token_tracker import TokenUsage

logger = logging.getLogger(__name__)


class BedrockProvider(ModelProvider):
    """AWS Bedrock provider using the Converse API (boto3)."""

    def create_client(self):
        import boto3

        region = (
            self.params.get("region")
            or os.environ.get("AWS_REGION")
            or os.environ.get("AWS_DEFAULT_REGION")
            or "us-east-1"
        )
        kwargs: Dict[str, Any] = {"region_name": region}
        if self.base_url:
            kwargs["endpoint_url"] = self.base_url
        return boto3.client("bedrock-runtime", **kwargs)

    def call_model(
        self,
        client,
        conversation: List[Message],
        timeline: List[Any],
        tool_specs: Optional[List[ToolSpec]] = None,
        **kwargs,
    ) -> ModelResponse:
        params = dict(kwargs)
        params.pop("protocol", None)
        params.pop("parse_text_tool_calls", None)

        # --- Build system prompt ---
        system_blocks: List[Dict[str, Any]] = []
        non_system: List[Message] = []
        for msg in conversation:
            if msg.role is MessageRole.SYSTEM:
                text = msg.text_content()
                if text:
                    system_blocks.append({"text": text})
            else:
                non_system.append(msg)

        # --- Serialize messages with strict role alternation ---
        messages = self.serialize_messages(non_system)
        if not messages:
            messages = [{"role": "user", "content": [{"text": ""}]}]

        # --- Inference config ---
        inference_config: Dict[str, Any] = {}
        temperature = params.pop("temperature", None)
        if temperature is not None:
            inference_config["temperature"] = temperature
        max_tokens = params.pop("max_tokens", None) or params.pop("max_output_tokens", None)
        if max_tokens is not None:
            inference_config["maxTokens"] = int(max_tokens)
        top_p = params.pop("top_p", None)
        if top_p is not None:
            inference_config["topP"] = top_p
        stop_sequences = params.pop("stop_sequences", None)
        if stop_sequences:
            inference_config["stopSequences"] = stop_sequences

        # --- Tool config ---
        tool_config: Optional[Dict[str, Any]] = None
        if tool_specs:
            tools = []
            for spec in tool_specs:
                tools.append({
                    "toolSpec": {
                        "name": spec.name,
                        "description": spec.description or spec.name,
                        "inputSchema": {
                            "json": spec.parameters or {"type": "object", "properties": {}}
                        },
                    }
                })
            tool_config = {"tools": tools}

        # --- Build payload ---
        payload: Dict[str, Any] = {
            "modelId": self.model_name,
            "messages": messages,
        }
        if system_blocks:
            payload["system"] = system_blocks
        if inference_config:
            payload["inferenceConfig"] = inference_config
        if tool_config:
            payload["toolConfig"] = tool_config

        # --- Extended thinking (e.g. Amazon Nova 2 Lite) ---
        thinking = params.pop("thinking", None)
        if thinking:
            additional = payload.get("additionalModelRequestFields", {})
            if isinstance(thinking, dict):
                additional["thinking"] = thinking
            else:
                additional["thinking"] = {
                    "type": "enabled",
                    "budgetTokens": int(thinking) if isinstance(thinking, (int, float)) else 1024,
                }
            payload["additionalModelRequestFields"] = additional
        params.pop("region", None)
        params.pop("tools", None)
        params.pop("tool_choice", None)

        # --- Call Bedrock ---
        response = client.converse(**payload)

        # --- Track tokens ---
        token_tracker = getattr(self.config, "token_tracker", None)
        if token_tracker:
            usage = self.extract_token_usage(response)
            if usage.input_tokens or usage.output_tokens:
                node_id = getattr(self.config, "node_id", "ALL")
                usage.node_id = node_id
                usage.model_name = self.model_name
                usage.workflow_id = token_tracker.workflow_id
                usage.provider = "bedrock"
                token_tracker.record_usage(node_id, self.model_name, usage, provider="bedrock")

        # --- Append to timeline ---
        output_msg = response.get("output", {}).get("message", {})
        timeline.append({
            "role": "assistant",
            "content": output_msg.get("content", []),
        })

        # --- Deserialize response ---
        message = self.deserialize_response(response)
        return ModelResponse(message=message, raw_response=response)

    def extract_token_usage(self, response: Any) -> TokenUsage:
        usage = response.get("usage", {}) if isinstance(response, dict) else {}
        input_tokens = usage.get("inputTokens", 0)
        output_tokens = usage.get("outputTokens", 0)
        total_tokens = usage.get("totalTokens", input_tokens + output_tokens)
        return TokenUsage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            metadata={
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "total_tokens": total_tokens,
                "stop_reason": response.get("stopReason", "") if isinstance(response, dict) else "",
            },
        )

    def serialize_messages(self, messages: List[Message]) -> List[Dict[str, Any]]:
        """Convert internal Messages to Bedrock Converse format with role alternation."""
        result: List[Dict[str, Any]] = []

        for msg in messages:
            if msg.role is MessageRole.SYSTEM:
                continue

            if msg.role is MessageRole.TOOL:
                role = "user"
                content = self.serialize_tool_result(msg)
            elif msg.role is MessageRole.ASSISTANT:
                role = "assistant"
                content = self.serialize_assistant(msg)
            else:
                role = "user"
                content = self.serialize_user(msg)

            if not content:
                content = [{"text": ""}]

            # Enforce strict role alternation by merging consecutive same-role messages.
            if result and result[-1]["role"] == role:
                result[-1]["content"].extend(content)
            else:
                result.append({"role": role, "content": content})

        # Bedrock requires the first message to be user role.
        if result and result[0]["role"] != "user":
            result.insert(0, {"role": "user", "content": [{"text": ""}]})

        return result

    def serialize_user(self, msg: Message) -> List[Dict[str, Any]]:
        """Serialize a user message to Bedrock content blocks."""
        text = msg.text_content()
        if text:
            return [{"text": text}]
        return [{"text": ""}]

    def serialize_assistant(self, msg: Message) -> List[Dict[str, Any]]:
        """Serialize an assistant message, including any tool use blocks."""
        content: List[Dict[str, Any]] = []
        text = msg.text_content()
        if text:
            content.append({"text": text})
        for tc in msg.tool_calls:
            try:
                tool_input = json.loads(tc.arguments) if tc.arguments else {}
            except (json.JSONDecodeError, TypeError):
                tool_input = {"raw": tc.arguments}
            content.append({
                "toolUse": {
                    "toolUseId": tc.id,
                    "name": tc.function_name,
                    "input": tool_input,
                }
            })
        return content or [{"text": ""}]

    def serialize_tool_result(self, msg: Message) -> List[Dict[str, Any]]:
        """Serialize a tool result message to a Bedrock toolResult content block."""
        text = msg.text_content() or ""
        is_error = text.lower().startswith("error") or text.lower().startswith("tool ") and "error" in text.lower()
        return [{
            "toolResult": {
                "toolUseId": msg.tool_call_id or "tool_call",
                "content": [{"text": text}],
                "status": "error" if is_error else "success",
            }
        }]

    def deserialize_response(self, response: Dict[str, Any]) -> Message:
        """Convert a Bedrock Converse response to an internal Message."""
        output_msg = response.get("output", {}).get("message", {})
        content_blocks = output_msg.get("content", [])

        text_parts: List[str] = []
        tool_calls: List[ToolCallPayload] = []

        for block in content_blocks:
            if "text" in block:
                text_parts.append(block["text"])
            elif "toolUse" in block:
                tu = block["toolUse"]
                tool_input = tu.get("input", {})
                if isinstance(tool_input, dict):
                    arguments = json.dumps(tool_input, ensure_ascii=False)
                else:
                    arguments = str(tool_input)
                call_id = tu.get("toolUseId", "")
                if not call_id:
                    payload_str = f"{tu.get('name', '')}:{arguments}"
                    call_id = f"tc_{hashlib.md5(payload_str.encode()).hexdigest()[:8]}"
                tool_calls.append(ToolCallPayload(
                    id=call_id,
                    function_name=tu.get("name", ""),
                    arguments=arguments,
                    type="function",
                ))

        combined_text = "\n".join(text_parts) if text_parts else ""

        return Message(
            role=MessageRole.ASSISTANT,
            content=combined_text,
            tool_calls=tool_calls,
        )
