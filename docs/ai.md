# Use AI models in a Blood application

[`pkg/ai`](../pkg/ai) is a separate Blood library. It does not add commands to the CLI or give CodeMode scripts access to a model. On Linux, install curl 8.4 or later with HTTPS support at `/usr/bin/curl`. A workspace application can use this manifest:

```blood
Package {
    name: "chat"
    caps: [.Clock, .Process, .Random]
    deps: [Dep { name: "ai", caps: [.Clock, .Process, .Random] }]
}
```

## Choose a model

The [provider and model inventory](ai-models.md) covers all 44 built-in providers in `@earendil-works/pi-ai` 1.12.0: 1,767 chat, 92 image and 122 classifier entries. These are counts per provider and operation, not unique IDs. The library uses a local snapshot, not account discovery. It does not need Node.js or Pi at runtime.

Call `ai.providers()` to list providers or `ai.provider(id)?` for one provider. Then select the operation:

| Operation | List | Look up one ID | Send a request |
| --- | --- | --- | --- |
| Chat | `provider.models()` | `provider.model(id)?` | `ai.complete`, `ai.respond` or `ai.respond_stream` |
| Image generation | `provider.image_models()` | `provider.image_model(id)?` | `ai.generate_images` |
| Classification | `provider.classifier_models()` | `provider.classifier_model(id)?` | `ai.classify` |

The same ID can have different limits or APIs. For example, OpenAI lists `gpt-6-luna` for both chat and classification. Passing the wrong kind to an operation fails with `.UnknownModel`. Use `model.api` for the protocol. `provider.api()` describes chat only: it returns `"mixed"` for multiple APIs or `""` if there are no chat models. Requests use the catalog endpoint for the provider, operation and ID, not overrides on a returned model.

If you previously matched only `.OpenAI` and `.OpenAICodex`, add cases for other `ai.Provider` variants or a fallback. Use `provider.has_chat()` to exclude classifier-only providers from a chat picker.

Check `model.images` for image input, `model.text_input` and `model.text_output` for text, and `model.efforts` for selectable reasoning levels. The list excludes levels that would send an unchanged request. For example, the Gemini 2.5 Pro default leaves its thinking budget to the provider. The catalog does not guarantee account access or tool support. A model that cannot use tools may work with `ai.complete` but not with the coding agent.

## Provider credentials

Use `ai.Credential.ApiKey { key: ... }` for a literal API key or token, except for [Codex OAuth](#codex-oauth). Use the same value in the hidden field in `bd`. Do not include a `Bearer ` prefix. `provider.check_credential(credential)?` checks the format locally, not account access. The following providers need a specific format:

| Provider | Value |
| --- | --- |
| `amazon-bedrock` | Bedrock bearer token. The model's catalog URL determines the AWS Region. |
| `azure` | `resource-name/API-key`. Use the Azure OpenAI endpoint with a deployment named after the model ID. |
| `cloudflare-ai-gateway` | `account-id/gateway-id/API-token` |
| `cloudflare-workers-ai` | `account-id/API-token` |
| `github-copilot` | Copilot token for the individual endpoint |
| `google-ai-ultra` | OAuth access token from an authorized client |
| `google-vertex` | Vertex AI express mode API key |

The library does not load credentials from the environment, AWS profiles or Google Application Default Credentials. Only Codex has a built-in sign-in and refresh flow. Replace other expiring tokens yourself.

## OpenAI API key

Pass a literal key from your application's secret store. This example uses the OpenAI Responses API. For Anthropic, use `ai.provider("anthropic")?.model("claude-sonnet-4-6")?` and an Anthropic key instead. Requests can incur charges.

```blood
pub fn ask_openai(key: str, prompt: str) -> ai.Completion
    needs { std.sys.Process, std.sys.Clock } fails { ai.Error } {
    let model = ai.provider("openai")?.model("gpt-4.1-mini")?
    let credential = ai.Credential.ApiKey { key: key.clone() }
    ai.complete(model, credential, [ai.Message { role: .User, content: prompt.clone() }])?
}
```

## Codex OAuth

Call `let login = ai.begin_login()?` with `std.sys.Random`. Open `login.url` in the user's browser. Your application must collect the full redirect URL at `http://localhost:1455/auth/callback` and pass it to `ai.finish_login(login, callback)?`. The library does not start a listener. Keep the returned credential for ChatGPT Codex requests.

The library identifies itself as `bd` in the `originator` query parameter during sign-in and in the `originator` header on Codex requests. OpenAI API key requests do not include this header.

```blood
pub fn ask_codex(credential: ai.Credential, prompt: str) -> ai.Completion
    needs { std.sys.Process, std.sys.Clock } fails { ai.Error } {
    let model = ai.provider("openai-codex")?.model("gpt-6.1-sol")?
    ai.complete(model, credential, [ai.Message { role: .User, content: prompt.clone() }])?
}
```

Both examples return `.text` and optional `.usage` after the response completes. Pass messages in conversation order, including earlier `.Assistant` replies. Codex sends `Follow the instructions in the conversation.` as its top-level instruction and keeps `.Developer` messages in order. Except for buffered OpenAI requests, chat uses server-sent events or the Bedrock binary event stream internally. Model requests have a 600-second curl timeout and an 8 MiB limit each for the curl input and response body. The library does not follow redirects, retry, switch providers, or refresh automatically.

For a vision-capable model, attach one or more images to a user message in `ai.complete` or `ai.respond`. Supply encoded file bytes (`Vec<u8>`) in PNG, JPEG, WebP or non-animated GIF format. The library sends text first (omit it with `content: ""`), then images in order using the provider's base64 format. The 8 MiB request limit includes that encoding and all conversation history. File paths in text are not read automatically.

```blood
let message = ai.Message {
    role: .User
    content: "What does this screenshot show?"
    images: [ai.Image { format: .Png, data: move png_bytes }]
}
```

**Protect credentials in your application.** Keep a separate record per provider. `ai.encode_credential` and `ai.decode_credential` handle one plaintext JSON record, not a file. OAuth `expires` is Unix time in milliseconds. When `credential.expired()` is true, call `ai.refresh(credential)?` and securely replace the old record with the returned one before the next request. Keep credentials, login state and callback URLs out of logs, scripts, worker messages and snapshots.

## Generate images

Use an image model from OpenRouter or Radius. For example:

```blood
pub fn draw(credential: ai.Credential, prompt: str) -> Vec<ai.Image>
    needs { std.sys.Process } fails { ai.Error } {
    let model = ai.provider("radius")?.image_model("gemini-3-pro-image")?
    ai.generate_images(model, credential, prompt)?
}
```

The optional fourth argument, `ai.ImageOptions`, accepts `images` for reference files, `aspect_ratio` and `size`. For an image-only input model, pass an empty prompt and supply a reference. The function returns inline PNG, JPEG, WebP or GIF bytes. It does not download remote image URLs. A response with no inline images fails with `.InvalidResponse`.

## Classify inputs

Pass a JSON object as `state`, a map of named questions, and optional `images` in `ai.ClassifierContext`. For example:

```blood
pub fn classify_issue(credential: ai.Credential, title: str) -> ai.Classification
    needs { std.sys.Process } fails { ai.Error } {
    let model = ai.provider("openai")?.classifier_model("gpt-6-luna")?
    let state: Map<str, std.json.Value> = Map.new()
    state.insert("title", .Str { value: title.clone() })
    let questions: Map<str, ai.Question> = Map.new()
    questions.insert("bug", .Bool {
        instructions: "Does the title describe a bug?"
        if_true: "A feature does not work."
        if_false: "The user requests a new feature."
    })
    ai.classify(model, credential, ai.ClassifierContext { state, questions })?
}
```

Read `answers` by question name. A `.Bool` answer gives a probability. A `.Choice` answer gives a selected label, probabilities and confidence. A `.Score` answer gives a score and confidence. The result can also include `usage` and `response_id`. See the [question and answer types](../pkg/ai/classify.blood).

## Function calls

Use `ai.respond(model, credential, input, tools)` for one chat request with tools. For flat arguments, give each [`ai.Tool`](../pkg/ai/tools.blood) a name, description, and ordered list of required parameter names. Each parameter is a string by default. For example:

```blood
let tools = [ai.Tool { name: "read", description: "Read a project file", parameters: ["path"] }]
let input: Vec<ai.Item> = [.Message(ai.Message { role: .User, content: "Read README.md" })]
let reply = ai.respond(model, credential, input, tools)?
```

For a nested JSON Schema, set `parameters: []`, leave `types` empty, and set `schema` to the original JSON object text. Use an object root (`"type":"object"`) of at most 128 KiB. Check each declaration with `ai.supports_tool(model, tool)` after a model change. The [Amazon Bedrock adapter](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_ToolSpecification.html) omits `description` when it is empty. The Google adapters accept a conservative subset: object properties, additional properties, array items, required fields, types, titles, descriptions, enums, numeric bounds, array length bounds and `anyOf`. Unsupported declarations fail request preparation instead of silently dropping constraints. The check is local. It does not verify provider or account support.

Dynamic declarations do not opt into strict mode. They preserve optional fields and explicit nulls. The host must validate `ai.Call.arguments` against the original schema before dispatch. `ai.validate_call` only accepts the flat format and rejects dynamic declarations.

Use the same `ai.ToolMode` in `ai.fits(model, input, tools, effort, mode)` and `ai.respond(model, credential, input, tools, fit_history, effort, mode)`. This replaces the trailing `disable_tools` and `multiple_calls` flags:

| Previous flags | Mode | Request |
| --- | --- | --- |
| Both omitted or `false, false` | `.Single` (default) | Request at most one tool call. |
| `false, true` | `.Parallel` | Allow multiple tool calls. |
| `true` with either value of the second flag | `.Disabled` | Prohibit calls and require the full history. |

Some protocols cannot request a single call. Outside the Responses APIs, `.Single` rejects replies with multiple calls. Bedrock omits tool definitions in `.Disabled` mode and represents past calls and results as text. When a history starts or ends with assistant content, the Bedrock, Anthropic Messages and Mistral adapters add a neutral user message at that boundary. Handoffs and peer messages keep their assistant role. The common history format keeps visible text, tool calls and results, not private reasoning or signatures. Providers that require signed reasoning on later turns can reject that history.

For a local size check, use `ai.check_fit(model, input, tools, effort, mode)?`. It checks the full input without trimming or sending a request. Unlike the boolean `ai.fits`, it distinguishes `.RequestTooLarge` from errors such as `.InvalidImage` and `.InvalidResponse`. It uses the transport serializer and reserves 16 KiB for the URL and headers. Pass `.Some(credential)` as the last argument to account for larger headers. This check does not verify access, refresh credentials, or check the model's token window. The transport still checks the actual authenticated curl configuration before dispatch.

For incremental text with any chat provider, use `ai.respond_stream(model, credential, input, tools, effort, multiple_calls) { delta => … }`. The callback receives provisional text fragments, not tool arguments. Replace the preview with the returned `Completion.text` rather than appending it. Only the successful return value contains verified calls and usage.

For more detail on a failed stream, use `ai.respond_stream_detailed` with the same arguments. It fails with `ai.StreamFailure` instead of `ai.Error`. The `error` field holds the original error. The optional `issue` field identifies a validation step, such as `.ToolCall`, `.Usage` or `.UnexpectedEnd`, without exposing the response body. If the transfer fails after a refusal or an explicit incomplete response, `error` keeps the transfer failure and `issue` records `.Refusal` or `.ProviderIncomplete`.

For text placement failures in the Responses APIs, `ai.respond_stream_with_diagnostics` takes the same arguments and fails with `ai.StreamDiagnostic`. It preserves `error` and `issue` and adds an optional `position_reason` for `.TextPosition`: `.InvalidField`, `.NoUniqueMessage`, `.UnknownItem`, `.ItemConflict` or `.ContentOutOfRange`. All three functions send at most one request. The [bd retry policy](bd.md#model-request-retries) is separate from the library.

For `.ContentOutOfRange`, the optional `StreamDiagnostic.text_range` contains an `ai.TextRange`. Its `event` and `check` identify where validation failed. The zero-based `output_index` and `content_index` refer to the rejected position, not the next cursor position. Each source (`output_source`, `content_source`) is `.Explicit` or `.Inferred`. For a deferred check these are the annotation's original sources. If the parser knows the message size, `part_count` gives the number of parts and `sealed_by` identifies the first event that established it. Neither is inferred from a partial stream. See the [debug example and check names](bd.md#debug-logging).

A text event's explicit output index must agree with its item ID and type. Without an index, a known ID identifies the message. If both fields are absent, the parser uses the only open message, excluding reasoning, calls and completed messages. It rejects ambiguous positions and invalid fields rather than guessing. Text deltas can still start a stream without any item events. An annotation must refer to a part that exists when the message is complete.

When `response.output_item.added` introduces a message with `status: "completed"` and `content: []`, the parser keeps it open for the first part. A later item snapshot or the final response must confirm the message before the parser returns text or tool calls. A completed message with content still fixes the part count immediately.

If an event fails validation, the parser publishes no further text and cannot return a successful completion. While the stream framing remains valid, it still checks the rejected event and later events for a provider stop. An explicit refusal or output limit takes precedence over malformed token counts so callers can avoid retrying the request.

For a JSON boolean or a restricted set of strings, include the parameter name in `parameters` and specify its type in `types`:

```blood
let tool = ai.Tool { name: "choose", description: "Choose a size", parameters: ["size", "apply"] }
tool.types.insert("size", .StringEnum(["small", "large"]))
tool.types.insert("apply", .Boolean)
```

`ai.validate_call` returns a string map. For a boolean parameter, it accepts only JSON `true` or `false` (not quoted strings) and returns the corresponding text `"true"` or `"false"`. For a list of strings, use `tool.types.insert("names", .StringArray)` with `names` in `parameters`. The validator checks each item and returns the array as JSON text. Decode it with `std.json.decode<Vec<str>>(raw)?`.

For an array of positive integers, use `tool.types.insert("to", .PositiveIntegerArray)` with `to` in `parameters`. Each item must be a JSON integer greater than zero that fits in a `u64`. Decode the returned JSON text with `std.json.decode<Vec<u64>>(raw)?`. Check length and uniqueness in the tool if required.

A reply can contain text, calls, or both. Keep assistant text in the history. For one reply, append all `.Call` items first, then one matching `.Output { call_id, output }` or `.ImageOutput { call_id, output, image }` per call. A new call after a result starts a separate tool round. Gemini and Mistral can omit IDs; use the IDs returned in `Completion.calls` for the results. If Bedrock or Gemini requires a different ID format, the adapter assigns distinct IDs and matches each result to its call. For flat arguments, use `ai.validate_call(tools, call)` before dispatch to check the name, argument types, and exact keys. Return a tool error for invalid arguments or a denied call. The library does not execute tools. See [the agent loop](../pkg/agent/loop.blood) and [the coding tools](../pkg/coding-agent/core/tools.blood).

For a failed tool call, use `.Output { call_id, output, is_error: true }` or `session.result_with_status(message, true)`. The default is `false`. The Bedrock, Radius, Anthropic and Google adapters use the status in their native tool result formats. All adapters keep the result text. Include a useful explanation for providers without a separate status field. The adapters do not infer failure from text such as `Error:`.
