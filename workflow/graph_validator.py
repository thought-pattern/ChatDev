"""Validation for dynamically generated workflow graphs.

Ensures generated graphs conform to safety constraints before execution.
"""

from collections import deque
from typing import Any, Dict, List, Mapping, Set

from entity.configs.node.orchestrator import (
    ALLOWED_GENERATED_NODE_TYPES,
    OrchestratorConfig,
)


def validate_generated_graph(
    graph_dict: Dict[str, Any], config: OrchestratorConfig
) -> List[str]:
    """Validate a generated graph dictionary against orchestrator constraints.

    Returns a list of error strings. An empty list means the graph is valid.
    """
    errors: List[str] = []

    nodes_raw = graph_dict.get("nodes")
    if not isinstance(nodes_raw, list) or not nodes_raw:
        errors.append("graph must contain a non-empty 'nodes' list")
        return errors

    edges_raw = graph_dict.get("edges")
    if not isinstance(edges_raw, list):
        edges_raw = []

    start_nodes = graph_dict.get("start_nodes") or graph_dict.get("start")
    end_nodes = graph_dict.get("end_nodes") or graph_dict.get("end")
    if not start_nodes:
        errors.append("graph must define start_nodes (or start)")
    if not end_nodes:
        errors.append("graph must define end_nodes (or end)")

    if isinstance(start_nodes, str):
        start_nodes = [start_nodes]
    if isinstance(end_nodes, str):
        end_nodes = [end_nodes]

    node_ids: Set[str] = set()
    node_types: Dict[str, str] = {}
    node_configs: Dict[str, Dict[str, Any]] = {}

    for idx, node in enumerate(nodes_raw):
        if not isinstance(node, Mapping):
            errors.append(f"nodes[{idx}]: expected mapping")
            continue
        node_id = node.get("id")
        if not node_id or not isinstance(node_id, str):
            errors.append(f"nodes[{idx}]: missing or invalid 'id'")
            continue
        if node_id in node_ids:
            errors.append(f"duplicate node id '{node_id}'")
        node_ids.add(node_id)

        node_type = node.get("type", "")
        node_types[node_id] = node_type
        node_configs[node_id] = node.get("config") or {}

    errors.extend(check_node_count(node_ids, config.max_nodes))
    errors.extend(check_type_whitelist(node_types))
    errors.extend(check_start_end_exist(start_nodes, end_nodes, node_ids))
    errors.extend(check_edge_validity(edges_raw, node_ids))

    adjacency = build_adjacency(edges_raw, node_ids)
    errors.extend(check_depth_limit(adjacency, start_nodes or [], config.max_depth))

    if not config.allow_cycles:
        cycles = find_cycles(adjacency)
        if cycles:
            errors.append(
                f"cycles detected but allow_cycles is false: {cycles}"
            )
    else:
        errors.extend(
            check_cycle_guards(
                adjacency, node_types, node_configs, config.max_cycle_iterations
            )
        )

    errors.extend(check_catalog_compliance(node_types, node_configs, config))
    errors.extend(check_instance_limits(node_configs, config))
    errors.extend(check_orphan_nodes(adjacency, start_nodes or [], node_ids))

    return errors


def check_node_count(node_ids: Set[str], max_nodes: int) -> List[str]:
    if len(node_ids) > max_nodes:
        return [f"node count {len(node_ids)} exceeds max_nodes {max_nodes}"]
    return []


def check_type_whitelist(node_types: Dict[str, str]) -> List[str]:
    errors: List[str] = []
    for node_id, node_type in node_types.items():
        if node_type not in ALLOWED_GENERATED_NODE_TYPES:
            errors.append(
                f"node '{node_id}' has disallowed type '{node_type}'"
                f" (allowed: {sorted(ALLOWED_GENERATED_NODE_TYPES)})"
            )
    return errors


def check_start_end_exist(
    start_nodes: List[str], end_nodes: List[str], node_ids: Set[str]
) -> List[str]:
    errors: List[str] = []
    if start_nodes:
        for sid in start_nodes:
            if sid not in node_ids:
                errors.append(f"start node '{sid}' not found in nodes")
    if end_nodes:
        for eid in end_nodes:
            if eid not in node_ids:
                errors.append(f"end node '{eid}' not found in nodes")
    return errors


def check_edge_validity(
    edges_raw: List[Any], node_ids: Set[str]
) -> List[str]:
    errors: List[str] = []
    for idx, edge in enumerate(edges_raw):
        if not isinstance(edge, Mapping):
            errors.append(f"edges[{idx}]: expected mapping")
            continue
        from_id = edge.get("from", "")
        to_id = edge.get("to", "")
        if from_id not in node_ids:
            errors.append(f"edges[{idx}]: 'from' node '{from_id}' not found")
        if to_id not in node_ids:
            errors.append(f"edges[{idx}]: 'to' node '{to_id}' not found")
    return errors


def build_adjacency(
    edges_raw: List[Any], node_ids: Set[str]
) -> Dict[str, List[str]]:
    adjacency: Dict[str, List[str]] = {nid: [] for nid in node_ids}
    for edge in edges_raw:
        if not isinstance(edge, Mapping):
            continue
        from_id = edge.get("from", "")
        to_id = edge.get("to", "")
        if from_id in node_ids and to_id in node_ids:
            adjacency[from_id].append(to_id)
    return adjacency


def check_depth_limit(
    adjacency: Dict[str, List[str]],
    start_nodes: List[str],
    max_depth: int,
) -> List[str]:
    """BFS shortest path depth from start nodes (safe for cyclic graphs)."""
    if not start_nodes:
        return []

    max_dist = 0
    visited: Dict[str, int] = {}
    queue: deque = deque()

    for sid in start_nodes:
        if sid in adjacency and sid not in visited:
            queue.append((sid, 0))
            visited[sid] = 0

    while queue:
        node_id, dist = queue.popleft()
        if dist > visited.get(node_id, dist):
            continue
        max_dist = max(max_dist, dist)
        for neighbor in adjacency.get(node_id, []):
            new_dist = dist + 1
            if neighbor not in visited:
                visited[neighbor] = new_dist
                queue.append((neighbor, new_dist))

    if max_dist > max_depth:
        return [f"graph depth {max_dist} exceeds max_depth {max_depth}"]
    return []


def find_cycles(adjacency: Dict[str, List[str]]) -> List[List[str]]:
    """Find all cycles using DFS."""
    white, gray, black = 0, 1, 2
    color: Dict[str, int] = {n: white for n in adjacency}
    cycles: List[List[str]] = []
    path: List[str] = []

    def dfs(node: str) -> None:
        color[node] = gray
        path.append(node)
        for neighbor in adjacency.get(node, []):
            if color.get(neighbor) == gray:
                cycle_start = path.index(neighbor)
                cycles.append(list(path[cycle_start:]))
            elif color.get(neighbor) == white:
                dfs(neighbor)
        path.pop()
        color[node] = black

    for node in adjacency:
        if color.get(node) == white:
            dfs(node)

    return cycles


def check_cycle_guards(
    adjacency: Dict[str, List[str]],
    node_types: Dict[str, str],
    node_configs: Dict[str, Dict[str, Any]],
    max_cycle_iterations: int,
) -> List[str]:
    """Every cycle must contain a loop_counter or loop_timer with bounded iterations."""
    errors: List[str] = []
    cycles = find_cycles(adjacency)

    guard_types = {"loop_counter", "loop_timer"}

    for cycle in cycles:
        cycle_set = set(cycle)
        has_guard = False
        for node_id in cycle_set:
            if node_types.get(node_id) in guard_types:
                cfg = node_configs.get(node_id, {})
                max_iter = cfg.get("max_iterations")
                if isinstance(max_iter, int) and max_iter <= max_cycle_iterations:
                    has_guard = True
                    break
                elif isinstance(max_iter, int):
                    errors.append(
                        f"loop guard '{node_id}' has max_iterations={max_iter}"
                        f" exceeding limit {max_cycle_iterations}"
                    )
                    has_guard = True
                    break
                else:
                    errors.append(
                        f"loop guard '{node_id}' missing max_iterations config"
                    )
        if not has_guard:
            errors.append(
                f"cycle {cycle} has no loop_counter or loop_timer guard"
            )

    return errors


def check_catalog_compliance(
    node_types: Dict[str, str],
    node_configs: Dict[str, Dict[str, Any]],
    config: OrchestratorConfig,
) -> List[str]:
    """Every agent node must reference a valid catalog entry."""
    errors: List[str] = []
    catalog_names = {entry.name for entry in config.catalog}

    for node_id, node_type in node_types.items():
        if node_type != "agent":
            continue
        cfg = node_configs.get(node_id, {})
        catalog_ref = cfg.get("catalog_ref")
        if not catalog_ref:
            errors.append(
                f"agent node '{node_id}' missing 'catalog_ref' in config"
            )
        elif catalog_ref not in catalog_names:
            errors.append(
                f"agent node '{node_id}' references unknown catalog entry"
                f" '{catalog_ref}' (available: {sorted(catalog_names)})"
            )

    return errors


def check_instance_limits(
    node_configs: Dict[str, Dict[str, Any]],
    config: OrchestratorConfig,
) -> List[str]:
    """Count per catalog entry must not exceed max_instances."""
    errors: List[str] = []
    counts: Dict[str, int] = {}
    limits: Dict[str, int] = {entry.name: entry.max_instances for entry in config.catalog}

    for cfg in node_configs.values():
        ref = cfg.get("catalog_ref")
        if ref:
            counts[ref] = counts.get(ref, 0) + 1

    for ref, count in counts.items():
        limit = limits.get(ref, 0)
        if limit and count > limit:
            errors.append(
                f"catalog entry '{ref}' used {count} times,"
                f" exceeding max_instances {limit}"
            )

    return errors


def check_orphan_nodes(
    adjacency: Dict[str, List[str]],
    start_nodes: List[str],
    node_ids: Set[str],
) -> List[str]:
    """All nodes must be reachable from start nodes."""
    if not start_nodes:
        return []

    reachable: Set[str] = set()
    queue: deque = deque(s for s in start_nodes if s in node_ids)
    while queue:
        node_id = queue.popleft()
        if node_id in reachable:
            continue
        reachable.add(node_id)
        for neighbor in adjacency.get(node_id, []):
            if neighbor not in reachable:
                queue.append(neighbor)

    orphans = node_ids - reachable
    if orphans:
        return [f"orphan nodes not reachable from start: {sorted(orphans)}"]
    return []
