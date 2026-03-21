"""Configuration dataclasses for orchestrator nodes."""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Sequence

from entity.configs.base import (
    BaseConfig,
    ConfigError,
    ConfigFieldSpec,
    optional_bool,
    optional_dict,
    optional_str,
    require_mapping,
    require_str,
    extend_path,
)


DEFAULT_ORCHESTRATOR_ROLE = (
    "You are a workflow orchestrator. Given a task description and a catalog of"
    " available agent archetypes, you design a YAML workflow graph that"
    " accomplishes the task. Output ONLY valid YAML for the graph definition."
)

ALLOWED_GENERATED_NODE_TYPES = frozenset(
    {"agent", "passthrough", "literal", "loop_counter", "loop_timer"}
)


def coerce_positive_int(value, *, field_path, minimum=1):
    if isinstance(value, bool):
        raise ConfigError("expected integer", field_path)
    if isinstance(value, int):
        coerced = value
    else:
        raise ConfigError("expected integer", field_path)
    if coerced < minimum:
        raise ConfigError(f"value must be >= {minimum}", field_path)
    return coerced


def coerce_positive_float(value, *, field_path, minimum=0.0):
    if isinstance(value, (int, float)):
        coerced = float(value)
    else:
        raise ConfigError("expected number", field_path)
    if coerced < minimum:
        raise ConfigError(f"value must be >= {minimum}", field_path)
    return coerced


@dataclass
class AgentCatalogEntry(BaseConfig):
    name: str = ""
    description: str = ""
    provider: str = ""
    model_name: str = ""
    base_url: str = "${BASE_URL}"
    api_key: str = "${API_KEY}"
    role_template: str = ""
    tools: List[Dict[str, Any]] = field(default_factory=list)
    max_instances: int = 3
    params: Dict[str, Any] = field(default_factory=dict)

    FIELD_SPECS = {
        "name": ConfigFieldSpec(
            name="name",
            display_name="Role Name",
            type_hint="str",
            required=True,
            description="Role identifier (e.g. developer, reviewer)",
        ),
        "description": ConfigFieldSpec(
            name="description",
            display_name="Description",
            type_hint="str",
            required=True,
            description="What this agent archetype does",
        ),
        "provider": ConfigFieldSpec(
            name="provider",
            display_name="Provider",
            type_hint="str",
            required=True,
            description="Model provider (e.g. openai, bedrock)",
        ),
        "model_name": ConfigFieldSpec(
            name="model_name",
            display_name="Model Name",
            type_hint="str",
            required=True,
            description="Model identifier",
        ),
        "base_url": ConfigFieldSpec(
            name="base_url",
            display_name="Base URL",
            type_hint="str",
            required=False,
            default="${BASE_URL}",
            description="Provider endpoint",
            advance=True,
        ),
        "api_key": ConfigFieldSpec(
            name="api_key",
            display_name="API Key",
            type_hint="str",
            required=False,
            default="${API_KEY}",
            description="Credential reference",
            advance=True,
        ),
        "role_template": ConfigFieldSpec(
            name="role_template",
            display_name="System Prompt Template",
            type_hint="text",
            required=True,
            description="System prompt for the agent role",
        ),
        "tools": ConfigFieldSpec(
            name="tools",
            display_name="Tools",
            type_hint="list[dict]",
            required=False,
            default=[],
            description="Tooling configuration dicts",
            advance=True,
        ),
        "max_instances": ConfigFieldSpec(
            name="max_instances",
            display_name="Max Instances",
            type_hint="int",
            required=False,
            default=3,
            description="Maximum nodes of this archetype in generated graphs",
            advance=True,
        ),
        "params": ConfigFieldSpec(
            name="params",
            display_name="Model Parameters",
            type_hint="dict[str, Any]",
            required=False,
            default={},
            description="Default model call parameters",
            advance=True,
        ),
    }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], *, path: str) -> "AgentCatalogEntry":
        mapping = require_mapping(data, path)
        name = require_str(mapping, "name", path)
        description = require_str(mapping, "description", path)
        provider = require_str(mapping, "provider", path)
        model_name = require_str(mapping, "model_name", path)
        base_url = optional_str(mapping, "base_url", path) or "${BASE_URL}"
        api_key = optional_str(mapping, "api_key", path) or "${API_KEY}"
        role_template = require_str(mapping, "role_template", path)

        raw_tools = mapping.get("tools")
        tools: List[Dict[str, Any]] = []
        if raw_tools is not None:
            if not isinstance(raw_tools, list):
                raise ConfigError("tools must be a list", extend_path(path, "tools"))
            for idx, item in enumerate(raw_tools):
                if not isinstance(item, Mapping):
                    raise ConfigError(
                        "each tool entry must be a mapping",
                        extend_path(path, f"tools[{idx}]"),
                    )
                tools.append(dict(item))

        max_instances = coerce_positive_int(
            mapping.get("max_instances", 3),
            field_path=extend_path(path, "max_instances"),
        )
        params = optional_dict(mapping, "params", path) or {}

        return cls(
            name=name,
            description=description,
            provider=provider,
            model_name=model_name,
            base_url=base_url,
            api_key=api_key,
            role_template=role_template,
            tools=tools,
            max_instances=max_instances,
            params=params,
            path=path,
        )


@dataclass
class OrchestratorConfig(BaseConfig):
    provider: str = ""
    name: str = ""
    base_url: str = "${BASE_URL}"
    api_key: str = "${API_KEY}"
    role: str = DEFAULT_ORCHESTRATOR_ROLE
    catalog: List[AgentCatalogEntry] = field(default_factory=list)
    max_nodes: int = 20
    max_depth: int = 10
    max_cycle_iterations: int = 10
    timeout_seconds: float = 300.0
    allow_cycles: bool = True
    replan_on_failure: bool = True
    max_replan_attempts: int = 2
    params: Dict[str, Any] = field(default_factory=dict)

    FIELD_SPECS = {
        "provider": ConfigFieldSpec(
            name="provider",
            display_name="Orchestrator Provider",
            type_hint="str",
            required=True,
            description="LLM provider for the planning agent",
        ),
        "name": ConfigFieldSpec(
            name="name",
            display_name="Model Name",
            type_hint="str",
            required=True,
            description="Model name for the planning agent",
        ),
        "base_url": ConfigFieldSpec(
            name="base_url",
            display_name="Base URL",
            type_hint="str",
            required=False,
            default="${BASE_URL}",
            description="Provider endpoint",
            advance=True,
        ),
        "api_key": ConfigFieldSpec(
            name="api_key",
            display_name="API Key",
            type_hint="str",
            required=False,
            default="${API_KEY}",
            description="Credential reference",
            advance=True,
        ),
        "role": ConfigFieldSpec(
            name="role",
            display_name="System Prompt",
            type_hint="text",
            required=False,
            default=DEFAULT_ORCHESTRATOR_ROLE,
            description="System prompt for the orchestrator planning LLM",
        ),
        "catalog": ConfigFieldSpec(
            name="catalog",
            display_name="Agent Catalog",
            type_hint="list[AgentCatalogEntry]",
            required=True,
            description="Available agent archetypes for workflow generation",
            child=AgentCatalogEntry,
        ),
        "max_nodes": ConfigFieldSpec(
            name="max_nodes",
            display_name="Max Nodes",
            type_hint="int",
            required=False,
            default=20,
            description="Maximum nodes in generated graph",
            advance=True,
        ),
        "max_depth": ConfigFieldSpec(
            name="max_depth",
            display_name="Max Depth",
            type_hint="int",
            required=False,
            default=10,
            description="Maximum longest path in generated graph",
            advance=True,
        ),
        "max_cycle_iterations": ConfigFieldSpec(
            name="max_cycle_iterations",
            display_name="Max Cycle Iterations",
            type_hint="int",
            required=False,
            default=10,
            description="Maximum loop guard iterations per cycle",
            advance=True,
        ),
        "timeout_seconds": ConfigFieldSpec(
            name="timeout_seconds",
            display_name="Timeout Seconds",
            type_hint="float",
            required=False,
            default=300.0,
            description="Global execution timeout for the generated workflow",
            advance=True,
        ),
        "allow_cycles": ConfigFieldSpec(
            name="allow_cycles",
            display_name="Allow Cycles",
            type_hint="bool",
            required=False,
            default=True,
            description="Whether the generated graph may contain feedback loops",
            advance=True,
        ),
        "replan_on_failure": ConfigFieldSpec(
            name="replan_on_failure",
            display_name="Replan on Failure",
            type_hint="bool",
            required=False,
            default=True,
            description="Retry with validation errors appended if generation fails",
        ),
        "max_replan_attempts": ConfigFieldSpec(
            name="max_replan_attempts",
            display_name="Max Replan Attempts",
            type_hint="int",
            required=False,
            default=2,
            description="Maximum retry attempts for failed generation",
            advance=True,
        ),
        "params": ConfigFieldSpec(
            name="params",
            display_name="Call Parameters",
            type_hint="dict[str, Any]",
            required=False,
            default={},
            description="Orchestrator model call parameters",
            advance=True,
        ),
    }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], *, path: str) -> "OrchestratorConfig":
        mapping = require_mapping(data, path)
        provider = require_str(mapping, "provider", path)

        name_value = mapping.get("name")
        if isinstance(name_value, str) and name_value.strip():
            model_name = name_value.strip()
        else:
            raise ConfigError(
                "model.name must be a non-empty string",
                extend_path(path, "name"),
            )

        base_url = optional_str(mapping, "base_url", path) or "${BASE_URL}"
        api_key = optional_str(mapping, "api_key", path) or "${API_KEY}"
        role = optional_str(mapping, "role", path) or DEFAULT_ORCHESTRATOR_ROLE
        params = optional_dict(mapping, "params", path) or {}

        raw_catalog = mapping.get("catalog")
        if not raw_catalog or not isinstance(raw_catalog, list):
            raise ConfigError(
                "catalog must be a non-empty list of agent archetypes",
                extend_path(path, "catalog"),
            )
        catalog: List[AgentCatalogEntry] = []
        seen_names: set = set()
        for idx, item in enumerate(raw_catalog):
            entry = AgentCatalogEntry.from_dict(
                item, path=extend_path(path, f"catalog[{idx}]")
            )
            if entry.name in seen_names:
                raise ConfigError(
                    f"duplicate catalog entry name '{entry.name}'",
                    extend_path(path, f"catalog[{idx}].name"),
                )
            seen_names.add(entry.name)
            catalog.append(entry)

        max_nodes = coerce_positive_int(
            mapping.get("max_nodes", 20),
            field_path=extend_path(path, "max_nodes"),
        )
        max_depth = coerce_positive_int(
            mapping.get("max_depth", 10),
            field_path=extend_path(path, "max_depth"),
        )
        max_cycle_iterations = coerce_positive_int(
            mapping.get("max_cycle_iterations", 10),
            field_path=extend_path(path, "max_cycle_iterations"),
        )
        timeout_seconds = coerce_positive_float(
            mapping.get("timeout_seconds", 300.0),
            field_path=extend_path(path, "timeout_seconds"),
            minimum=1.0,
        )
        allow_cycles = optional_bool(mapping, "allow_cycles", path, default=True)
        if allow_cycles is None:
            allow_cycles = True
        replan_on_failure = optional_bool(
            mapping, "replan_on_failure", path, default=True
        )
        if replan_on_failure is None:
            replan_on_failure = True
        max_replan_attempts = coerce_positive_int(
            mapping.get("max_replan_attempts", 2),
            field_path=extend_path(path, "max_replan_attempts"),
            minimum=0,
        )

        return cls(
            provider=provider,
            name=model_name,
            base_url=base_url,
            api_key=api_key,
            role=role,
            catalog=catalog,
            max_nodes=max_nodes,
            max_depth=max_depth,
            max_cycle_iterations=max_cycle_iterations,
            timeout_seconds=timeout_seconds,
            allow_cycles=allow_cycles,
            replan_on_failure=replan_on_failure,
            max_replan_attempts=max_replan_attempts,
            params=params,
            path=path,
        )

    def get_catalog_entry(self, name: str) -> AgentCatalogEntry:
        for entry in self.catalog:
            if entry.name == name:
                return entry
        raise ConfigError(f"catalog entry '{name}' not found", self.path)
