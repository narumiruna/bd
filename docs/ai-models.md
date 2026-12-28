# Built-in models in pi-ai 1.12.0

The [AI library](ai.md) uses this offline snapshot. Select a count to see the model IDs, names, APIs and limits in the generated catalog. Each provider and operation has its own IDs. A model can appear in more than one list.

| Provider | Chat | Image | Classifier | APIs |
| --- | ---: | ---: | ---: | --- |
| `amazon-bedrock` | [209](../pkg/ai/catalog.blood#L154-L362) | 0 | 0 | `bedrock-converse-stream` |
| `ant-ling` | [5](../pkg/ai/catalog.blood#L365-L369) | 0 | 0 | `openai-completions` |
| `anthropic` | [18](../pkg/ai/catalog.blood#L372-L389) | 0 | 0 | `anthropic-messages` |
| `azure` | [40](../pkg/ai/catalog.blood#L392-L431) | 0 | 0 | `azure-openai-responses`, `openai-completions` |
| `baseten` | [16](../pkg/ai/catalog.blood#L434-L449) | 0 | [5](../pkg/ai/catalog.blood#L452-L456) | `openai-completions`, `typesafe-system-one` |
| `cerebras` | [3](../pkg/ai/catalog.blood#L459-L461) | 0 | 0 | `openai-completions` |
| `cloudflare-ai-gateway` | [52](../pkg/ai/catalog.blood#L464-L515) | 0 | 0 | `anthropic-messages`, `openai-completions`, `openai-responses` |
| `cloudflare-workers-ai` | [14](../pkg/ai/catalog.blood#L518-L531) | 0 | [6](../pkg/ai/catalog.blood#L534-L539) | `openai-completions`, `cloudflare-workers-ai-system-one` |
| `deepseek` | [2](../pkg/ai/catalog.blood#L542-L543) | 0 | 0 | `openai-completions` |
| `fireworks` | [75](../pkg/ai/catalog.blood#L546-L620) | 0 | 0 | `anthropic-messages`, `openai-completions` |
| `github-copilot` | [32](../pkg/ai/catalog.blood#L623-L654) | 0 | [2](../pkg/ai/catalog.blood#L657-L658) | `anthropic-messages`, `openai-completions`, `openai-responses`, `openai-decisions`, `typesafe-system-one` |
| `google` | [25](../pkg/ai/catalog.blood#L661-L685) | 0 | 0 | `google-generative-ai` |
| `google-ai-ultra` | [5](../pkg/ai/catalog.blood#L688-L692) | 0 | 0 | `google-interactions` |
| `google-vertex` | [14](../pkg/ai/catalog.blood#L695-L708) | 0 | 0 | `google-vertex` |
| `groq` | [4](../pkg/ai/catalog.blood#L711-L714) | 0 | 0 | `openai-completions` |
| `huggingface` | [95](../pkg/ai/catalog.blood#L717-L811) | 0 | 0 | `openai-completions` |
| `kimi-coding` | [7](../pkg/ai/catalog.blood#L814-L820) | 0 | 0 | `openai-completions` |
| `meta` | [6](../pkg/ai/catalog.blood#L823-L828) | 0 | 0 | `openai-responses` |
| `minimax` | [7](../pkg/ai/catalog.blood#L831-L837) | 0 | 0 | `anthropic-messages` |
| `minimax-cn` | [7](../pkg/ai/catalog.blood#L840-L846) | 0 | 0 | `anthropic-messages` |
| `mistral` | [24](../pkg/ai/catalog.blood#L849-L872) | 0 | 0 | `mistral-conversations` |
| `moonshotai` | [6](../pkg/ai/catalog.blood#L875-L880) | 0 | 0 | `openai-completions` |
| `moonshotai-cn` | [6](../pkg/ai/catalog.blood#L883-L888) | 0 | 0 | `openai-completions` |
| `nvidia` | [13](../pkg/ai/catalog.blood#L891-L903) | 0 | 0 | `openai-completions` |
| `openai` | [39](../pkg/ai/catalog.blood#L906-L944) | 0 | [1](../pkg/ai/catalog.blood#L947-L947) | `openai-responses`, `openai-decisions` |
| `openai-codex` | [11](../pkg/ai/catalog.blood#L950-L960) | 0 | 0 | `openai-codex-responses` |
| `opencode` | [95](../pkg/ai/catalog.blood#L963-L1057) | 0 | [7](../pkg/ai/catalog.blood#L1060-L1066) | `anthropic-messages`, `google-generative-ai`, `openai-completions`, `openai-responses`, `typesafe-system-one` |
| `opencode-go` | [34](../pkg/ai/catalog.blood#L1069-L1102) | 0 | [5](../pkg/ai/catalog.blood#L1105-L1109) | `anthropic-messages`, `google-generative-ai`, `openai-completions`, `openai-responses`, `typesafe-system-one` |
| `openrouter` | [435](../pkg/ai/catalog.blood#L1112-L1546) | [81](../pkg/ai/catalog.blood#L1549-L1629) | [57](../pkg/ai/catalog.blood#L1632-L1688) | `anthropic-messages`, `openai-completions`, `openrouter-chat-images`, `openrouter-images`, `typesafe-system-one` |
| `qwen-token-plan` | [21](../pkg/ai/catalog.blood#L1691-L1711) | 0 | 0 | `openai-completions` |
| `qwen-token-plan-cn` | [21](../pkg/ai/catalog.blood#L1714-L1734) | 0 | 0 | `openai-completions` |
| `qwen-token-plan-individual` | [13](../pkg/ai/catalog.blood#L1737-L1749) | 0 | 0 | `openai-completions` |
| `qwen-token-plan-individual-cn` | [13](../pkg/ai/catalog.blood#L1752-L1764) | 0 | 0 | `openai-completions` |
| `radius` | [43](../pkg/ai/catalog.blood#L1767-L1809) | [11](../pkg/ai/catalog.blood#L1812-L1822) | [8](../pkg/ai/catalog.blood#L1825-L1832) | `pi-messages`, `pi-image`, `pi-decision` |
| `together` | [22](../pkg/ai/catalog.blood#L1835-L1856) | 0 | 0 | `openai-completions` |
| `typesafe` | 0 | 0 | [1](../pkg/ai/catalog.blood#L1859-L1859) | `typesafe-system-one` |
| `vercel-ai-gateway` | [313](../pkg/ai/catalog.blood#L1862-L2174) | 0 | [30](../pkg/ai/catalog.blood#L2177-L2206) | `anthropic-messages`, `typesafe-system-one` |
| `xai` | [4](../pkg/ai/catalog.blood#L2209-L2212) | 0 | 0 | `openai-responses` |
| `xiaomi` | [3](../pkg/ai/catalog.blood#L2215-L2217) | 0 | 0 | `openai-completions` |
| `xiaomi-token-plan-ams` | [3](../pkg/ai/catalog.blood#L2220-L2222) | 0 | 0 | `openai-completions` |
| `xiaomi-token-plan-cn` | [3](../pkg/ai/catalog.blood#L2225-L2227) | 0 | 0 | `openai-completions` |
| `xiaomi-token-plan-sgp` | [3](../pkg/ai/catalog.blood#L2230-L2232) | 0 | 0 | `openai-completions` |
| `zai` | [3](../pkg/ai/catalog.blood#L2235-L2237) | 0 | 0 | `openai-completions` |
| `zai-coding-cn` | [3](../pkg/ai/catalog.blood#L2240-L2242) | 0 | 0 | `openai-completions` |
| **44 providers** | **1767** | **92** | **122** | |
