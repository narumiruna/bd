# Built-in models in pi-ai 1.12.0

The [AI library](ai.md) uses this offline snapshot. Select a count to see the model IDs, names, APIs and limits in the generated catalog. Each provider and operation has its own IDs. A model can appear in more than one list.

| Provider | Chat | Image | Classifier | APIs |
| --- | ---: | ---: | ---: | --- |
| `amazon-bedrock` | [209](../pkg/ai/catalog.blood#L156-L364) | 0 | 0 | `bedrock-converse-stream` |
| `ant-ling` | [5](../pkg/ai/catalog.blood#L367-L371) | 0 | 0 | `openai-completions` |
| `anthropic` | [18](../pkg/ai/catalog.blood#L374-L391) | 0 | 0 | `anthropic-messages` |
| `azure` | [40](../pkg/ai/catalog.blood#L394-L433) | 0 | 0 | `azure-openai-responses`, `openai-completions` |
| `baseten` | [16](../pkg/ai/catalog.blood#L436-L451) | 0 | [5](../pkg/ai/catalog.blood#L454-L458) | `openai-completions`, `typesafe-system-one` |
| `cerebras` | [3](../pkg/ai/catalog.blood#L461-L463) | 0 | 0 | `openai-completions` |
| `cloudflare-ai-gateway` | [52](../pkg/ai/catalog.blood#L466-L517) | 0 | 0 | `anthropic-messages`, `openai-completions`, `openai-responses` |
| `cloudflare-workers-ai` | [14](../pkg/ai/catalog.blood#L520-L533) | 0 | [6](../pkg/ai/catalog.blood#L536-L541) | `openai-completions`, `cloudflare-workers-ai-system-one` |
| `deepseek` | [2](../pkg/ai/catalog.blood#L544-L545) | 0 | 0 | `openai-completions` |
| `fireworks` | [75](../pkg/ai/catalog.blood#L548-L622) | 0 | 0 | `anthropic-messages`, `openai-completions` |
| `github-copilot` | [32](../pkg/ai/catalog.blood#L625-L656) | 0 | [2](../pkg/ai/catalog.blood#L659-L660) | `anthropic-messages`, `openai-completions`, `openai-responses`, `openai-decisions`, `typesafe-system-one` |
| `google` | [25](../pkg/ai/catalog.blood#L663-L687) | 0 | 0 | `google-generative-ai` |
| `google-ai-ultra` | [5](../pkg/ai/catalog.blood#L690-L694) | 0 | 0 | `google-interactions` |
| `google-vertex` | [14](../pkg/ai/catalog.blood#L697-L710) | 0 | 0 | `google-vertex` |
| `groq` | [4](../pkg/ai/catalog.blood#L713-L716) | 0 | 0 | `openai-completions` |
| `huggingface` | [95](../pkg/ai/catalog.blood#L719-L813) | 0 | 0 | `openai-completions` |
| `kimi-coding` | [7](../pkg/ai/catalog.blood#L816-L822) | 0 | 0 | `openai-completions` |
| `meta` | [6](../pkg/ai/catalog.blood#L825-L830) | 0 | 0 | `openai-responses` |
| `minimax` | [7](../pkg/ai/catalog.blood#L833-L839) | 0 | 0 | `anthropic-messages` |
| `minimax-cn` | [7](../pkg/ai/catalog.blood#L842-L848) | 0 | 0 | `anthropic-messages` |
| `mistral` | [24](../pkg/ai/catalog.blood#L851-L874) | 0 | 0 | `mistral-conversations` |
| `moonshotai` | [6](../pkg/ai/catalog.blood#L877-L882) | 0 | 0 | `openai-completions` |
| `moonshotai-cn` | [6](../pkg/ai/catalog.blood#L885-L890) | 0 | 0 | `openai-completions` |
| `nvidia` | [13](../pkg/ai/catalog.blood#L893-L905) | 0 | 0 | `openai-completions` |
| `openai` | [39](../pkg/ai/catalog.blood#L908-L946) | 0 | [1](../pkg/ai/catalog.blood#L949-L949) | `openai-responses`, `openai-decisions` |
| `openai-codex` | [11](../pkg/ai/catalog.blood#L952-L962) | 0 | 0 | `openai-codex-responses` |
| `opencode` | [95](../pkg/ai/catalog.blood#L965-L1059) | 0 | [7](../pkg/ai/catalog.blood#L1062-L1068) | `anthropic-messages`, `google-generative-ai`, `openai-completions`, `openai-responses`, `typesafe-system-one` |
| `opencode-go` | [34](../pkg/ai/catalog.blood#L1071-L1104) | 0 | [5](../pkg/ai/catalog.blood#L1107-L1111) | `anthropic-messages`, `google-generative-ai`, `openai-completions`, `openai-responses`, `typesafe-system-one` |
| `openrouter` | [435](../pkg/ai/catalog.blood#L1114-L1548) | [81](../pkg/ai/catalog.blood#L1551-L1631) | [57](../pkg/ai/catalog.blood#L1634-L1690) | `anthropic-messages`, `openai-completions`, `openrouter-chat-images`, `openrouter-images`, `typesafe-system-one` |
| `qwen-token-plan` | [21](../pkg/ai/catalog.blood#L1693-L1713) | 0 | 0 | `openai-completions` |
| `qwen-token-plan-cn` | [21](../pkg/ai/catalog.blood#L1716-L1736) | 0 | 0 | `openai-completions` |
| `qwen-token-plan-individual` | [13](../pkg/ai/catalog.blood#L1739-L1751) | 0 | 0 | `openai-completions` |
| `qwen-token-plan-individual-cn` | [13](../pkg/ai/catalog.blood#L1754-L1766) | 0 | 0 | `openai-completions` |
| `radius` | [43](../pkg/ai/catalog.blood#L1769-L1811) | [11](../pkg/ai/catalog.blood#L1814-L1824) | [8](../pkg/ai/catalog.blood#L1827-L1834) | `pi-messages`, `pi-image`, `pi-decision` |
| `together` | [22](../pkg/ai/catalog.blood#L1837-L1858) | 0 | 0 | `openai-completions` |
| `typesafe` | 0 | 0 | [1](../pkg/ai/catalog.blood#L1861-L1861) | `typesafe-system-one` |
| `vercel-ai-gateway` | [313](../pkg/ai/catalog.blood#L1864-L2176) | 0 | [30](../pkg/ai/catalog.blood#L2179-L2208) | `anthropic-messages`, `typesafe-system-one` |
| `xai` | [4](../pkg/ai/catalog.blood#L2211-L2214) | 0 | 0 | `openai-responses` |
| `xiaomi` | [3](../pkg/ai/catalog.blood#L2217-L2219) | 0 | 0 | `openai-completions` |
| `xiaomi-token-plan-ams` | [3](../pkg/ai/catalog.blood#L2222-L2224) | 0 | 0 | `openai-completions` |
| `xiaomi-token-plan-cn` | [3](../pkg/ai/catalog.blood#L2227-L2229) | 0 | 0 | `openai-completions` |
| `xiaomi-token-plan-sgp` | [3](../pkg/ai/catalog.blood#L2232-L2234) | 0 | 0 | `openai-completions` |
| `zai` | [3](../pkg/ai/catalog.blood#L2237-L2239) | 0 | 0 | `openai-completions` |
| `zai-coding-cn` | [3](../pkg/ai/catalog.blood#L2242-L2244) | 0 | 0 | `openai-completions` |
| **44 providers** | **1767** | **92** | **122** | |

## Reasoning levels

Counts cover reasoning-capable chat rows only. The first column of counts uses `getSupportedThinkingLevels` from pi-ai. The second uses `Model.efforts` in bd. Each selectable level changes the request relative to the provider default (`.None`) and the other levels. These counts do not verify account access or server behavior.

| Level | pi-ai | bd |
| --- | ---: | ---: |
| `off` | 991 | 768 |
| `minimal` | 852 | 574 |
| `low` | 1448 | 1379 |
| `medium` | 1246 | 1177 |
| `high` | 1543 | 1484 |
| `xhigh` | 626 | 626 |
| `max` | 645 | 643 |

- bd omits aliases such as `minimal` mapped to `low` on Codex, adaptive Claude and Bedrock GPT. A switch without an effort control offers `high` for enabled and `off` only where the adapter can send it.
- Radius, Bedrock Claude and GPT, and some Completions models cannot distinguish `off` from an omitted field. Bedrock families without a known effort field have no choices.
- Gemini 2.5 Pro requires a nonzero thinking budget. Models that use only a dynamic budget do not offer fixed levels.
- For budget-based Anthropic Messages, bd reserves answer space and scales lower budgets on small models. It keeps a separate 32,768-token `xhigh` budget on Vercel AI Gateway models that advertise `xhigh`; pi-ai uses the `high` budget there.
