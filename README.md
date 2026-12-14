# COMSOL Agent

新架构的 COMSOL 生成式仿真智能体。

AI-powered code agent for automated COMSOL Multiphysics simulation workflows.

## Overview

COMSOL Agent is an interactive CLI tool that enables engineers and researchers to create, modify, and run COMSOL Multiphysics simulations using natural language. It combines LLM-powered code generation with direct COMSOL API integration.

### Key Features (MVP)

- 🗣️ **Natural Language Interface** — Describe your simulation in plain language
- 🔧 **COMSOL Integration** — Automatically loads, modifies, solves, and evaluates COMSOL models via MPh
- 🛠️ **Tool-based Architecture** — Agent uses specialized tools for each COMSOL operation
- 💬 **Conversational Memory** — Maintains context across multiple turns
- 🎨 **Rich Terminal UI** — Codex-like interface with syntax highlighting and status indicators
- 🖥️ **Local Showcase UI** — FastAPI/SSE dashboard for recorded demos and live Agent runs

### Roadmap

- **Phase 2**: Self-healing (auto-debug and repair), Long-term memory, Context compression
- **Phase 3**: RAG (COMSOL API docs), Parameter sweeps, Skills system
- **Phase 4**: Local model support, Web UI, Production packaging

Current development status and the next engineering plan are recorded in
[`docs/development_progress_roadmap.md`](docs/development_progress_roadmap.md).

### V2 architecture and development

V2 is being developed as a domain-neutral agent kernel with versioned contracts,
dynamic extensions, multi-level memory and RAG, controlled COMSOL execution,
bounded repair loops, and independently testable domain plugins.

- Start with the [V2 documentation map](docs/v2/README.md).
- Read the [architecture](docs/v2/ARCHITECTURE.md) and
  [test and acceptance requirements](docs/v2/TEST_AND_ACCEPTANCE.md) before implementation.
- Follow the milestone order in the [V2 roadmap](docs/v2/ROADMAP.md).
- Use the copy-ready commands in the [Codex `/goal` playbook](docs/v2/GOAL_PLAYBOOK.md)
  when starting a new development conversation.
- Record cross-cutting or difficult-to-reverse decisions as
  [architecture decision records](docs/v2/adr/README.md).
- Check the current [M9 acceptance report](docs/v2/M9_ACCEPTANCE_REPORT.md) before treating
  V2 as release-ready; it lists fresh evidence and any unpassed runtime gates.

## Installation

### Prerequisites

1. **Python 3.11+**
2. **COMSOL Multiphysics 5.6–6.3** installed and licensed
3. **LLM API key** (OpenAI or Anthropic)

### Install

```bash
pip install -e .
```

### Configure

Set your API key:

```bash
export OPENAI_API_KEY='sk-...'
# or
export ANTHROPIC_API_KEY='sk-ant-...'
```

Optional: Create `~/.comsol_agent/config.yaml`:

```yaml
llm:
  provider: openai
  model: gpt-4o

comsol:
  version: "6.2"
```

## Usage

```bash
# Start interactive REPL
comsol-agent

# With custom model
comsol-agent --provider openai --model gpt-4o

# Show help inside the REPL
> /help

# Runtime checks
> /doctor
> /doctor --deep

# Inspect saved sessions and artifacts inside the REPL
> /templates
> /templates search heat thermal
> /templates show thermal_heat_transfer_seed
> /templates validate thermal_heat_transfer_seed
> /templates run thermal_heat_transfer_seed create template_smoke_model
> /templates export thermal_heat_transfer_seed runtime_smoke/templates/thermal_heat_transfer_seed.java
> /templates save custom_thermal thermal runtime_smoke/templates/custom_thermal.java
> /sessions
> /sessions show session_20260608_194443_628426
> /sessions show session_20260608_194443_628426 50
> /archive export runtime_smoke/archive_exports/latest.json 100 timelines
> /archive cleanup 100
> /artifacts
> /artifacts report agent_sweep_smoke mean T max html
```

### Web showcase

The repository includes a local presentation UI with three modes:

- **Case replay** uses the existing strict 12-roller COMSOL artifacts under
  `runtime_smoke/` and completes deterministically for screen recording.
- **Live run** sends the requirement to the same `AgentLoop` used by the CLI and
  streams tool calls, results, generated code, images, and audit artifacts over SSE.
  Cylindrical-roller bearing requests are routed through the strict parameter contract:
  Chinese/English dimensions, roller count, pitch/raceway/cage radii, pocket clearance,
  angular phase, radial load magnitude, and ±X/±Y direction are resolved before code
  generation. Coupled raceway/cage radii are derived when appropriate, impossible geometry
  is rejected before COMSOL, and generation/solve failures are returned with checkpoints
  and structured error details instead of silently replaying a fixture.
- **V2 strict run** uses the typed Intake, memory context, policy-checked Planner,
  pinned Registry, Agent Kernel, COMSOL Runtime, and strict Auditors. The UI keeps
  A/static validation, B/model build, C/solve, and D/physical audit as independent
  evidence gates and exposes safe-point pause, resume, cancellation, multi-turn
  parameter updates, structured failures, repair history, budgets, and hashed downloads.

Use `POST /api/strict-bearing/preview` to inspect the resolved strict parameters without
starting code generation or COMSOL. Set `COMSOL_AGENT_WEB_STRICT_DRY_RUN=1` to exercise the
same live Web route without launching either external stage.

```bash
pip install -e '.[web]'
comsol-agent-web
```

Open <http://127.0.0.1:7860>. Set `COMSOL_AGENT_WEB_DEMO_DELAY=0` for an
instant replay, or `COMSOL_AGENT_WEB_AUTOSTART_COMSOL=0` when demonstrating a
live LLM conversation without starting COMSOL automatically.

The existing `comsol-agent` command remains unchanged. The V2 CLI uses the same event
contract and evidence projection as Web:

```bash
comsol-agent-v2 "<complete cylindrical-roller bearing requirement>"
comsol-agent-v2 --plan-only "<requirement>"
```

V2 API details and the opt-in real COMSOL gate are documented in
[`docs/v2/WEB_CLI_OBSERVABILITY.md`](docs/v2/WEB_CLI_OBSERVABILITY.md).

### Example Session

```
> Load the heat_sink.mph model and tell me about it

🤖 Let me load that model for you...

  ↳ comsol_load_model(filepath='heat_sink.mph')
  ✅ Model loaded: heat_sink

  This model contains:
  - Geometry: heat_sink_geom (aluminum heat sink)
  - Physics: Heat Transfer in Solids
  - Study: Stationary thermal analysis
  - Parameters: power=10[W], T_ambient=25[degC]

> Change the power to 50W and solve

🤖 Updating parameter and running the study...

  ↳ comsol_set_parameter(model_name='heat_sink', parameter_name='power', value='50[W]')
  ↳ comsol_solve(model_name='heat_sink')
  ✅ Solved in 2.1s

  Maximum temperature: 87.3°C (was 42.1°C at 10W)
  Temperature distribution is within safe operating range.
```

## Architecture

```
User Input → [CLI/REPL] → Agent Loop → LLM → Tool Calls → COMSOL (MPh)
                ↑              ↓                          ↓
                └── Rich Output ←── Response ←── Results ─┘
```

## Project Structure

```
comsol_agent/
├── cli/           # CLI interface (REPL, rendering, config)
├── agent/         # Agent loop, prompt, tool registry
├── tools/         # Tool implementations (COMSOL, file, shell)
│   └── comsol/    # COMSOL-specific tools (MPh integration)
├── llm/           # LLM provider abstraction (OpenAI, Anthropic)
├── memory/        # Memory system (Phase 2)
├── repair/        # Self-healing system (Phase 2)
├── simulation/    # Domain knowledge, templates, RAG
└── utils/         # Token counting, logging, sandbox
```

## License

MIT
