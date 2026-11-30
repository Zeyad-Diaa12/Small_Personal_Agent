# Capability map

A **conceptual** decomposition of SPA used to organize research, experiments and discussion.
This is *not* an architecture, module layout, or directory structure — those are decided via
ADRs. Areas will be merged, split or renamed as we learn.

| Area | Concern | Key open questions |
|------|---------|--------------------|
| **Model** | The specialized SLM: base model, size, fine-tuning, distillation | Which base? How small can it be while staying reliable? |
| **Inference** | Running the model locally, efficiently | Which runtime, quantization, hardware tiers? |
| **Agent core** | Reasoning, planning, execution loop, verification, recovery, clarification | Loop design? How much structure vs. model freedom? |
| **Tools** | Tool discovery, selection, structured calls, result interpretation | Tool schema? How to scale to many tools with a small context? |
| **MCP** | MCP client, server discovery, multi-server coordination | Transport support? Trust model for servers? |
| **Computer use** | Perceiving and acting on the desktop, files, browser, OS | Screenshots vs. accessibility APIs vs. OS APIs? |
| **Memory** | Context management, long-term memory, experience reuse | What to store, where, how to retrieve, how to forget? |
| **Safety & control** | Permissions, approval gates, sandboxing, audit trail, injection resistance | Policy model? What counts as "sensitive"? |
| **Agent events** | The stream of real execution states that other parts observe | Event vocabulary and contract? |
| **Companion** | Animated desktop character, compact interaction UI | Rendering/animation tech? Character design? |
| **Evaluation** | Benchmarks for capability, reliability, resources, safety, UX | Which existing benchmarks? What must we build? |
| **Extensibility** | Plugin/extension mechanism, developer interfaces | Extension boundary and API stability? |

**Design intent (not a decision):** keep *intelligence* (model, inference, agent core) loosely
coupled from *presence* (companion), communicating through the agent-event contract, so either
side can evolve or be replaced independently.
