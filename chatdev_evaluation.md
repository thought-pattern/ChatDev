# ChatDev 2.0 Evaluation: Architecture, Token Economics, and Deployment Planning

**Date:** March 20, 2026
**Author:** Jason Robinson, Auspex Labs / Thought Pattern AI
**Repository:** [github.com/thought-pattern/ChatDev](https://github.com/thought-pattern/ChatDev)

---

## 1. Overview

ChatDev 2.0, branded "DevAll," is a fork of OpenBMB/ChatDev hosted under the `thought-pattern` GitHub organization. It represents a significant evolution from the original ChatDev — a virtual software company staffed by LLM agents (CEO, CTO, Programmer, etc.) — into a general-purpose zero-code multi-agent orchestration platform. The fork has 108 commits, is licensed under Apache 2.0, and is built on a Python 3.12+ / Vue 3 stack.

The platform allows users to define multi-agent workflows via YAML configuration with no code required. A drag-and-drop visual canvas supports designing agent interactions, and the system ships with workflow templates for data visualization, 3D generation (via Blender MCP), game development, deep research, and teaching video generation (via Manim).

### Architecture

- **Backend:** FastAPI server (`server/`), agent runtime and tool execution (`runtime/`), workflow orchestration (`workflow/`), entity configs (`entity/`)
- **Frontend:** Vue 3 + Vite web console (`frontend/`)
- **Extensibility:** Custom Python tools in `functions/`, YAML-driven workflow definitions in `yaml_instance/` and `yaml_template/`
- **MCP Support:** `mcp_example/` directory with MCP tool integration
- **Schema Validation:** `schema_registry/` for workflow validation
- **Package Management:** Uses `uv` for Python, npm for frontend
- **Deployment:** Docker Compose support included

### Research Lineage

The project is tied to several papers out of Tsinghua NLP: the original ChatDev paper (arXiv:2307.07924), Experiential Co-Learning, MacNet (DAG-based multi-agent collaboration at scale), and a "puppeteer" paradigm paper accepted at NeurIPS 2025 that uses RL-optimized central orchestration to dynamically activate and sequence agents.

---

## 2. LLM Provider Constraints

The `runtime/node/agent/providers/` layer encapsulates provider-specific APIs so each workflow node can independently swap models, base URLs, and credentials. Out of the box, two first-class provider implementations exist: **OpenAI-compatible** and **Gemini**.

### Per-Node Configuration

Each node's YAML config specifies provider, base_url, api_key, model name, and params. When a node omits a provider, the engine falls back to `globals.default_provider`. Examples from the workflow authoring docs:

- `provider: openai` with `name: gpt-4o` and configurable `temperature`
- `provider: gemini` with `name: gemini-2.0-flash-001`, multimodal params (`response_modalities`, `safety_settings`)

### Practical Implications

1. **Any OpenAI-compatible API works.** The `base_url` + `api_key` + model name configuration accepts OpenAI directly, Azure OpenAI, vLLM, Ollama, LiteLLM proxy, or AWS Bedrock's OpenAI-compatible endpoint.
2. **Gemini has a native provider** with multimodal support and function calling config.
3. **No Anthropic-native provider exists.** Claude requires an OpenAI-compatible shim (e.g., LiteLLM proxy, Bedrock OpenAI endpoint).
4. **No architectural constraints on the model itself.** No minimum context window, no required capabilities. The system passes prompts and gets completions. If a workflow uses tool calling and the model doesn't support it, it fails at runtime.
5. **Mixed models per workflow are supported.** Different nodes can use different providers and models within the same DAG.

### The Structural Safety Gap

The system is a prompt-in/completion-out orchestrator with no architectural safety mechanisms on the LLM side. Whatever the model produces, the workflow trusts and propagates downstream. The "puppeteer" RL orchestrator selects *which* agent to call next but does not validate *what* any agent produces. This is the exact pattern the Tapestry thesis identifies as structurally unsafe — no Regulator checking whether the Actor's output is epistemically justified.

---

## 3. Token Economics of Multi-Agent Systems

Understanding the magnitude of tokens required for minimally useful tasks is critical for evaluating the economic viability of multi-agent platforms like ChatDev 2.0.

### Token Consumption by Task Tier

#### Tier 1: Single-Turn Q&A — ~1K–5K tokens

A single LLM call with system prompt, user query, and response. Even a single-word user message in a chatbot with a system prompt consumes around 3,000–4,000 tokens. This is the floor.

#### Tier 2: Tool-Using Agent, Single Task — ~8K–14K tokens

On TPS-Bench (tool planning and scheduling), GPT-4o consumed about 9K tokens per query with parallel scheduling, while GLM-4.5 consumed about 14K tokens with sequential execution. Qwen3-32B averaged about 8K tokens. These are compound tasks involving multiple tool calls but still single-session, bounded problems.

#### Tier 3: Multi-Agent Software Engineering (ChatDev) — ~50K–200K+ tokens

The Tokenomics paper (Salim et al., 2026, arXiv:2601.14470) ran ChatDev on 30 software tasks with GPT-5 Reasoning and found:

- **Code Review dominated:** 59.4% of all tokens on average, with initial Coding at only 8.6% and Design at 2.4%.
- **Input tokens dominated:** 53.9% input, 24.4% output, 21.6% reasoning — empirical confirmation of the "communication tax" where agents repeatedly re-send full context.
- **Reasoning tokens ranged from 17,280 to 40,000** across 30 tasks — and that is only the reasoning component.
- In MetaGPT experiments, 72% of tokens were consumed by verification alone, with input outnumbering output at a 2:1 to 3:1 ratio.

The primary cost of agentic software engineering lies not in initial code generation but in the iterative, conversational process of refinement and verification.

#### Tier 4: Complex Agentic Coding (SWE-bench class) — 300K–1M+ tokens

Epoch AI set a limit of 300,000 tokens per sample for SWE-bench Verified evaluations, with production limits at 1 million tokens. OpenHands analysis found that some tasks consumed up to 10× more tokens than others, with input tokens dominating cost even with caching. Long-horizon tasks (e.g., Claude Sonnet 4.5 working 30+ hours on complex multi-step tasks) push consumption even higher.

#### Tier 5: Multi-Agent Framework Overhead

In comprehensive agent framework evaluations, per-run costs ranged from $0.29 (SE-Agent single iteration) to $64.05 (AgentOrchestra per iteration on program repair), with cumulative multi-iteration costs exceeding $100. At typical per-token pricing, these figures imply tens of millions of tokens for complex tasks.

### The Communication Tax

The minimum useful task through a multi-agent system like ChatDev 2.0 realistically requires **50K–200K tokens**:

1. **System prompts per agent:** Each role (CEO, CTO, Programmer, Reviewer, Tester) carries a 2K–5K token role-definition prompt, multiplied across every LLM call.
2. **Iterative context accumulation:** Each round of Code Review re-sends the entire codebase plus conversation history.
3. **The 2:1 input/output ratio:** More than half of all tokens consumed are just re-stating context the model has already seen. This is structurally inherent to the conversational multi-agent architecture.
4. **High variance:** Token usage varies up to 10× across runs for similar tasks, making cost prediction unreliable.

### Relevance to Tapestry

These numbers make the economic argument for the Tapestry architectural approach. ChatDev 2.0 and similar pipeline orchestrators burn enormous token budgets on the communication tax — agents naively re-serializing full context every round. The Regulator/Motivator/Actor framework maintains state architecturally (in Memgraph) rather than re-passing it through the LLM context window every iteration. The graph database approach enables selective injection of only the relevant subgraph into each Actor call.

The numbers also reinforce why Epistemia matters: if 60% of the token budget goes to verification/review, and that verification is itself just another LLM call with no epistemic grounding, the majority of compute is spent on a process with no structural guarantee of catching errors.

---

## 4. Deployment Planning: Model Selection

Two models are under consideration for initial experimentation with ChatDev 2.0, both available through AWS Bedrock with IAM-based authentication.

### OpenAI gpt-oss-20b

- **Architecture:** 21B total parameters, 3.6B active (MoE), MXFP4 quantized
- **Context Window:** 128K tokens
- **License:** Apache 2.0
- **Capabilities:** Configurable reasoning effort (low/medium/high), full chain-of-thought, function calling, structured outputs
- **Bedrock Model ID:** `openai.gpt-oss-20b-1:0`
- **Performance:** Matches or exceeds OpenAI o3-mini on standard evals, outperforms on competition math and health benchmarks
- **Concern:** Trained on the "harmony" response format and may not work correctly without it. ChatDev 2.0 sends standard OpenAI chat completions format — need to verify whether Bedrock's serving layer handles the harmony wrapping transparently.
- **Concern:** Bedrock's OpenAI-compatible endpoint for gpt-oss models recognizes function call intent and returns JSON but does not yet emit proper `tool_calls` blocks. Workflows relying on structured tool use may break or degrade to prompt-hacked JSON extraction.

### NVIDIA Nemotron 3 Nano 30B

- **Architecture:** 30B total parameters, 3.5B active (hybrid MoE with 23 Mamba-2/MoE layers + 6 Attention layers, 128 experts + 1 shared expert per MoE layer, 5 experts activated per token)
- **Context Window:** 256K tokens
- **License:** Open weights, open datasets, open recipes
- **Capabilities:** Native tool calling, explicit reasoning controls, multi-language support (English, German, Spanish, French, Italian, Japanese)
- **Bedrock Model ID:** `nvidia.nemotron-nano-3-30b`
- **Regions:** us-east-1, us-east-2, us-west-2, ap-northeast-1, ap-south-1, sa-east-1, eu-west-2, eu-south-1
- **Performance:** Leads on SWE-bench Verified, AIME 2025, Arena Hard v2, and IFBench among sub-30B open models

### Recommendation

**Start with Nemotron 3 Nano** for ChatDev experiments:

- Larger context window (256K vs 128K) — important given the 50K–200K token range for multi-agent tasks
- Native tool calling that actually works through Bedrock
- Broader Bedrock region footprint
- No proprietary response format dependency
- Mamba-2 hybrid architecture provides better throughput per token for iterative multi-turn agent conversations

Use gpt-oss-20b as a comparison point, but expect friction from the harmony format and tool calling gaps. For simpler workflows (data viz, basic code gen) that don't lean on tool use, gpt-oss should work fine.

### Authentication

AWS Bedrock supports creating a persistent OpenAI-compatible API key tied to an IAM user. This provides a long-lived credential with no expiry management. The ChatDev 2.0 integration is straightforward:

```yaml
# .env
BASE_URL=https://bedrock-runtime.us-east-1.amazonaws.com/openai/v1
API_KEY=<persistent-bedrock-api-key>
```

Per-node YAML config:

```yaml
config:
  provider: openai
  base_url: ${BASE_URL}
  api_key: ${API_KEY}
  name: nvidia.nemotron-nano-3-30b  # or openai.gpt-oss-20b-1:0
```

No proxy, no boto3 integration, no token refresh logic required.
