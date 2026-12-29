# Native MCP support and tool exposure

**Status: Proposed.** `bd` would act as a Model Context Protocol (MCP) host. This decision covers tools, not MCP resources or prompts.

## Context and problem statement

A CodeMode program could search a documentation server, read a few matches, and return only a summary to the model. Declaring every server tool on every request consumes context even for unrelated tasks. Giving the program its own MCP client would require access to processes, the network, or credentials outside the guest boundary in [ADR-0001](https://github.com/narumiruna/bd/blob/3194e874f866fe9fc6b6c0e852450bdca1e2b5f1/docs/decisions/0001-language-agnostic-codemode-with-blood-and-wasi.md).

Direct model calls and calls from a CodeMode guest must use the same tool names, schemas, and permission checks.

## Considered options

1. **Declare every MCP tool directly.** Simple to call, but the request grows with every connected server.
2. **Expose only `mcp_list` and `mcp_call`.** Keeps declarations small, but makes the model select tools and encode arguments through a separate MCP interface.
3. **Register named tools in the `bd` host and control how callers discover them.** Requires a shared registry, but lets direct calls, search, and CodeMode use one dispatcher.

## Decision outcome

Choose **one host-owned tool registry and dispatcher**. MCP supplies tools to `bd`; it does not define a second tool API for guests.

- **MCP client:** Connect enabled servers in the background over stdio (`command`) or Streamable HTTP (`url`). For servers that offer tools, read all pages of `tools/list`, refresh the catalog on changes, and send calls through `tools/call`. Keep credentials out of guests and model requests.
- **`bd` host:** Register built-in and MCP tools. Give each MCP tool a stable name such as `mcp__docs__search`. Keep the mapping to the configured server and original tool name. Disambiguate collisions after normalization; never infer a destination by splitting the public name.
- **CodeMode:** Use the shared Wasm host functions from ADR-0001. A language adapter can provide typed bindings without a Wasm import per tool. A guest cannot open a server connection or dispatch a call by printing to stdout. MCP stdio connects `bd` to a server, not a guest to `bd`.

### Discovery and execution

The host contract describes operations, not a binary interface. `list_namespaces` lists sources and summaries. `list_tools` and `search_tools` return names and descriptions. `describe_tool` returns the input and optional output schemas. `call_tool` takes a registered name and structured arguments and returns a result or an error. The Wasm function signatures and encoding remain open.

The host identifies the agent from the running task, not the request. Only [writers](../bd.md#work-with-multiple-agents) can discover or call MCP tools. A server's `readOnlyHint` cannot grant access to a read-only agent.

Before dispatch, verify that the tool is still registered, the route is allowed, and the agent has permission. For direct calls, require a declaration in the model request that produced the call. Validate the arguments against the input schema. Reject calls after cancellation or budget exhaustion.

Report each call as tool activity. Preserve `content`, `structuredContent`, and `isError` for the guest within the host's limits. Only the program's final result goes back to the model. For a direct call, report `isError: true` as a tool failure. Never replay a call after an interruption or a lost reply: the server may already have acted.

### Configuration and exposure

Use the `mcpServers` format and [tool exposure rules from Pi 1.12.0](https://github.com/earendil-works/pi/blob/v1.12.0/packages/coding-agent/docs/mcp.md#control-tool-exposure). Read `~/.bd/mcp.json` and, only in a [trusted folder](../bd.md#project-trust), the project's `.bd/mcp.json`. The same directory decision covers Skills and MCP, including future changes. Keep file revisions for stale-call checks, not as separate approvals. Do not read Pi's private configuration or credentials.

Example with a local fixture server:

```json
{
  "mcpServers": {
    "docs": {
      "command": "docs-fixture",
      "exposure": "codemode",
      "toolExposure": {
        "get_*": "deferred",
        "get_index": "direct",
        "delete_*": "hidden"
      }
    }
  }
}
```

| Exposure | How the model reaches a tool | Example |
| --- | --- | --- |
| `codemode` (default) | Activate CodeMode. The guest can discover and call the tool without an initial model declaration. | `search` |
| `deferred` | Activate `tool_search`. A match becomes callable directly from the next model request in this conversation. | `get_page` |
| `direct` | Declare the tool to the model like a built-in tool. CodeMode can also call it. | `get_index` |
| `hidden` | Exclude the tool from discovery and reject calls through every route. | `delete_page` |

Match `toolExposure` against original tool names. An exact name wins, then the first matching `*` pattern, then the server default. `enabled: false` prevents connection; `hidden` does not.

CodeMode and `tool_search` can each reach both indirect groups when active. A guest's `search_tools` lookup never changes model declarations. The model's `tool_search` loads matches for direct use. Neither grants permission.

## Consequences

- The MCP client and CodeMode can be developed and tested independently against the host contract. Neither depends on the [existing interpreter](../codemode.md) or its JSON Lines protocol.
- Direct and search-loaded tools need a provider-compatible representation of their input schemas. The current [flat argument format](../ai.md#function-calls) cannot express every MCP schema. Report an unsupported declaration without weakening validation or blocking unrelated tools.
- A saved conversation can remember selected tools, not authority to use them. Recheck availability and permissions on resume and after a catalog change. Do not silently promote unavailable CodeMode tools to `direct`.

## Confirmation

1. Connect a fixture server to a test host without a Wasm runtime. Verify the four example exposures, exact-name precedence, and correct routing when a second server also offers `search`.
2. Use a fixture registry without an MCP server. Run the same lookup and call from a Blood guest and a guest built without Blood. Verify that neither needs an MCP-specific import.
3. Connect the guest and the fixture server to `bd`. Call `get_index` directly and from the guest. Verify identical arguments at the server. Find `get_page` from the guest, then load it with `tool_search`. Only the latter should add it to the next model request.
4. Try a hidden tool, a withdrawn tool, invalid arguments, and a call from a read-only agent through both routes. Verify that none reaches the server.
5. Cancel a running program or exhaust its budget and verify no further calls. Drop a reply after execution and verify the server receives no duplicate.
