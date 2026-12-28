---
codemode: patch
---

Choose a chat provider with `/login` and filter model IDs in `/model`. The `ai` library now covers the built-in pi-ai 1.12.0 catalog for chat, image generation and classification. Blood applications that match only the two OpenAI variants of `ai.Provider` must handle the new variants or add a fallback. Use `model.api` for providers with multiple APIs.
