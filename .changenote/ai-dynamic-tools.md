---
codemode: patch
---

Blood applications can pass nested JSON Schema in `ai.Tool.schema` and check adapter support with `ai.supports_tool`. Validate these calls against the original schema instead of the flat `ai.validate_call` API. Use `ai.Item.Output.is_error` or `agent.Session.result_with_status` to report failures to chat providers that support tool result status.
