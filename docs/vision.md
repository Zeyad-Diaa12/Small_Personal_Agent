# SPA — Vision & Project Brief

> Canonical project brief. Changes to the vision should be deliberate and reviewed;
> technical decisions do **not** go here — they go in [decisions/](decisions/).

## 1. Project overview

Small Personal Agent (SPA) is an open-source project aimed at developing a lightweight,
intelligent, and autonomous personal AI agent powered by a specialized Small Language Model (SLM).

SPA is designed to operate locally on users' devices, understand natural language instructions,
reason about tasks, make decisions, and execute actions through various interaction mechanisms,
including computer use, tool calling, external service integrations, and the Model Context
Protocol (MCP).

Unlike traditional AI assistants that primarily generate textual responses, SPA aims to serve as
a general-purpose personal agent capable of actively interacting with digital environments and
external systems to accomplish user-defined objectives.

SPA will also have a distinctive visual identity through a lightweight, interactive, animated
desktop character that represents the agent's presence, activities, and current execution state.

## 2. Core vision

Make powerful personal AI agents accessible to everyone, regardless of their hardware
capabilities or access to expensive cloud-based AI services.

SPA should achieve a strong balance between **intelligence, autonomy, reliability, privacy,
extensibility, computational efficiency, and user experience**.

The agent should not be limited to a predefined set of capabilities. Instead, it should
dynamically discover, understand, and utilize available tools and services to accomplish a wide
range of tasks.

The user experience should feel like interacting with a small intelligent companion living on
the user's computer rather than another conventional chatbot application.

### Positioning (2026-12-06)

> **Small model. Big capabilities. Your intelligence.**

SPA is a **local-first, model-independent personal intelligence layer for the user's own
computer**. It should feel like part of the computer, not another app to open. It does not
compete on who has the largest general model. It competes on delivering the most useful,
dependable and personal help on the user's own device, with the least computing power.

Its work follows three verbs, always with the user's permission:

- **Observe:** understand what the user is doing and what is on screen, when they allow it,
  with the cheapest signal that works.
- **Learn:** turn what the user shows, asks and approves into reusable skills and memory that
  belong to the user.
- **Act:** carry out tasks in files, apps, the browser and connected tools, check the result,
  and make it undoable wherever possible.

Four things set SPA apart. Everything else (MCP, tool calling, chat memory) is necessary but no
longer a reason to choose an agent:

1. **A harness built for small models.** Structure, constrained output, deterministic steps and
   verification let a small model do what usually needs a large one.
2. **A companion that is the control center.** The character shows the agent's real state and is
   where the user drops work, approves actions and sees what is running.
3. **Execution the user can check and undo.** The model is never the final judge of its own
   success; actions are checked, logged and reversible where the platform allows.
4. **Intelligence the user owns.** Memory, skills and preferences stay on the device, survive a
   model change, and can be exported.

The reasoning behind this, and how each idea maps to what exists, is in
[research/positioning.md](research/positioning.md).

## 3. Intended capabilities

### Reasoning and autonomous execution
- Understand natural language instructions and user intentions.
- Reason about problems and identify appropriate solutions.
- Decompose complex objectives into manageable tasks.
- Plan, execute, monitor, and verify actions.
- Recover from failures and adapt to unexpected situations.
- Determine when additional information or user clarification is required.
- Select the most appropriate interaction mechanism for each task.

### Computer use
- Perceive and understand the computer environment.
- Interact with desktop applications and graphical user interfaces.
- Manage files, folders, and documents.
- Navigate web browsers and online platforms.
- Interact with operating system functionalities.
- Execute workflows across multiple applications.

### Tool use and function calling
- Discover and understand available tools and their capabilities.
- Select appropriate tools based on user objectives and environmental context.
- Generate accurate and structured tool calls.
- Execute individual tools or coordinate multiple tools within complex workflows.
- Interpret tool responses and determine subsequent actions.
- Handle tool failures and dynamically adapt execution strategies.
- Extend capabilities through newly introduced tools without fundamental changes to the agent.

### Model Context Protocol (MCP)
- Connect to and interact with MCP-compatible servers.
- Dynamically discover available tools, resources, and prompts.
- Understand tool descriptions, input requirements, and returned results.
- Integrate with external applications, databases, APIs, platforms, and services.
- Coordinate workflows involving multiple MCP servers and local capabilities.
- Expand functional capabilities through the broader MCP ecosystem.

### Memory and adaptability
- Maintain relevant context across interactions.
- Learn from previous experiences and execution outcomes.
- Recognize recurring tasks and reusable workflows.
- Adapt to user preferences and working environments.
- Improve execution efficiency through accumulated experience.

## 4. Interactive desktop companion

A lightweight, interactive desktop interface represented by a small animated character that
exists directly within the user's desktop environment — the visual embodiment of the agent,
giving it a recognizable personality and making interactions engaging, intuitive and expressive.

Initial visual inspiration: a small pixel-art human character, like a retro video-game companion.
The design direction is now decided: an original 48×48 pixel-art character drawn at ×2 or ×3
and driven only by real events ([ADR-0021](decisions/0021-character-design-direction.md),
[ADR-0023](decisions/0023-companion-sprite-size.md)).

### Dynamic character behavior
Appearance, animations, expressions, accessories and surrounding icons change according to the
agent's current activity and execution state. Illustrative (not final) examples:

| State | Possible depiction |
|-------|--------------------|
| Idle | Relaxing, blinking, subtle idle animations |
| Listening | Paying attention to the user's instructions |
| Thinking | Thoughtful expression or thinking animation |
| Planning | Holding a notebook or preparing a checklist |
| Searching | Using a magnifying glass |
| Computer use | Interacting with a miniature computer or keyboard |
| Tool calling | Using animated tools or showing tool icons |
| MCP interaction | Connection / communication animations |
| File management | Carrying or organizing documents and folders |
| Processing | Activity-specific working animation |
| Waiting | Waiting or resting animation |
| Requesting approval | Attracting the user's attention |
| Error recovery | Confusion, or attempting to resolve a problem |
| Task completion | Celebrating / success animation |
| Sleeping | Resting when inactive for an extended period |

### Interactive user experience
Users should potentially be able to:
- Click the character to initiate an interaction.
- Submit natural language instructions through a compact interface.
- Monitor the agent's current activity.
- Inspect ongoing tasks and execution progress.
- View task results and relevant notifications.
- Approve, reject, pause, resume, or cancel actions.
- Reposition, minimize, or hide the character.
- Customize the character's appearance and behavior.

The interface must remain minimal, responsive, resource-efficient, and unobtrusive.
**Animations and indicators must reflect actual agent events and execution states**, not
decorative or simulated activity.

## 5. Privacy and security
- Prioritize local inference and data processing.
- Maintain user control over permissions and sensitive operations.
- Protect personal information and confidential data.
- Validate actions before executing sensitive or destructive operations.
- Ensure transparency and traceability of agent activities.
- Let users understand and control which external tools and services the agent can access.
- Maintain clear distinctions between locally processed information and information transmitted
  to external services.

## 6. Research and engineering objectives
SPA combines AI research, machine learning, agentic systems, human-computer interaction, and
software engineering. It investigates how small language models can be specialized to achieve
capabilities traditionally associated with much larger models, particularly:

- Agentic reasoning and decision-making.
- Tool selection and function calling.
- MCP integration and dynamic capability discovery.
- Computer-use intelligence and environmental perception.
- Multi-step task planning and execution.
- Model specialization, fine-tuning, and knowledge distillation.
- Context management and information efficiency.
- Resource-efficient local inference.
- Memory and experience-based learning.
- Error detection, recovery, and self-correction.
- Secure and reliable autonomous execution.
- Interactive and expressive human-agent communication.
- Real-time representation of agent activities through visual feedback.

Also: how external tools, structured information, environmental feedback and execution
mechanisms can **compensate for the inherent limitations of small models**.

A comprehensive **evaluation framework** should eventually assess intelligence, task completion,
tool-calling accuracy, generalization, reliability, resource consumption, execution efficiency,
safety, and user experience.

## 7. Long-term vision
A general-purpose, extensible personal AI agent **ecosystem** — not a single-purpose app,
chatbot, or computer-use assistant. Users accomplish tasks through natural language whether
they require computer interaction, external tools, information access, service communication,
or complex multi-environment workflows. The companion gives SPA a recognizable identity and
makes its presence, capabilities and activities understandable.

SPA aims to make autonomous AI agents more accessible, affordable, private, and independent of
centralized AI infrastructure.

Potential long-term deliverables:
- Specialized small language model weights.
- An extensible agent execution runtime.
- A tool integration ecosystem.
- MCP compatibility.
- Computer-use capabilities.
- Model training and specialization pipelines.
- Evaluation frameworks and benchmarks.
- Developer interfaces and extension mechanisms.
- An interactive animated desktop companion.
- User-facing applications and customization capabilities.

## 8. Current stage
*(Updated 2026-12-14.)* SPA runs as a Windows developer preview (version 0.4.0). The agent core,
the companion, local inference, files, web research, app windows, the browser, MCP servers,
skills, memory, approvals, the audit log and optional cloud models are built. Since 0.2.0 the
harness checks each step and classifies failures (ADR-0046), learns from finished tasks behind a
gate and drafts skills only the user approves (ADR-0047, ADR-0048), takes attachments
(ADR-0049), lets the user tune approvals per tool (ADR-0051), updates in the app (ADR-0052),
gives the model fewer limits where code can check its work (ADR-0053, ADR-0055), and lets the
loaded model route requests and check its own outcome (ADR-0054). The languages, runtimes, frameworks
and policies behind them are recorded in [decisions/](decisions/). The final base model is still
open ([open-questions.md](decisions/open-questions.md), Q-002).

The next stage is decided in ADR-0056 to ADR-0061: code-made, per-step thinking for small models
(ADR-0056), a closed gap for copies planted by outside text and a record of who started each
task (ADR-0057), the model unloaded when idle with one arbiter for it (ADR-0058), the companion
as a control center with a Summon hotkey (ADR-0059), proactive watches with an inbox and a
firewall for what they may do (ADR-0060), and, proposed, approved local routines (ADR-0061). The
order and the remaining phases are in [roadmap.md](roadmap.md).
