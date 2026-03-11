"""Register built-in agent providers."""

from runtime.node.agent.providers.base import ProviderRegistry

from runtime.node.agent.providers.openai_provider import OpenAIProvider
from runtime.node.agent.providers.bedrock_provider import BedrockProvider

ProviderRegistry.register(
    "openai",
    OpenAIProvider,
    label="OpenAI",
    summary="OpenAI models via the official OpenAI SDK (responses API)",
)

ProviderRegistry.register(
    "bedrock",
    BedrockProvider,
    label="AWS Bedrock",
    summary="AWS Bedrock models via the Converse API (boto3)",
)
