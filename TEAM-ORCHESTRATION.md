# Team Orchestration: Fleet and Flock Management

**Thought Pattern AI**
**Design Document**

## Purpose

Tapestry agents are deployed as complete, isolated instances — each with its own Actor, Regulator, Motivator, Knowledge Engine, and Will. A customer may have one agent or twenty. Thought Pattern AI manages agents across all customers simultaneously.

This document describes the management layer that sits outside Tapestry instances. It covers three operational scopes: individual agent management, customer flock management (all agents within one engagement), and company fleet management (all agents across all customers). The management layer provides the human-facing product surface for customers and the operational console for Thought Pattern AI.

## Terminology

| Term | Meaning |
|------|---------|
| **Instance** | A single Tapestry agent deployment (one AWS account, one Actor, one Regulator, one Motivator) |
| **Flock** | All instances deployed for a single customer engagement |
| **Fleet** | All instances across all customers managed by Thought Pattern AI |
| **Console** | The management interface (web UI, SDK, CLI) |

## Core Principle

The management layer talks to Regulators. It does not reach inside instances.

Every Tapestry instance is a black box from the management layer's perspective. The Regulator is the sole interface. Requests enter through the Regulator. Responses come from the Regulator. The management layer does not interact with the Actor, the Knowledge Engine, the Motivator, or any other internal component. This boundary is not a convention. It is the architectural invariant that preserves the governance model.

## Human Oversight Model

The human is on the loop, not in the loop. The management layer is designed for monitoring and intervention, not approval gating.

An operator using the management console monitors what agents are doing, reviews justifications for actions taken, handles IDK escalations that require human judgment, and maintains oversight of the operational envelope. The operator is not approving every action — that creates a bottleneck that defeats the purpose of autonomous agents. The operator is available for escalation, able to intervene, but not required for every decision.

IDK escalations that require human judgment queue via SQS. The operator processes the queue when available. The system does not hallucinate an answer to avoid bothering the operator. An IDK that sits in a queue for hours is better than a fabricated answer that ships immediately.

This oversight model applies at all three operational scopes. A customer operator monitors their flock. A Thought Pattern AI operator monitors the fleet. Both see the same kinds of information at different scales — agent status, active work, pending escalations, coordination activity.

## Collective Blind Spot Defense

When multiple instances collaborate, individual requests may appear benign while the aggregate reveals harmful intent — fifty innocuous queries collectively building something dangerous. The architecture addresses this through independent Regulator evaluation at every boundary.

Each inter-instance message carries its justification. The receiving instance's Regulator evaluates independently — it does not trust the sending instance's judgment. This means every claim, every request, every coordination message is evaluated against the receiving instance's Will by the receiving instance's Regulator. There is no way to build a harmful aggregate by distributing innocuous pieces across instances, because each piece is evaluated in context by a Regulator that maintains its own state.

The message bus is infrastructure, not architecture. SNS/SQS carries communication but does not define the protocol. The protocol is: every message carries justification, every Regulator evaluates independently, and trust scores adjust based on validation outcomes.

## Foundation: ChatDev 2.0

The management layer is built on [ChatDev 2.0](https://github.com/OpenBMB/ChatDev) (DevAll), an open-source multi-agent orchestration platform from OpenBMB, licensed under Apache 2.0.

### Why ChatDev

ChatDev provides infrastructure that would otherwise be built from scratch:

**YAML-defined coordination topologies.** Agent relationships, routing conditions, and workflow patterns are defined declaratively. Operations personnel configure agent coordination without writing code.

**Vue 3 web console.** A working web interface with monitoring, status display, and workflow visualization. The console shows which agents are active, what messages are in flight, and where work is blocked.

**Python SDK.** Programmatic access to the orchestration engine for automation, batch operations, and integration with deployment pipelines.

**MCP integration.** ChatDev supports Model Context Protocol tooling. Tapestry instances expose MCP interfaces. The integration surface exists on both sides.

**DAG execution engine.** Directed acyclic graph workflows with conditional edge routing, cycle detection, and parallel execution. Operational workflows (onboarding, monitoring, coordination patterns) map naturally to DAGs.

**Batch execution and laboratory interface.** ChatDev 2.0.1 added batch run capability for large-scale operations and experimental configurations.

### What ChatDev Is Not

ChatDev does not replace any Tapestry component. It does not replace the Motivator (internal task scheduling), the Actor (task execution), or the Regulator (governance). It does not understand proof construction, knowledge graphs, or training pipelines. It does not need to. It is the management and coordination layer that sits outside the instances and communicates exclusively through the Regulator interface.

## Architecture

```
                                  ┌───────────────────┐
                                  │  Agent Registry    │
                                  │  (control plane    │
                                  │   account)         │
                                  └────────┬──────────┘
                                           │ queries
                    ┌──────────────────────┼──────────────────┐
                    │    MANAGEMENT LAYER (ChatDev)            │
                    │                      │                   │
                    │  ┌─────────┐  ┌──────▼───┐  ┌────────┐ │
                    │  │ Web     │  │ Python   │  │  CLI   │ │
                    │  │ Console │  │ SDK      │  │        │ │
                    │  └────┬────┘  └────┬─────┘  └───┬────┘ │
                    │       │            │            │       │
                    │       ▼            ▼            ▼       │
                    │  ┌──────────────────────────────────┐   │
                    │  │     Orchestration Engine          │   │
                    │  │     (DAG execution, routing,      │   │
                    │  │      conditions, monitoring)      │   │
                    │  └──────────┬───────────┬────────────┘   │
                    └─────────────┼───────────┼────────────────┘
                                  │           │
                    ┌─────────────┘           └─────────┐
                    ▼                                   ▼
             ┌──────────┐                        ┌──────────┐
             │ Regulator│                        │ Regulator│
             │ Adapter  │                        │ Adapter  │
             └────┬─────┘                        └────┬─────┘
                  │                                   │
             ┌────▼─────┐                        ┌────▼─────┐
             │ Tapestry │                        │ Tapestry │
             │ Instance │◄──── SNS/SQS ────────►│ Instance │
             │ (opaque) │   (knowledge buses)    │ (opaque) │
             └──────────┘                        └──────────┘
```

### The Regulator Adapter

The Regulator Adapter is a thin wrapper that presents a Tapestry instance as a ChatDev node. It translates between the ChatDev node protocol and the Regulator's request/response interface.

The adapter handles four response types:

| Regulator Response | ChatDev Behavior |
|--------------------|------------------|
| **Answer** | Forward result on the default edge |
| **Reject** | Forward on the reject edge (route to fallback or surface to requester) |
| **Justify** | Route justification request back to the originating node; on response, re-submit to the same Regulator |
| **IDK** | Register the inquiry as pending; on callback from the instance, resume the original flow |

The Justify loop terminates after one round. The Regulator gives the requester one opportunity to explain. After justification, the Regulator accepts or rejects. There is no infinite loop.

The IDK response is synchronous from ChatDev's perspective — the Regulator immediately returns "I don't know, but I will find out." The research happens internally (the Motivator queues a research task for the Actor). When the research completes, the instance's Regulator pushes the result back through the adapter as a callback. ChatDev routes the callback to the original requester. This is two separate synchronous interactions, not one async operation.

### Data Governance at the Boundary

The Regulator Adapter enforces data ownership rules at the management layer boundary:

**Outbound from instance**: The Regulator already controls what leaves the instance. CUSTOMER-flagged data does not exit through the Regulator to external parties. The adapter does not override this — the Regulator's governance is authoritative.

**Between instances**: When Instance A sends a result to Instance B through the management layer, the adapter attaches provenance metadata — the originating instance identity and trust context. Instance B's Regulator evaluates the inbound request like any other external input, including Will evaluation and trust assessment. The management layer does not make trust decisions. It transports messages. The receiving Regulator decides what to do with them.

**Customer boundary**: CUSTOMER-flagged data from Customer X's flock never routes to Customer Y's flock. The management layer enforces this at the routing level — edges between instances in different customer flocks do not exist in the customer-facing deployment. The fleet-facing deployment can observe cross-customer metrics (aggregated, anonymized) but cannot access customer data.

### Instance Identity

Each Tapestry instance is assigned a UUIDv7 at provisioning time. This is the instance's stable identity across the management layer, inter-instance communication, and the knowledge buses. UUIDv7 is time-ordered, providing chronological sorting for fleet management, dashboard ordering, and log correlation.

Both the UUIDv7 and a human-friendly name are stored in the instance's `will.yml`. The Will already defines the agent's identity — its scope, role, permissions, and governance. Co-locating the instance identifier and display name with the governance document keeps identity and governance in one place. The UUIDv7 is generated at provisioning and written into `will.yml` as a final step. The human-friendly name is defined during engagement setup. Both are immutable for the lifetime of the instance.

```yaml
# will.yml (identity fields)
instance:
  id: 01912345-6789-7abc-def0-123456789abc   # UUIDv7, generated at provisioning
  name: "Compliance Analyst"                    # Human-friendly, set during engagement setup
```

The Regulator includes the instance UUIDv7 in every outbound message. The Regulator Adapter reads it from responses and attaches it as provenance metadata on inter-instance messages. The Instance Registry indexes by it.

This is a Tapestry-side requirement (§1 Foundation), not a ChatDev modification. The management layer consumes the UUIDv7 but does not generate or manage it.

### Inter-Instance Trust

Inter-instance trust is distinct from Knowledge Graph trust. KG trust (§24) measures data quality — is this fact reliable? Inter-instance trust measures source reliability — when Instance A tells Instance B something, how much should B weight it? These are orthogonal dimensions. A highly trusted instance can relay a low-trust fact. A low-trust instance can relay a practice-validated claim. The receiving instance needs both signals to make a correct confidence assessment.

Inter-instance trust uses the same mechanism as human trust scoring (§24) applied to instance entities identified by their UUIDv7. The management layer's only role is transporting the UUIDv7 in message provenance (modification 4). Everything else — trust score storage, confidence weighting, validation feedback — is internal to the receiving Tapestry instance.

**Trust Model**

Instances start at a trust score of 0.6 — higher than the 0.3 starting score for humans, because instance output has already passed through a Regulator and claims backed by proof chains carry structural reliability that raw human input does not.

Trust adjusts based on validation outcomes. When Instance B receives a claim from Instance A and subsequently validates it through B's own proof pipeline, A's trust score from B's perspective increases. When A's claims are contradicted by B's validation, A's trust score decreases. The adjustment increment is ±0.01 per validated claim, matching the human trust adjustment rate.

| Event | Adjustment | Example |
|-------|------------|---------|
| A's claim validated by B's proof pipeline | +0.01 | A said "library X has vulnerability Y", B confirmed through its own research |
| A's claim contradicted by B's validation | -0.01 | A said "API endpoint returns JSON", B found it returns XML |
| A's claim used in B's successful proof | +0.01 | B built a proof chain that included A's claim as a premise |
| A's claim caused B's proof to fail | -0.01 | B's proof failed because A's premise was incorrect |

Trust scores are per-relationship and directional. Instance A's trust score from B's perspective is independent of B's trust score from A's perspective. A compliance analyst that consistently provides accurate regulatory claims to a code reviewer earns high trust in that direction. The code reviewer's trust in the opposite direction depends on its own track record with the compliance analyst.

**Confidence Weighting**

When Instance B's Regulator receives a claim from Instance A, it looks up A's UUIDv7 in B's Knowledge Graph. If A is unknown, B creates an entity for A with the 0.6 starting trust score. A's trust score then weights the initial confidence of the incoming claim.

A claim arriving from an instance with trust score 0.8 enters the receiving KG with higher initial confidence than the same claim from an instance with trust score 0.4. Both claims still promote through the normal validation pathway (RESEARCHED → SIMULATION-VALIDATED → PRACTICE-VALIDATED). The trust score affects starting position, not ceiling.

**Trust Score Storage**

Each instance maintains its own trust scores for every instance it has interacted with. These scores are stored in the instance's Knowledge Graph as entity attributes on the source instance node, using the UUIDv7 as the entity identifier — the same schema used for human trust scores.

The management layer does not store or manage trust scores. Trust is a per-instance judgment, not a centralized rating. The fleet console can observe trust scores across instances for diagnostic purposes (identifying instances whose claims are consistently rejected by peers) but does not modify them. Trust scores are earned through validation, not assigned by operations.

**Tapestry-Side Requirements**

Implementing inter-instance trust requires extending §24 Trust Stratification with:

- Instance entities as a source type alongside human entities, identified by UUIDv7
- Starting trust score of 0.6 for instance entities (versus 0.3 for humans)
- Trust score adjustment hooks in the fact extraction pipeline that fire when a claim with inter-instance provenance is validated or contradicted
- The same ±0.01 adjustment logic and confidence weighting already designed for human trust scores

No new ChatDev modification is required beyond modification 4 (Provenance Metadata on Messages), which already carries the sender's UUIDv7.

### Knowledge Buses

Two knowledge buses exist: fleet-level and flock-level. There is no cross-flock bus. This is not a rule enforced at runtime — it is a topology that is never built. No SNS topic spans multiple flocks.

Both buses are implemented on AWS SNS/SQS — the same infrastructure pattern already in the communication architecture design (§42) for email routing. SNS handles fan-out publication. SQS queues per subscribing instance provide buffered delivery, retry, dead-letter handling, and message persistence. No custom pub/sub infrastructure is required.

**Fleet Knowledge Bus**

One SNS topic for the entire fleet. Carries PUBLIC and COMPANY claims only. Every instance subscribes through an SQS queue. When any instance proves a PUBLIC or COMPANY claim, its Regulator publishes to the fleet topic. All instances across all customers receive it.

This is how Thought Pattern AI's accumulated knowledge propagates. When one agent proves something about a public API's behavior, a Python standard library function, or a regulatory framework, every agent in the fleet benefits.

CUSTOMER data never touches the fleet bus. The Regulator enforces this — it checks the ownership flag before publishing. The bus has no filtering logic. The Regulator is the authority.

**Flock Knowledge Bus**

One SNS topic per flock. Carries PUBLIC, COMPANY, and CUSTOMER claims. Only instances within the flock subscribe. When an instance proves a claim relevant to the flock's shared domain, its Regulator publishes to the flock topic.

CUSTOMER-flagged data flows on the flock bus because all instances in the flock serve the same customer under the same engagement. The flock boundary is the customer boundary.

**What Flows on the Buses**

When an instance proves a claim and promotes it to SIMULATION-VALIDATED or PRACTICE-VALIDATED, the Regulator can publish it to the appropriate bus. Other instances subscribe and ingest published claims through their normal fact extraction pipeline.

| Ownership Flag | Fleet Bus | Flock Bus | Cross-Flock |
|----------------|-----------|-----------|-------------|
| PUBLIC | Yes | Yes | N/A (no cross-flock bus exists) |
| COMPANY | Yes | Yes | N/A |
| CUSTOMER | Never | Yes | N/A |

**Ingestion Path**

Claims arriving through either bus are not injected directly into the receiving instance's Knowledge Graph. They enter through the normal fact extraction pipeline — the same path used for research results and human-provided claims. The receiving instance's Regulator evaluates the claim. The fact extraction pipeline (DCE, AFaCTA, SRF, CovEReD) processes it. The claim enters the KG at the RESEARCHED trust level with initial confidence weighted by the sending instance's inter-instance trust score.

This is deliberate. The buses are knowledge sharing mechanisms, not replication mechanisms. Each instance independently validates what it receives. Two instances may hold the same claim at different confidence levels because their validation histories differ.

**Publication Criteria**

Not every proven claim is worth publishing. An instance's Regulator decides what to publish based on:

- **Trust level**: Only SIMULATION-VALIDATED and PRACTICE-VALIDATED claims are published. RESEARCHED claims have not been proven and do not warrant broadcast.
- **Relevance**: Claims are tagged with domain categories. Instances subscribe to categories relevant to their role. A code review agent does not need regulatory compliance facts unless its Will indicates otherwise. SQS message filtering by domain category reduces noise.
- **Novelty**: The Regulator checks whether the claim is likely already known (based on the claim's provenance — if it originated from a bus, do not re-publish it). This prevents echo loops.
- **Bus selection**: PUBLIC and COMPANY claims publish to both the fleet and flock buses. CUSTOMER claims publish to the flock bus only.

**Infrastructure**

```
                    ┌─────────────────────────────┐
                    │     Fleet SNS Topic          │
                    │  (PUBLIC + COMPANY claims)   │
                    └──────┬──────────┬────────────┘
                           │          │
                    ┌──────▼───┐ ┌────▼──────┐
                    │ SQS      │ │ SQS       │  ... (every instance)
                    │ Instance │ │ Instance  │
                    │ A queue  │ │ B queue   │
                    └──────────┘ └───────────┘

   ┌────────────────────────────┐  ┌────────────────────────────┐
   │  Flock 1 SNS Topic        │  │  Flock 2 SNS Topic        │
   │  (PUBLIC+COMPANY+CUSTOMER) │  │  (PUBLIC+COMPANY+CUSTOMER) │
   └──────┬──────────┬─────────┘  └──────┬──────────┬─────────┘
          │          │                    │          │
   ┌──────▼───┐ ┌────▼──────┐     ┌──────▼───┐ ┌────▼──────┐
   │ SQS      │ │ SQS       │     │ SQS      │ │ SQS       │
   │ Inst A   │ │ Inst B    │     │ Inst C   │ │ Inst D    │
   │ (flock1) │ │ (flock1)  │     │ (flock2) │ │ (flock2)  │
   └──────────┘ └───────────┘     └──────────┘ └───────────┘
```

The provisioning workflow creates the SQS queue for each new instance and subscribes it to the fleet topic and the appropriate flock topic. Decommissioning deletes the queue and removes the subscription. For flocks with a single instance, the flock topic exists but has one subscriber. There is no overhead for single-agent engagements beyond the idle SNS topic.

```
Instance A                 Flock Bus              Instance B
(compliance)               (SNS/SQS)              (code review)
    │                          │                       │
    │  Proves: "Basel III      │                       │
    │  requires X for          │                       │
    │  trading systems"        │                       │
    │                          │                       │
    │  Regulator decides:      │                       │
    │  PRACTICE-VALIDATED,     │                       │
    │  CUSTOMER-flagged,       │                       │
    │  domain: regulatory      │                       │
    │                          │                       │
    │  publish ───────────────>│                       │
    │  (flock bus only —       │                       │
    │   CUSTOMER flag)         │                       │
    │                          │  SQS delivers to      │
    │                          │  Instance B queue      │
    │                          │  (subscribed to        │
    │                          │   domain: regulatory)  │
    │                          │──────────────────────>│
    │                          │                       │
    │                          │                       │ Regulator ingests
    │                          │                       │ Fact extraction
    │                          │                       │ pipeline processes
    │                          │                       │ Enters KG as
    │                          │                       │ RESEARCHED with
    │                          │                       │ confidence from
    │                          │                       │ A's trust score
    │                          │                       │
    │                          │                       │ Later: B uses
    │                          │                       │ claim in proof,
    │                          │                       │ promotes to
    │                          │                       │ SIMULATION-VALIDATED
    │                          │                       │ A's trust score
    │                          │                       │ increases +0.01
```

## Agent Registry

The Agent Registry is a standalone service running in the Thought Pattern AI control plane AWS account. It is the authoritative source of truth for what instances exist, where their Regulators are, what customer they belong to, and what capabilities they have.

The fleet ChatDev instance runs in the same control plane account, so registry queries are local — no cross-account API calls. Customer ChatDev instances query the registry through the control plane account's API, which filters responses by customer ID before returning results. A customer console never sees another customer's agents.

### Infrastructure

The registry is a lightweight service: a database, a REST API, and access controls. It runs in the control plane account alongside the fleet ChatDev instance and Thought Pattern AI's organizational management infrastructure.

| Component | Implementation | Notes |
|-----------|---------------|-------|
| Database | DynamoDB or Aurora Serverless | Low write volume, high read volume, must be highly available |
| API | API Gateway + Lambda or ECS service | RESTful, authenticated, filtered by caller identity |
| Access | IAM roles for fleet operations, API keys for customer consoles | No direct database access from outside the control plane account |

The registry must be highly available. If the registry is down, the fleet console is blind, customer consoles cannot route requests, and provisioning workflows cannot complete. It is the first service built and the last service decommissioned.

### Data Model

| Field | Type | Source | Purpose |
|-------|------|--------|---------|
| instance_id | UUIDv7 | `will.yml` | Primary key |
| instance_name | string | `will.yml` | Human-friendly display name |
| customer_id | UUIDv7 | Provisioning | Engagement association |
| flock_id | UUIDv7 | Provisioning | Flock membership for bus routing and console filtering |
| role | string | `will.yml` | Agent's defined function |
| capabilities | string[] | `will.yml` | Domain tags for routing |
| regulator_endpoint | URL | Provisioning | Communication address for the Regulator Adapter |
| health_status | enum | Health API (§43) | Current operational state (healthy, degraded, unhealthy, maintenance, offline) |
| flock_sns_topic_arn | ARN | Provisioning | Flock knowledge bus topic |
| fleet_sns_topic_arn | ARN | Control plane config | Fleet knowledge bus topic (same for all instances) |
| will_summary | string | `will.yml` | High-level scope description (not the full Will) |
| provisioned_at | timestamp | UUIDv7 | Extracted from the UUIDv7 timestamp component |
| decommissioned_at | timestamp | Teardown workflow | Null while active, set on decommission |

Active instances have `decommissioned_at = null`. Decommissioned instances are soft-deleted — retained in the registry for audit and billing purposes but excluded from all active queries. A retention policy governs permanent deletion.

### API

All endpoints require authentication. Fleet endpoints require Thought Pattern AI operations credentials. Customer endpoints require customer-scoped API keys that restrict responses to that customer's flock.

**Fleet Endpoints** (control plane access only):

| Method | Path | Purpose |
|--------|------|---------|
| GET | /fleet/instances | List all active instances (paginated, filterable by customer, flock, role, health status) |
| GET | /fleet/instances/{instance_id} | Full detail for one instance |
| GET | /fleet/flocks | List all active flocks with instance counts |
| GET | /fleet/flocks/{flock_id} | Flock detail with member instances |
| POST | /fleet/instances | Register a new instance (called by provisioning workflow) |
| PUT | /fleet/instances/{instance_id} | Update instance record (health status, endpoint changes) |
| DELETE | /fleet/instances/{instance_id} | Soft-delete (set decommissioned_at, called by teardown workflow) |
| GET | /fleet/health | Aggregated fleet health summary |

**Customer Endpoints** (customer-scoped access):

| Method | Path | Purpose |
|--------|------|---------|
| GET | /flock/instances | List active instances in the caller's flock |
| GET | /flock/instances/{instance_id} | Detail for one instance (must belong to caller's flock) |
| GET | /flock/status | Aggregate flock health (all agents operational, one degraded, etc.) |

Customer endpoints return a subset of fields. They do not expose Regulator endpoints, SNS topic ARNs, health API details, or Will summaries. Customers see: instance name, role, capabilities, and a simplified status indicator (active, working, researching, unavailable).

**Internal Endpoints** (called by workflows and ChatDev, not exposed externally):

| Method | Path | Purpose |
|--------|------|---------|
| GET | /internal/resolve?capability={tag}&flock_id={id} | Capability-based routing lookup — returns Regulator endpoint for the matching instance |
| GET | /internal/instances/{instance_id}/endpoint | Regulator endpoint lookup by instance ID |
| PUT | /internal/instances/{instance_id}/health | Health status update (called by health monitoring workflow) |

### Automated Lifecycle

The registry is never manually populated. Every provisioned agent is registered automatically as the final step of the provisioning workflow. Every decommissioned agent is deregistered as part of the teardown workflow.

**Provisioning** (writes to registry):
1. Provisioning workflow creates AWS account, deploys instance, generates UUIDv7, configures `will.yml`
2. Workflow creates SQS queues, subscribes to fleet and flock SNS topics
3. Workflow calls `POST /fleet/instances` with the instance record
4. Workflow calls the instance's health endpoint to verify operational status
5. Workflow calls `PUT /fleet/instances/{id}/health` with the verified health status
6. If any step fails, the instance is not registered and the failure is flagged for operations

**Teardown** (deletes from registry):
1. Teardown workflow purges CUSTOMER data from the instance
2. Workflow deletes SQS queues, removes SNS subscriptions
3. Workflow calls `DELETE /fleet/instances/{instance_id}` (soft-delete)
4. Workflow decommissions the AWS account
5. Customer receives confirmation of deletion

**Health Updates** (updates registry):
The fleet health monitoring workflow periodically polls each instance's health API (§43) and calls `PUT /internal/instances/{id}/health` with the current status. The registry reflects near-real-time health state. The fleet console reads health from the registry, not from individual instances.

### ChatDev Integration

The fleet ChatDev instance queries the registry to populate dashboards and resolve routing. ChatDev is a reader, never a writer.

**Dashboard population**: The fleet console calls `GET /fleet/instances` and `GET /fleet/flocks` to render the fleet view. The customer console calls `GET /flock/instances` to render the flock view.

**Message routing**: When ChatDev's orchestration engine needs to route a message to an instance, it calls `GET /internal/resolve?capability={tag}&flock_id={id}` to find the Regulator endpoint. The engine then sends the message through the Regulator Adapter to that endpoint.

**Health display**: ChatDev reads `health_status` from the registry for status indicators. It does not poll instance health endpoints directly — the health monitoring workflow does that and updates the registry.

## Operational Scopes

### Individual Agent Management

A single instance viewed through the console. The customer sees:

- Agent name, role, and status (active, idle, researching, maintenance)
- Current task summary (what the agent is working on, without internal details)
- Communication history (messages sent and received through the Regulator)
- Deliverables (work products the agent has produced)
- Request interface (send new work to the agent)

The customer does not see: the Knowledge Graph, proof chains, training state, Motivator queue, Actor/Regulator internals, or health metrics. Those are Thought Pattern AI's diagnostic tools.

When a customer sends a request through the console, it enters the Regulator through the adapter like any other external input. The Regulator evaluates it against the Will, enriches it, and routes it internally. The customer receives a clean response.

### Flock Management

All instances within a single customer engagement. The customer sees:

- Agent roster (all agents in their engagement with roles and status)
- Coordination topology (which agents communicate with which, defined in the engagement's YAML configuration)
- Cross-agent request routing (send a request and let the management layer route it to the appropriate agent based on capability matching)
- Aggregate status (overall engagement health — all agents operational, one degraded, etc.)
- Coordination history (when Agent A asked Agent B for input, what the result was)

Flock-level YAML configurations define the coordination patterns between a customer's agents. These can be hand-authored by Thought Pattern AI during engagement setup, or generated by a manager agent and reviewed by the human operator before execution.

#### Self-Organizing Workflows

Static workflow topologies are the starting point, not the end state. For complex or novel engagements, a manager agent designs the workflow dynamically.

The manager agent receives the objective and the available assets — which Consultant instances are in the flock, their capabilities, available tools, data sources, and the operational envelope defined by the engagement. The manager agent designs the workflow: which agents work on what, in what sequence, with what dependencies, communication patterns, and checkpoints.

The human operator on the loop sees the proposed workflow before execution. It renders as a YAML project plan — human readable, machine parseable, diffable, version controllable. The operator can revise it: reorder steps, add checkpoints, remove agents, adjust scope. The operator reviews what looks like a project plan, not a program. Once approved, the workflow executes through ChatDev's DAG engine like any other YAML topology.

**Manager Agent Model Strategy**

The manager agent runs on a frontier model (e.g., Claude, GPT). Workflow design is a low-frequency, high-complexity task — it happens once per engagement, not per request. The cost of a frontier model call for workflow design is negligible relative to the engagement value. The execution agents within the designed workflow run on the small model stack (Nemotron, Nova, gpt-oss) — high-frequency work at low cost.

As engagement data accumulates, the workflow designs become training data. The progression:

1. Frontier model designs all workflows
2. Frontier handles novel engagements, in-house models handle known patterns
3. In-house handles everything except edge cases

The accumulated workflow data — objectives mapped to successful agent topologies — becomes a proprietary dataset that competitors cannot replicate. Every engagement improves the system's ability to design the next engagement.

**Sales Flow Through the Manager Agent**

1. Client defines the objective through the customer console
2. Manager agent queries the Agent Registry for available instances and capabilities
3. Manager agent generates a YAML workflow
4. Client reviews the proposed workflow in the console (it looks like a project plan)
5. Client approves or requests changes
6. Agents execute; client monitors and handles escalations through the console

The client never needs to know how to organize an engagement. They describe what they want. The system designs how to do it.

Example flock topology:

```yaml
version: 0.4.0
vars:
  CUSTOMER_ID: ${CUSTOMER_ID}

graph:
  id: acme_compliance_flock
  description: Compliance analyst + code reviewer coordination
  start:
    - request_router
  end:
    - response_delivery

  nodes:
    - id: request_router
      type: tapestry
      config:
        instance: compliance_analyst
        regulator_endpoint: ${COMPLIANCE_REGULATOR_URL}

    - id: code_reviewer
      type: tapestry
      config:
        instance: code_review_agent
        regulator_endpoint: ${CODE_REVIEW_REGULATOR_URL}

    - id: response_delivery
      type: passthrough

  edges:
    - from: request_router
      to: code_reviewer
      condition:
        type: response_status
        config:
          match: compliance_flag
          fields:
            - affects_codebase: true

    - from: request_router
      to: response_delivery
      condition:
        type: response_status
        config:
          match: answer

    - from: code_reviewer
      to: response_delivery
```

### Fleet Management

All instances across all customers. Available only to Thought Pattern AI operations. The fleet console shows:

- All customer engagements with agent counts and status
- Health dashboard (aggregated metrics across all instances — rejection rates, response latency, training cycle status, resource utilization)
- Deployment management (provision new instances, configure Wills, assign to customer engagements)
- Maintenance operations (schedule training windows, roll out adapter updates, manage scaling)
- Incident investigation (deep-link into a specific instance's health API for diagnostic data — §43 endpoints)
- Cross-fleet analytics (anonymized performance metrics, failure pattern identification, capacity planning)

Fleet-level YAML configurations define operational workflows:

```yaml
version: 0.4.0
graph:
  id: fleet_health_check
  description: Daily health sweep across all instances
  start:
    - instance_iterator

  nodes:
    - id: instance_iterator
      type: python
      config:
        function: fleet.iterate_instances
        params:
          filter: active

    - id: health_checker
      type: python
      config:
        function: fleet.check_health
        params:
          endpoints:
            - /health
            - /ready
            - /metrics

    - id: alert_router
      type: python
      config:
        function: fleet.route_alerts
        params:
          thresholds:
            rejection_rate: 0.3
            response_latency_p95_ms: 5000

  edges:
    - from: instance_iterator
      to: health_checker
      config:
        mode: map

    - from: health_checker
      to: alert_router
      condition:
        type: keyword
        config:
          any:
            - DEGRADED
            - UNHEALTHY
```

## Two Deployments, One Codebase

The customer console and fleet console are separate deployments of the same ChatDev codebase with different configurations.

| Property | Customer Console | Fleet Console |
|----------|-----------------|---------------|
| Scope | Single customer's flock | All instances, all customers |
| Access | Customer personnel (engagement-specific RBAC) | Thought Pattern AI operations |
| Visibility | Agent status, communication, deliverables | Full health metrics, diagnostics, deployment |
| Instance access | Regulator adapter only | Regulator adapter + health API + admin endpoints |
| Data | Customer's own agents and interactions | Aggregated fleet metrics (no cross-customer data access) |
| Deployment | Per-customer or multi-tenant with strict isolation | Internal Thought Pattern AI infrastructure |
| YAML workflows | Flock coordination (hand-authored or manager-agent-generated) | Fleet operations (onboarding, monitoring, maintenance) |
| Workflow approval | Client reviews and approves before execution | Thought Pattern AI operations approves |

These are not feature flags within a single deployment. They are separate deployments with separate access controls, separate network boundaries, and separate data access. A customer deployment cannot reach fleet endpoints because those endpoints do not exist in the customer's network.

## ChatDev Modifications

The following changes to ChatDev are required to support Tapestry management.

### 1. Tapestry Node Type

A new node type alongside the existing agent, python, human, passthrough, subgraph, literal, and loop counter types. The Tapestry node wraps a Regulator endpoint and handles the four-response protocol (answer, reject, justify, IDK).

**Scope**: New node executor in `workflow/`, new configuration schema in `entity/configs/`.

**Complexity**: Low. ChatDev's node system is designed for extension. The executor makes HTTP calls to the Regulator endpoint and maps responses to edge conditions.

### 2. Response Condition Handlers

Four edge condition types specific to Tapestry nodes:

| Condition | Trigger | Behavior |
|-----------|---------|----------|
| `response_status: answer` | Regulator returned a result | Forward on this edge |
| `response_status: reject` | Regulator rejected the request | Route to fallback or surface rejection |
| `response_status: justify` | Regulator requests justification | Loop back to requester for explanation |
| `response_status: idk` | Regulator acknowledged but is researching | Park the flow; resume on callback |
| `response_status: compliance_flag` | Answer includes flagged compliance data | Route to specified handler |

**Scope**: New condition types in the edge condition registry.

**Complexity**: Low. The justify condition creates a two-node loop with a single-iteration termination. The IDK condition registers a pending callback and resumes on arrival. Both patterns are expressible within ChatDev's existing cyclic graph support (Tarjan detection, super node construction).

### 3. Callback Registration

When an instance returns IDK, the management layer must accept a callback later when the research completes. This requires:

- A callback registry mapping inquiry IDs to pending flows
- A webhook endpoint that instances call when research tasks resolve
- Flow resumption logic that picks up where the IDK response interrupted

**Scope**: New callback service alongside the workflow engine.

**Complexity**: Medium. ChatDev's execution model is request-response. The callback mechanism adds event-driven resumption. The inquiry tracking system (§11) on the Tapestry side already manages the "who asked and what to tell them" state. The management layer needs a corresponding registry to match callbacks to pending workflows.

### 4. Provenance Metadata on Messages

Inter-instance messages carry provenance: originating instance ID, data ownership flags, and trust context. The Regulator Adapter attaches this metadata on outbound messages and the receiving adapter presents it to the Regulator as part of the inbound request.

**Scope**: Message schema extension in the context passing system.

**Complexity**: Low. ChatDev already passes context between nodes. Adding structured metadata fields to the context payload is a schema change, not an architectural change.

### 5. RBAC and Deployment Isolation

Customer deployments see only their flock. Fleet deployments see everything. This requires:

- Authentication and authorization on the web console and API
- Instance filtering by customer ID
- Separate deployment configurations for customer-facing and fleet-facing consoles
- Network-level isolation (customer deployments cannot reach fleet endpoints)

**Scope**: Authentication middleware, instance filtering in the registry, deployment configuration templates.

**Complexity**: Medium. ChatDev 2.0 does not have built-in multi-tenant RBAC. The web console and API need authentication gates. The fleet console needs additional views and endpoints that do not exist in the customer deployment.

### 6. Fleet Operations Workflows

YAML workflow templates for standard Thought Pattern AI operations:

- **Onboarding**: Provision AWS account, deploy instance, generate UUIDv7, configure Will, create SQS queues, subscribe to fleet and flock SNS topics, register in Instance Registry, verify health
- **Health monitoring**: Periodic health checks across all instances, alert routing, escalation
- **Maintenance**: Schedule training windows, coordinate adapter rollouts, manage scaling events
- **Incident response**: Isolate degraded instance, run diagnostics, route to engineering
- **Engagement teardown**: Purge CUSTOMER data, delete SQS queues, remove SNS subscriptions, decommission instance, deregister from Instance Registry, confirm deletion

**Scope**: YAML files in `yaml_instance/` plus supporting Python functions in `functions/`.

**Complexity**: Low per workflow, medium in aggregate. Each workflow is straightforward. The collection covers the full operational lifecycle.

### 7. Customer Dashboard Views

The Vue 3 console needs customer-facing views that present agent status without exposing internals:

- Agent roster with role descriptions and status indicators
- Communication timeline (message history per agent)
- Deliverable listing with download/access links
- Request submission interface
- Flock coordination visualization (which agents are working together on what)

**Scope**: New Vue components in `frontend/`, API endpoints in the backend.

**Complexity**: Medium. The views themselves are straightforward. The challenge is presenting meaningful status information derived from the Regulator's responses without exposing internal state. "Working on your request" is appropriate. "Actor is on proof step 7 of 12 with 3 SEARCH gaps pending research resolution" is not.

### 8. Knowledge Bus Infrastructure

Fleet and flock knowledge buses implemented on AWS SNS/SQS. One SNS topic for the fleet (PUBLIC and COMPANY claims). One SNS topic per flock (PUBLIC, COMPANY, and CUSTOMER claims). One SQS queue per subscribing instance per topic.

This requires:

- Fleet SNS topic creation (one-time, fleet-level infrastructure)
- Flock SNS topic creation as part of the provisioning workflow
- SQS queue creation per instance as part of provisioning (subscribed to fleet topic + flock topic)
- SQS message filtering by domain category to reduce noise
- Publish logic in the Regulator Adapter (bus selection based on ownership flag)
- Subscribe/consume logic in the Regulator Adapter (ingest through fact extraction pipeline)
- Queue deletion and subscription removal as part of the teardown workflow
- Echo prevention (claims with bus provenance are not re-published)

**Scope**: AWS infrastructure provisioning in fleet/flock workflows, publish/subscribe logic in the Regulator Adapter, domain category configuration in the flock YAML.

**Complexity**: Low. This is standard SNS/SQS usage. The provisioning and teardown workflows create and destroy the queues and subscriptions. The Regulator Adapter publishes and consumes. AWS handles delivery, retry, dead-letter queues, and persistence. No custom messaging infrastructure is required.

## Integration with Existing Sections

### §41 User Interface

The customer-facing ChatDev console becomes the external runtime described in §41. The Regulator Decision Flow (§41 items 1-7) operates behind the Regulator Adapter. The Response Delivery (§41 items 8-11) surfaces through the console. The External Runtime (§41 items 12-14) is replaced by the ChatDev deployment.

§41's Bun-based application server concept is superseded. ChatDev provides the application server (Python backend + Vue 3 frontend). Channel adapters (Slack, Teams, email, Git) remain separate — they connect directly to the Regulator, not through the management console. The console manages agents. The channel adapters are how agents do their work within the customer's existing tools.

### §42 Communication Infrastructure

The email pipeline and channel adapters in §42 are independent of the management layer. They are direct connections between the customer's communication tools and individual Regulator endpoints. The management layer does not mediate day-to-day agent communication — it manages the agents themselves.

Inter-instance communication for flock coordination does flow through the management layer. The SNS/SQS infrastructure described in §42 for email can be reused for inter-instance messaging, but the management layer's orchestration engine handles routing decisions.

### §43 Health Monitoring API

The fleet console consumes the health API endpoints defined in §43. The health check workflows poll `/health`, `/ready`, and `/metrics` endpoints. The fleet dashboard aggregates these metrics. The escalation ladder (§43 items 8-9) is implemented as a fleet-level YAML workflow.

The customer console does not access health endpoints. Customer-visible status is derived from Regulator responses and presented as simple indicators (active, working, researching, unavailable).

### §57 Organizational

Per-organization isolation (§57 item 6) aligns with the flock concept — each customer engagement is a flock with its own coordination topology and data boundaries. The management layer enforces flock isolation at the routing level. The fleet console provides the organizational view across all flocks.

### §24 Trust Stratification

Inter-instance trust scoring extends the human trust scoring mechanism in §24 (items 9-12). The same KG entity schema that stores human trust scores stores instance trust scores, identified by UUIDv7. The same adjustment logic (±0.01 per validated fact) applies. The difference is the starting value: 0.6 for instances versus 0.3 for humans.

The knowledge buses depend on trust stratification being operational. Claims arriving through either bus need initial confidence weighted by the sender's trust score, which requires the trust score infrastructure from §24 to be in place.

## Dependencies

| Dependency | Status | Required For |
|------------|--------|-------------|
| Agent Registry | New service (this document) | Fleet console, customer console, message routing, provisioning — must be built first |
| Regulator external interface (§41 items 1-2) | Not started | Adapter can receive and respond to requests |
| Health Monitoring API (§43) | Not started | Fleet health dashboard, registry health updates |
| Communication Infrastructure (§42) | Blocked | Inter-instance messaging backbone |
| Trust Stratification (§24) | Partial (2/12) | Inter-instance trust score storage and adjustment |
| AWS SNS/SQS | Available | Knowledge buses (fleet and flock) |
| Control plane AWS account | Required | Hosts Agent Registry and fleet ChatDev instance |
| ChatDev 2.0 codebase | Available | Apache 2.0, github.com/OpenBMB/ChatDev |

The Agent Registry is the first service built. Without it, the fleet console has nothing to display, customer consoles cannot route requests, and provisioning workflows cannot complete. The Regulator Adapter can be developed against a mock Regulator endpoint before §41 is complete. The knowledge buses require AWS SNS/SQS access (available in each instance's AWS account). Fleet health monitoring requires §43 endpoints and writes health status back to the registry.

## Sequence: Customer Request Through the Management Layer

```
Customer                 Console              Adapter            Regulator
   │                        │                    │                   │
   │  "Review PR #347"      │                    │                   │
   │───────────────────────>│                    │                   │
   │                        │  route to code     │                   │
   │                        │  review instance   │                   │
   │                        │───────────────────>│                   │
   │                        │                    │  HTTP POST        │
   │                        │                    │  /request          │
   │                        │                    │──────────────────>│
   │                        │                    │                   │
   │                        │                    │                   │ Will eval
   │                        │                    │                   │ Accept
   │                        │                    │                   │ Engram miss
   │                        │                    │                   │ Route to Actor
   │                        │                    │                   │ Actor responds
   │                        │                    │                   │
   │                        │                    │  {status: answer, │
   │                        │                    │   body: "..."}    │
   │                        │                    │<──────────────────│
   │                        │  response          │                   │
   │                        │<───────────────────│                   │
   │  "PR #347 has 3        │                    │                   │
   │   issues: ..."         │                    │                   │
   │<───────────────────────│                    │                   │
```

## Sequence: Inter-Instance Coordination

```
Compliance          Console            Code Review         Console
Instance            (flock)            Instance            (flock)
   │                   │                   │                   │
   │  {status: answer,  │                   │                   │
   │   compliance_flag:  │                   │                   │
   │   affects_codebase} │                   │                   │
   │──────────────────>│                   │                   │
   │                   │                   │                   │
   │                   │  edge condition:   │                   │
   │                   │  compliance_flag   │                   │
   │                   │  route to code     │                   │
   │                   │  review instance   │                   │
   │                   │──────────────────>│                   │
   │                   │                   │                   │
   │                   │                   │  Will eval        │
   │                   │                   │  Accept            │
   │                   │                   │  {status: idk}    │
   │                   │                   │──────────────────>│
   │                   │                   │                   │
   │                   │  register pending  │                   │
   │                   │  callback          │                   │
   │                   │                   │                   │
   │                   │     ... time passes, research completes ...
   │                   │                   │                   │
   │                   │                   │  callback:        │
   │                   │                   │  {status: answer} │
   │                   │                   │──────────────────>│
   │                   │                   │                   │
   │                   │  resume flow,      │                   │
   │                   │  deliver to        │                   │
   │  result           │  compliance inst   │                   │
   │<──────────────────│                   │                   │
```

## Sequence: IDK with Callback

```
Customer             Console            Adapter            Regulator
   │                    │                   │                   │
   │  "What is the      │                   │                   │
   │   Basel III impact  │                   │                   │
   │   on our portfolio?"│                   │                   │
   │──────────────────>│                   │                   │
   │                    │──────────────────>│                   │
   │                    │                   │──────────────────>│
   │                    │                   │                   │
   │                    │                   │                   │ Will eval: Accept
   │                    │                   │                   │ Engram: miss
   │                    │                   │                   │ Actor: low confidence
   │                    │                   │                   │ Motivator: queue research
   │                    │                   │                   │
   │                    │                   │  {status: idk,    │
   │                    │                   │   inquiry_id: 42, │
   │                    │                   │   message: "I'm   │
   │                    │                   │   researching     │
   │                    │                   │   this now."}     │
   │                    │                   │<──────────────────│
   │                    │                   │                   │
   │                    │  park inquiry 42   │                   │
   │                    │<──────────────────│                   │
   │                    │                   │                   │
   │  "I'm researching  │                   │                   │
   │   this now."       │                   │                   │
   │<──────────────────│                   │                   │
   │                    │                   │                   │
   │           ... research completes internally ...            │
   │                    │                   │                   │
   │                    │  callback:         │                   │
   │                    │  inquiry_id: 42    │                   │
   │                    │  {status: answer,  │                   │
   │                    │   body: "Based on  │                   │
   │                    │   my research..."} │                   │
   │                    │<──────────────────│ ──────────────────│
   │                    │                   │                   │
   │  "Based on my      │                   │                   │
   │   research..."     │                   │                   │
   │<──────────────────│                   │                   │
```

## Sequence: Self-Organizing Workflow

```
Client              Console         Manager Agent       Agent Registry
  │                    │                 │                    │
  │ "Perform gap       │                 │                    │
  │  assessment on     │                 │                    │
  │  our IAM policies" │                 │                    │
  │───────────────────>│                 │                    │
  │                    │                 │                    │
  │                    │  objective +     │                    │
  │                    │  engagement      │                    │
  │                    │  context         │                    │
  │                    │────────────────>│                    │
  │                    │                 │                    │
  │                    │                 │  GET /flock/       │
  │                    │                 │  instances         │
  │                    │                 │───────────────────>│
  │                    │                 │                    │
  │                    │                 │  [compliance_analyst│
  │                    │                 │   code_reviewer,   │
  │                    │                 │   research_agent]  │
  │                    │                 │<───────────────────│
  │                    │                 │                    │
  │                    │                 │  designs workflow: │
  │                    │                 │  1. research_agent │
  │                    │                 │     gathers IAM    │
  │                    │                 │     policies       │
  │                    │                 │  2. compliance     │
  │                    │                 │     evaluates gaps │
  │                    │                 │  3. code_reviewer  │
  │                    │                 │     checks IaC     │
  │                    │                 │  4. compliance     │
  │                    │                 │     produces report│
  │                    │                 │                    │
  │                    │  YAML workflow   │                    │
  │                    │<────────────────│                    │
  │                    │                 │                    │
  │  "Here's the       │                 │                    │
  │   proposed plan:   │                 │                    │
  │   [rendered YAML]  │                 │                    │
  │   Approve?"        │                 │                    │
  │<───────────────────│                 │                    │
  │                    │                 │                    │
  │  "Approved"        │                 │                    │
  │───────────────────>│                 │                    │
  │                    │                 │                    │
  │                    │  execute YAML    │                    │
  │                    │  through DAG     │                    │
  │                    │  engine          │                    │
  │                    │  (agents work)   │                    │
  │                    │                 │                    │
  │  status updates,   │                 │                    │
  │  deliverables      │                 │                    │
  │<───────────────────│                 │                    │
```

## Supply Chain Note

OpenBMB is Tsinghua University's Open Lab for Big Model Base. ChatDev is Apache 2.0 licensed with no training output restrictions. The license permits use, modification, and distribution for commercial purposes.

The management layer does not process customer data through ChatDev's LLM orchestration. ChatDev's role is workflow execution and UI — routing messages, displaying status, running operational scripts. Customer data flows through the Regulator Adapter to and from Tapestry instances. ChatDev sees message metadata (status codes, routing information, timestamps) but the Regulator Adapter, not ChatDev, handles message content.

The Tapestry node type and Regulator Adapter are Thought Pattern AI code. ChatDev provides the surrounding infrastructure. The boundary between trusted (Thought Pattern AI) and external (ChatDev) code is the adapter interface.
