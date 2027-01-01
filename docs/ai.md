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

Call `ai.providers()` to list the built-in providers or `ai.provider(id)?` for one provider. [Local llama.cpp models](#local-llamacpp-models) are separate. For the built-in catalog, select the operation:

| Operation | List | Look up one ID | Send a request |
| --- | --- | --- | --- |
| Chat | `provider.models()` | `provider.model(id)?` | `ai.complete`, `ai.respond` or `ai.respond_stream` |
| Image generation | `provider.image_models()` | `provider.image_model(id)?` | `ai.generate_images` |
| Classification | `provider.classifier_models()` | `provider.classifier_model(id)?` | `ai.classify` |

The same ID can have different limits or APIs. For example, OpenAI lists `gpt-6-luna` for both chat and classification. Passing the wrong kind to an operation fails with `.UnknownModel`. Use `model.api` for the protocol. `provider.api()` describes chat only: it returns `"mixed"` for multiple APIs or `""` if there are no chat models. Requests use the catalog endpoint for the provider, operation and ID, not overrides on a returned model.

Update exhaustive matches on `ai.Provider` to include `.LlamaCpp` and any other missing variants, or add a fallback. Use `provider.has_chat()` to exclude classifier-only providers such as TypeSafe from a chat picker.

Check `model.images` for image input and `model.text_input` and `model.text_output` for text. The catalog does not guarantee account access or tool support. A model that cannot use tools may work with `ai.complete` but not with the coding agent.

**Reasoning effort.** Update exhaustive matches on `ai.Effort` for `.Off`, `.Minimal`, `.Low`, `.Medium`, `.High`, `.Xhigh` and `.Max`. Use `model.efforts`, not `model.reasoning`, to build a picker. The list omits levels that the adapter cannot distinguish. See [differences from Pi](ai-models.md#reasoning-levels).

Pass `.None` for the adapter default, not `.Some(.Off)`. The latter explicitly requests no reasoning where supported. For example, Gemini 2.5 Pro leaves the default budget to the provider and does not offer `off`. `ai.respond` treats unsupported levels as unspecified. To reject them, check `model.efforts.contains(level)` before making a request. [bd's thinking defaults](bd.md#thinking-and-model-shortcuts) apply in the terminal, not in the library.

## Provider credentials

`provider.auth()` describes the request credential, not the available sign-in methods. `provider.supports_account()` is true for [OpenAI Codex](#codex-oauth) and [OpenRouter](#openrouter-account-sign-in). OpenAI (`openai`) takes an API key, not a Codex login. See [account requirements and limitations](provider-login.md).

Use `ai.Credential.ApiKey { key: ... }` for a literal cloud API key or manual token. In `bd`, use the hidden key field in [`/login`](bd.md#first-session). Do not include a `Bearer ` prefix. `provider.check_credential(credential)?` checks the format locally, not account access. The table shows the value to store. For Azure, bd asks for the resource name and key separately. For Cloudflare, bd asks for the token first, then the account ID and any required gateway ID. You can still paste each combined value into the first prompt.

| Provider | Value |
| --- | --- |
| `amazon-bedrock` | Bedrock bearer token. The model's catalog URL determines the AWS Region. |
| `azure` | `resource-name/API-key`. Use the Azure OpenAI endpoint with a deployment named after the model ID. |
| `cloudflare-ai-gateway` | `account-id/gateway-id/API-token` |
| `cloudflare-workers-ai` | `account-id/API-token` |
| `github-copilot` | Copilot token for the individual endpoint |
| `google-ai-ultra` | OAuth access token from an authorized client |
| `google-vertex` | Vertex AI express mode API key |

The library does not load credentials from the environment, AWS profiles, Google Application Default Credentials or Pi. Only Codex supports refresh. Replace manual tokens yourself.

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

Call `let login = ai.Provider.OpenAICodex.begin_login()?` with `std.sys.Random`. The existing `ai.begin_login()` is a Codex shortcut. Open `login.url` in the user's browser. Your application must collect the full redirect URL at `http://localhost:1455/auth/callback` and pass it to `ai.finish_login(login, callback)?`. The library does not start a listener. Keep the returned credential for ChatGPT Codex requests.

For Codex and OpenRouter, `login.callback(url)` returns `ai.LoginCallback` without sending a request. Only `.Accepted` has the expected redirect, one matching state and one code. A matching OAuth error without a code yields `.Denied`. Ignore `.Invalid` requests to the listener. Stop listening when the attempt ends. Pass only the first accepted return to `ai.finish_login`, which repeats validation before exchanging the code. Do not retry a spent code.

The library identifies itself as `bd` in the `originator` query parameter during sign-in and in the `originator` header on Codex requests. OpenAI API key requests do not include this header.

```blood
pub fn ask_codex(credential: ai.Credential, prompt: str) -> ai.Completion
    needs { std.sys.Process, std.sys.Clock } fails { ai.Error } {
    let model = ai.provider("openai-codex")?.model("gpt-6.1-sol")?
    ai.complete(model, credential, [ai.Message { role: .User, content: prompt.clone() }])?
}
```

## OpenRouter account sign-in

Call `let login = ai.Provider.OpenRouter.begin_login()?` with `std.sys.Random`. Open `login.url` in the browser. Pass the full redirect URL at `http://localhost:1455/openrouter/callback` to `ai.finish_login(login, callback)?` with `std.sys.Process` and `std.sys.Clock`. This returns an `.ApiKey` for OpenRouter, not a refreshable `.OAuth` credential. If the key expires or is revoked, sign in again or replace it with a manual OpenRouter key.

**Protect credentials.** Store one record per provider. `ai.encode_credential` and `ai.decode_credential` handle one plaintext JSON record, not a file. Codex `expires` is Unix time in milliseconds. When `credential.expired()` is true, call `ai.Provider.OpenAICodex.refresh(credential)?` (or `ai.refresh(credential)?`) once and securely replace the record, including the rotated refresh token. A different account ID fails validation. Do not retry a possibly spent refresh token. Keep credentials, login state and callback URLs out of logs, scripts, worker messages and snapshots.

## Local llama.cpp models

Use a trusted loopback router. `ai.provider("llama.cpp")?` returns `.LlamaCpp`, but `provider.models()` is empty. Query the router instead:

```blood
let credential = ai.llama_credential("http://127.0.0.1:9931", "")?
let catalog = ai.llama_list(credential)?
```

The second argument to `ai.llama_credential` is an optional router key, never a cloud credential. `catalog.entries` includes load and download states. Use `catalog.models` for chat: it includes loaded and sleeping models and, with router autoload, unloaded models. Prefer these models to `ai.llama_model(id)?`, which cannot discover current availability, image support or context size. Use the router credential with the usual chat functions.

The [router functions](../pkg/ai/llama_router.blood) take `std.sys.Process`. `ai.llama_load`, `ai.llama_unload` and `ai.llama_cancel` act on a specific ID. `ai.llama_search(query)?` and `ai.llama_details(repo)?` contact **Hugging Face** without router credentials. Confirm the repository, quantization, size and permissions before calling `ai.llama_download(credential, id)?` with `owner/repo:quantization`. See [local router setup](bd.md#local-models-with-llamacpp).

## Chat responses

The OpenAI and Codex examples return `.text` and optional `.usage` after the response completes. Pass messages in conversation order, including earlier `.Assistant` replies. Codex sends `Follow the instructions in the conversation.` as its top-level instruction and keeps `.Developer` messages in order. Except for buffered OpenAI requests, chat uses server-sent events or the Bedrock binary event stream internally. Model requests have a 600-second curl timeout and an 8 MiB limit each for the curl input and response body. The library does not follow redirects, retry, switch providers, or refresh automatically.

For a vision-capable model, attach one or more images to a user message in `ai.complete` or `ai.respond`. Supply encoded file bytes (`Vec<u8>`) in PNG, JPEG, WebP or non-animated GIF format. The library sends text first (omit it with `content: ""`), then images in order using the provider's base64 format. The 8 MiB request limit includes that encoding and all conversation history. File paths in text are not read automatically.

```blood
let message = ai.Message {
    role: .User
    content: "What does this screenshot show?"
    images: [ai.Image { format: .Png, data: move png_bytes }]
}
```

### Usage and cost estimates

`Completion.response_model` is `.Reported(id)` for a valid model ID, `.Omitted` when the provider omits it, or `.Unknown` when bd rejects it. For Responses and Google Interactions streams, the terminal event takes priority. If it omits the ID, bd keeps the earlier response metadata. Use the requested model as a fallback only for `.Omitted`. Do not assign a price to `.Unknown`.

Gemini, Completions and Mistral usage is preliminary if the stream produces more output. bd waits for updated counts before estimating a cost. Empty final text fragments do not invalidate earlier counts. Anthropic output counts at message start are preliminary. Without an output count in the final message delta, usage is unknown. `Usage.input_tokens` includes cache reads and writes. Do not add `input_tokens_details.cached_tokens` or `cache_write_tokens` to it again. Both cache counts are optional: `.None` means not reported, and `.Some(0)` means a reported zero. `cache_write_tokens` is an `Option<u32>` per request. bd sums these counts as `u64` across requests.

Call `ai.estimate_cost(provider.id(), model_id, usage)` **per completed chat request**. It returns an optional USD estimate using the [snapshot rates](development.md#update-the-ai-model-catalog), including applicable input tiers and reported cache counts. Missing cache details are treated as zero cache tokens. Unknown models, missing rates for billed tokens or inconsistent totals can return `.None`. Do not treat this as zero cost. [Session estimates](bd.md#session-usage) are not invoices.

## Generate images

Use `ai.generate_images` with a catalog image model from OpenRouter or Radius. For [Codex images](#codex-images-and-transcription), use the separate OAuth function below. This example uses Radius:

```blood
pub fn draw(credential: ai.Credential, prompt: str) -> Vec<ai.Image>
    needs { std.sys.Process } fails { ai.Error } {
    let model = ai.provider("radius")?.image_model("gemini-3-pro-image")?
    ai.generate_images(model, credential, prompt)?
}
```

The optional fourth argument, `ai.ImageOptions`, accepts `images` for reference files, `aspect_ratio` and `size`. For an image-only input model, pass an empty prompt and supply a reference. The function returns inline PNG, JPEG, WebP or GIF bytes. It does not download remote image URLs. A response with no inline images fails with `.InvalidResponse`.

## Codex images and transcription

**[Authorization for live use and release is unconfirmed](provider-login.md#codex-media-authorization).** These functions take a current [Codex OAuth](#codex-oauth) credential, not an OpenAI API key or catalog model. They operate on in-memory data. The caller handles consent, files, recording and credential refresh. The [bd controls](bd.md#codex-images-and-dictation) do not apply to direct library calls.

```text
ai.generate_codex_image(credential: Credential, prompt: str, images: [Image], transparent: bool) -> Image
    needs { std.sys.Process, std.sys.Clock } fails { Error }
ai.transcribe_codex(credential: Credential, wav: [u8]) -> str
    needs { std.sys.Process, std.sys.Clock } fails { Error }
```

Each call makes at most one POST to `https://chatgpt.com/backend-api` without redirects, retries or provider fallback. Requests include the saved account ID and `originator: bd`, not the chat-only Responses header. These paths have no public compatibility guarantee.

| Input | Path | Request |
| --- | --- | --- |
| `images: []` | `/codex/images/generations` | JSON without an `images` field. |
| 1–5 images | `/codex/images/edits` | The same JSON plus ordered inline data URLs in `images[].image_url`. An invalid reference fails the edit. |
| WAV bytes | `/transcribe` | `multipart/form-data` with one field, `file` (filename `audio.wav`, type `audio/wav`). |

Image requests use `gpt-image-2`, automatic size and quality, and `background` set to `transparent` or `opaque`. Supply a nonblank prompt of 1–32,000 characters. The response must contain exactly one image in `data[0].b64_json`, not a remote URL. References together and the decoded output each have a 32 MiB limit. The encoded request and response bodies each have a 44 MiB limit. Chat limits stay at 8 MiB.

The library checks PNG, JPEG and WebP signatures. Validate image contents before use. The [bd file tool](bd.md#codex-imagegen) also requires static images of at most 16 million pixels each.

For transcription, supply a 44-byte WAV header followed by up to 120 seconds of nonempty mono 24 kHz, 16-bit little-endian PCM. The JSON response must fit in 64 KiB and contain nonblank UTF-8 `text`. Line feeds are allowed; tabs, carriage returns and terminal escape characters are not.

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

For ordered text and images in one result, set `blocks` on `.Output` to a nonempty list of `ai.ToolBlock.Text` and `ai.ToolBlock.Image` values. Use `output` for a text-only projection. The adapters send the blocks instead of repeating the projection. Chat Completions and Gemini use numbered markers and matching attachments when images cannot appear at the original positions. Use a model with image support. Oversized mixed results fail request validation instead of losing blocks.

For a failed tool call, use `.Output { call_id, output, is_error: true }` or `session.result_with_status(message, true)`. The default is `false`. The Bedrock, Radius, Anthropic and Google adapters use the status in their native tool result formats. All adapters keep the result text. Include a useful explanation for providers without a separate status field. The adapters do not infer failure from text such as `Error:`.
