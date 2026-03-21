"""Executor for orchestrator nodes.

Generates a YAML workflow from a task description and agent catalog,
validates it, hydrates agent nodes from catalog entries, and executes
the generated graph.
"""

import copy
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, List

import yaml

from entity.configs import Node
from entity.configs.node.agent import AgentConfig
from entity.configs.node.orchestrator import OrchestratorConfig
from entity.graph_config import GraphConfig
from entity.messages import Message, MessageRole
from runtime.node.agent import ProviderRegistry
from runtime.node.executor.base import NodeExecutor
from workflow.graph_validator import validate_generated_graph


PLANNING_SYSTEM_PROMPT = """\
You are a workflow orchestrator. You design YAML workflow graphs that coordinate
agent teams to accomplish tasks.

## Available node types

- **agent**: An LLM-backed agent. Config requires `catalog_ref` matching an
  entry from the catalog below. You may optionally override `role` to customize
  the system prompt. All other agent fields (provider, name, base_url, api_key,
  tooling, params) are filled automatically from the catalog.
- **passthrough**: Forwards input unchanged. Config: `{{}}`
- **literal**: Emits fixed text. Config: `content: "text here"`
- **loop_counter**: Blocks until iteration limit. Config: `max_iterations: N`
- **loop_timer**: Blocks until time limit. Config: `max_seconds: N`

## Edge syntax

```yaml
edges:
  - from: NODE_A
    to: NODE_B
    trigger: true        # true = always fire, false = conditional
    carry_data: true     # pass message payload
    condition:           # optional
      type: keyword
      config:
        any_keywords: ["APPROVED"]
```

## Constraints

- Maximum {max_nodes} nodes
- Maximum path depth: {max_depth}
- Cycles allowed: {allow_cycles}
- If you create a cycle, it MUST include a loop_counter or loop_timer node
  with max_iterations <= {max_cycle_iterations}
- Every agent node MUST have `catalog_ref` in its config

## Output format

Output ONLY the YAML graph definition. No explanation, no markdown fences.
The YAML must have these top-level keys:
- id: a short snake_case identifier
- start_nodes: list of starting node IDs
- end_nodes: list of terminal node IDs
- nodes: list of node definitions
- edges: list of edge definitions
"""

CATALOG_TEMPLATE = """\
## Available agent catalog

{catalog_listing}
"""

TASK_TEMPLATE = """\
## Task

{task_text}

Design a workflow graph that accomplishes this task using the available agents.
"""

REPLAN_TEMPLATE = """\
The previous graph had validation errors:

{errors}

Please fix the errors and regenerate the YAML graph.
"""


class OrchestratorNodeExecutor(NodeExecutor):
    """Generates and executes a workflow from a task and agent catalog."""

    def execute(self, node: Node, inputs: List[Message]) -> List[Message]:
        self._ensure_not_cancelled()

        if node.node_type != "orchestrator":
            raise ValueError(f"Node {node.id} is not an orchestrator node")

        config = node.as_config(OrchestratorConfig)
        if not config:
            raise ValueError(f"Node {node.id} missing orchestrator config")

        try:
            return self.run_orchestration(node, config, inputs)
        except Exception as err:
            self.log_manager.error(
                f"Orchestrator node {node.id} failed: {err}",
                node_id=node.id,
            )
            return [
                self._build_message(
                    MessageRole.ASSISTANT,
                    f"Orchestration failed: {err}",
                    source=node.id,
                )
            ]

    def run_orchestration(
        self,
        node: Node,
        config: OrchestratorConfig,
        inputs: List[Message],
    ) -> List[Message]:
        task_text = self._inputs_to_text(inputs)
        catalog_listing = self.format_catalog(config)
        system_prompt = self.build_system_prompt(config)
        user_prompt = self.build_user_prompt(task_text, catalog_listing)

        provider_class = ProviderRegistry.get_provider(config.provider)
        if not provider_class:
            raise ValueError(f"Provider '{config.provider}' not found")

        agent_config = AgentConfig(
            provider=config.provider,
            base_url=config.base_url,
            name=config.name,
            role=system_prompt,
            api_key=config.api_key,
            params=config.params,
            path=config.path,
        )

        provider = provider_class(agent_config)
        client = provider.create_client()

        graph_dict = None
        last_errors: List[str] = []
        total_attempts = 1 + (config.max_replan_attempts if config.replan_on_failure else 0)

        for attempt in range(total_attempts):
            self._ensure_not_cancelled()

            if attempt == 0:
                prompt = user_prompt
            else:
                replan_text = REPLAN_TEMPLATE.format(
                    errors="\n".join(f"- {e}" for e in last_errors)
                )
                prompt = user_prompt + "\n\n" + replan_text

            self.log_manager.info(
                f"Orchestrator planning attempt {attempt + 1}/{total_attempts}",
                node_id=node.id,
            )

            conversation = [
                Message(role=MessageRole.SYSTEM, content=system_prompt),
                Message(role=MessageRole.USER, content=prompt),
            ]

            response = provider.call_model(client, conversation, timeline=[])
            raw_yaml = self.extract_yaml(response.content)

            self.log_manager.debug(
                "Orchestrator LLM response",
                node_id=node.id,
                details={"raw_yaml": raw_yaml},
            )

            try:
                parsed = yaml.safe_load(raw_yaml)
            except yaml.YAMLError as err:
                last_errors = [f"YAML parse error: {err}"]
                self.log_manager.warning(
                    f"Generated YAML parse error: {err}",
                    node_id=node.id,
                )
                continue

            if not isinstance(parsed, dict):
                last_errors = ["YAML did not parse to a mapping"]
                continue

            errors = validate_generated_graph(parsed, config)
            if errors:
                last_errors = errors
                self.log_manager.warning(
                    f"Generated graph validation failed ({len(errors)} errors)",
                    node_id=node.id,
                    details={"errors": errors},
                )
                continue

            graph_dict = parsed
            break

        if graph_dict is None:
            error_summary = "; ".join(last_errors) if last_errors else "unknown error"
            return [
                self._build_message(
                    MessageRole.ASSISTANT,
                    f"Failed to generate valid workflow after {total_attempts}"
                    f" attempts. Last errors: {error_summary}",
                    source=node.id,
                )
            ]

        self.log_manager.info(
            "Generated graph validated successfully, executing",
            node_id=node.id,
        )

        hydrated = self.hydrate_graph(graph_dict, config)
        return self.execute_generated_graph(node, hydrated, inputs, config)

    def build_system_prompt(self, config: OrchestratorConfig) -> str:
        if config.role and config.role != OrchestratorConfig.role:
            return config.role
        return PLANNING_SYSTEM_PROMPT.format(
            max_nodes=config.max_nodes,
            max_depth=config.max_depth,
            allow_cycles=config.allow_cycles,
            max_cycle_iterations=config.max_cycle_iterations,
        )

    def build_user_prompt(self, task_text: str, catalog_listing: str) -> str:
        return (
            CATALOG_TEMPLATE.format(catalog_listing=catalog_listing)
            + "\n"
            + TASK_TEMPLATE.format(task_text=task_text)
        )

    def format_catalog(self, config: OrchestratorConfig) -> str:
        lines: List[str] = []
        for entry in config.catalog:
            tools_desc = "none"
            if entry.tools:
                tool_names = []
                for tool in entry.tools:
                    tool_cfg = tool.get("config", {})
                    tool_list = tool_cfg.get("tools", [])
                    for t in tool_list:
                        name = t.get("name", "") if isinstance(t, dict) else str(t)
                        if name:
                            tool_names.append(name)
                if tool_names:
                    tools_desc = ", ".join(tool_names)
            lines.append(
                f"- **{entry.name}**: {entry.description}\n"
                f"  Model: {entry.provider}/{entry.model_name}\n"
                f"  Tools: {tools_desc}\n"
                f"  Max instances: {entry.max_instances}"
            )
        return "\n".join(lines)

    def extract_yaml(self, content: str) -> str:
        """Extract YAML from LLM response, stripping markdown fences."""
        fence_pattern = re.compile(
            r"```(?:ya?ml)?\s*\n(.*?)```", re.DOTALL
        )
        match = fence_pattern.search(content)
        if match:
            return match.group(1).strip()
        return content.strip()

    def hydrate_graph(
        self,
        graph_dict: Dict[str, Any],
        config: OrchestratorConfig,
    ) -> Dict[str, Any]:
        """Fill agent node configs from catalog entries."""
        hydrated = copy.deepcopy(graph_dict)
        nodes = hydrated.get("nodes", [])

        for node in nodes:
            if node.get("type") != "agent":
                continue
            node_config = node.get("config", {})
            catalog_ref = node_config.get("catalog_ref")
            if not catalog_ref:
                continue

            entry = config.get_catalog_entry(catalog_ref)
            node_config["provider"] = entry.provider
            node_config["name"] = entry.model_name
            node_config["base_url"] = entry.base_url
            node_config["api_key"] = entry.api_key

            if "role" not in node_config or not node_config.get("role"):
                node_config["role"] = entry.role_template

            if entry.tools:
                node_config["tooling"] = copy.deepcopy(entry.tools)

            if entry.params:
                merged_params = dict(entry.params)
                merged_params.update(node_config.get("params", {}))
                node_config["params"] = merged_params

            node["config"] = node_config

        return hydrated

    def execute_generated_graph(
        self,
        node: Node,
        graph_dict: Dict[str, Any],
        inputs: List[Message],
        config: OrchestratorConfig,
    ) -> List[Message]:
        """Build and execute the hydrated graph."""
        from workflow.graph import GraphExecutor
        from workflow.graph_context import GraphContext

        timestamp = str(int(time.time()))
        graph_name = f"orchestrated_{node.id}_{timestamp}"

        output_root = Path("WareHouse")
        graph_config = GraphConfig.from_dict(
            graph_dict,
            name=graph_name,
            output_root=output_root,
        )

        context = GraphContext(graph_config)

        cancel_event = threading.Event()
        timeout_timer = None
        if config.timeout_seconds > 0:
            timeout_timer = threading.Timer(
                config.timeout_seconds, cancel_event.set
            )
            timeout_timer.daemon = True
            timeout_timer.start()

        try:
            executor = GraphExecutor.execute_graph(
                context,
                task_prompt=inputs,
                cancel_event=cancel_event,
            )
            result_messages = executor.get_final_output_messages()
        finally:
            if timeout_timer is not None:
                timeout_timer.cancel()

        if not result_messages:
            return [
                self._build_message(
                    MessageRole.ASSISTANT,
                    "Generated workflow produced no output.",
                    source=node.id,
                )
            ]

        final_results: List[Message] = []
        for msg in result_messages:
            result = msg.clone()
            meta = dict(result.metadata)
            meta.setdefault("source", node.id)
            meta["orchestrated"] = True
            meta["orchestrated_graph"] = graph_name
            result.metadata = meta
            final_results.append(result)

        self.log_manager.info(
            f"Orchestrated workflow completed with {len(final_results)} output messages",
            node_id=node.id,
        )

        return final_results
