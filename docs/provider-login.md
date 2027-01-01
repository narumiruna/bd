# Provider account sign-in

`bd` offers browser sign-in for **OpenAI Codex** and **OpenRouter**. Other providers use [keys, manual tokens or a local router](ai.md#provider-credentials). A Codex login does not authorize `openai` API requests.

## Sign in and renew access

1. Run `/login openai-codex`, or run `/login openrouter` and choose **Sign in with OpenRouter**. On a local desktop, `bd` tries to open the browser and receive the result automatically.
2. If necessary, open the displayed sign-in URL yourself. Ctrl+X tries to copy that URL, not the result. Over SSH, desktop actions are disabled. Open the URL on your own trusted device. If port 1455 is busy, retry later or use another device. If `bd` does not receive the result, paste the **full final localhost URL** into the hidden field, even if the page did not load. Never paste it into chat or a command.
3. Check the model before sending. The first chat login sets a default if available and none is selected. Later logins do not switch models. Use [`/model`](bd.md#switch-models) to choose one. A [catalog entry](ai-models.md) does not prove access. Requests can incur charges.

- **Codex** rotates refresh tokens for the same account ID. If rotation fails, sign in again. Never retry a possibly spent token.
- **OpenRouter** stores one API key without its sign-in method. Neither method refreshes it. Replace expired or revoked keys and manual tokens with `/login`.
- **`/logout`** removes one local login. Revoke access separately at the provider. Finish or cancel active work before signing out, replacing a key or changing accounts. These actions disconnect tabs tied to the old login. Sign in if necessary and reselect the model in those tabs.

## Interaction comparison

Offline baseline: Pi 1.12.0 without extensions and `bd` at `7d58383` (same login UI at `b0c0540`), isolated home, empty project, 110×32 terminal. The table lists current choices in order. At baseline, `bd` labeled the OpenRouter choices **Account** and **API key** and required a pasted return URL for both providers' browser logins.

| Entry | Pi 1.12.0 | `bd` |
| --- | --- | --- |
| `/login` | Sign in with an account → Sign in with an API key → Sign in with Radius | Sign in with an account → Sign in with an API key |
| `/login openai-codex` | Select OpenAI Codex login method: **Browser login (default)** → **Device code login (headless)** | Browser directly. No API key or device code. |
| `/login openai` | Sign in with ChatGPT → Sign in with an API key | Hidden API key field |
| `/login openrouter` | Sign in with OpenRouter → Sign in with an API key | Sign in with OpenRouter → Sign in with an API key |

Esc returns to chat from a direct entry or the top menu. In a child step, Esc goes back one choice. On return to the provider list, Pi resets the typed filter; `bd` keeps the filter and selection.

## Browser and device requirements

Both browser paths use [PKCE with S256](../pkg/ai/oauth.blood). Automatic and pasted returns require the exact redirect, one matching `state` and one code. A bare code, denial or another attempt's return cannot complete login.

| Provider | What `bd` uses | Evidence and remaining checks |
| --- | --- | --- |
| `openai-codex` | Existing Codex browser client, `http://localhost:1455/auth/callback`; [Codex plan limits](https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan) | The [headless instructions](https://learn.chatgpt.com/docs/auth#login-on-headless-devices) describe Codex CLI. They do not establish permission for `bd` to use or distribute a device client. Confirm the client, flow and distribution terms with OpenAI before enabling it. The [separate ChatGPT sign-in flow](https://developers.openai.com/siwc/token-sharing-open-source/sign-in) is not that grant. |
| `openrouter` | `http://localhost:1455/openrouter/callback`; [exchange for one API key](../pkg/ai/oauth_openrouter.blood), no pre-registered client | [OpenRouter OAuth](https://openrouter.ai/docs/guides/overview/auth/oauth) allows localhost on any port and documents unchanged `state` on success. Do not assume the same for denial or headless use. Pi uses a random callback path. `bd` keeps its fixed path and checks `state`. Verify key restrictions separately: `bd` does not use Pi's per-key `/models/user` filtering or pricing. |

The [loopback listener](../cmd/bd/login_listener.blood) accepts HTTP GET requests on IPv4 and IPv6 loopback. bd binds `127.0.0.1` and, where available, `::1` before opening the browser. A port conflict on either address closes both listeners and leaves manual entry available. It stops on submission, cancellation, exit or timeout. The listener ignores returns without matching state. A denial with matching state displays the same message for automatic and pasted returns. If the provider declines access without state, press Esc. On macOS the desktop helpers are `open` and `pbcopy`. On Linux they are `xdg-open` and either `wl-copy` (Wayland) or `xclip` (X11). They are optional.

[Device code tests](../pkg/coding-agent/modes/interactive/login_device_tests.blood) use a simulated challenge and clock. They cover both entry points, waiting, slower polling, cancellation, expiration, saving a login, refresh and local logout. No provider endpoint or real account is used.

## Other account methods

**Not enabled.** Manual tokens are not account sign-in. The acceptance cases below use Pi as a reference. Confirm third-party sign-in, model access, registration and revocation policy separately with each provider. Never copy another application's client identity or credentials.

| Provider | Current `bd` input | Account flow, model scope and renewal to test | What is missing |
| --- | --- | --- | --- |
| `openai` | OpenAI API key | **Sign in with ChatGPT** → browser callback. Check Responses access, no decision models. Refresh only the registered account. Revoke on sign-out. | Approve [dynamic registration](https://developers.openai.com/siwc/token-sharing-open-source/sign-in), a stable installation UUID, verified OpenID Connect identity and scopes, [separate account records and remote revocation](https://developers.openai.com/siwc/token-sharing-open-source/profiles-and-sessions). Codex credentials and local-only logout do not suffice. |
| `anthropic` | Anthropic API key | Test **Browser login (default)** and **Copy code login (headless)** separately. For Copy code, paste the browser result **into** the terminal and bind it to the attempt. Check Claude plan limits and refresh. | [Sign in with Claude](https://platform.claude.com/docs/en/manage-claude/oauth-apps/sign-in-with-claude) alone does not grant inference access. Obtain subscription access and an approved client, redirect and copy-code contract. |
| `radius` | API key | Top-level shortcut → browser or device code. Check the organization's gateway catalog, recommended model and refresh. | Obtain [Radius](https://docs.earendil.com/radius/latest) administrator approval for a gateway client and each flow. No shortcut until account login works. |
| `github-copilot` | Manual Copilot token for the individual endpoint | Enterprise URL/domain (blank for github.com) → device code. Check the account endpoint and model list. Exchange GitHub authorization for short-lived Copilot tokens and renew them. | Confirm both a [device-enabled GitHub app](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/authorizing-oauth-apps#device-flow) and Copilot API access. |
| `google-ai-ultra` | Manual access token from an authorized client | Show [Unpaid Services terms](https://ai.google.dev/gemini-api/terms#unpaid-services) before browser sign-in. Check Ultra models and quota. Bind refresh to a protected local signing key (DPoP). Sign in again after seven days. | Obtain an approved desktop client and [Google AI plan access](https://ai.dev/connect). Protect and retire the signing key. |
| `kimi-coding` | Kimi Code API key | **Sign in with Kimi Code** → device code. Check membership models and refresh. | [Kimi Code](https://www.kimi.com/code/docs/en/) documents keys for third-party tools. Confirm a device client and membership access. |
| `meta` | Model API key | **Sign in with Meta** → device code. Exchange identity for a short-lived Muse key. Renew the key; sign in again when the identity expires. | [Meta Model API](https://dev.meta.ai/docs/overview) documents keys. Confirm a device client and permission to issue model keys. |
| `xai` | xAI API key | **Sign in with SuperGrok or X Premium** → device code. Check plan-specific models, limits and refresh. | [Grok API](https://docs.grok.com/developers/quickstart) documents keys. Confirm a device client and third-party plan access. |

For **each row**, verify that cancellation and denial preserve a working fake key or token. Test success, renewal or re-login, logout and required revocation. The old session must stop working; unrelated logins and manual entry must still work. For device flows, enter the code **on the provider's site**. Test polling, slowdown, expiry and cancellation without pasting a URL.

## Bedrock and Vertex AI

Choose **Sign in with an API key**. `bd` does not refresh these credentials or read cloud settings. Do not enter a profile name or path as a key: `bd` would send the text itself.

| Provider | Supported request | Pi settings not supported by `bd` |
| --- | --- | --- |
| `amazon-bedrock` | Bedrock bearer token without the `Bearer ` prefix. The model's catalog URL sets the AWS Region. | AWS profile or existing [AWS credential chain](https://docs.aws.amazon.com/sdkref/latest/guide/standardized-credentials.html). These need credential resolution, request signing and session renewal. |
| `google-vertex` | Vertex AI express mode API key in `x-goog-api-key` | [Application Default Credentials](https://cloud.google.com/docs/authentication/provide-credentials-adc) or service account file. These need a project, location, scoped endpoint and renewable access tokens. |

[Offline tests](../pkg/ai/login_modes_tests.blood) check literal records, request destinations, denial without fallback and rejection of unsupported settings. [Local logout](../pkg/coding-agent/core/settings.blood) leaves cloud profiles and files alone.

**Before adding either backend**, test identity, requests, expiry, renewal and logout with fake settings. In a temporary home, test migration and failed writes: preserve old `api_key` records, unrelated logins and permissions. Unknown fields can make older versions reject all of `auth.json`. Test rollback: remove or convert only the new record before downgrading. Verify that the old version reads the remaining logins and accepts a fresh key. Never delete the whole file or restore a spent token.

## Codex media authorization

**Do not send live requests or publicly release a feature until OpenAI confirms permission for that operation.** A working chat login does not establish permission for image generation, image editing or transcription. The [public Sign in with ChatGPT flow](https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations) does not support these operations through `/v1`. That restriction does not determine permission for the separate Codex backend. Published client code is not proof of permission. The software comes [without warranty](../LICENSE).

Maintainers must confirm bd's application identity and actual [OAuth flow](../pkg/ai/oauth.blood) with OpenAI. Obtain a written answer or citable documentation covering use and distribution for each operation before [external verification](development.md#codex-media-handoff). Access, plan limits and billing are unverified.

[Imagegen and dictation](bd.md#codex-images-and-dictation) use the saved `openai-codex` account and its normal refresh process, not the active chat provider's key, Pi or Codex CLI credentials. Changing accounts or signing out invalidates pending work under the old login. While a tab has an active turn with the image tool, bd blocks Codex sign-out and login replacement in other tabs. Finish or cancel that turn first. There is no fallback to another account or paid API.

- **401:** Sign in again with `/login openai-codex` if authorized. This does not replay the operation.
- **403:** Access denied. Stop and confirm permission. Do not switch credentials to retry.
- **429:** Check quota and rate limits. Do not assume the operation is free or that a failed upload consumed no quota.

## Verification and handoff

The comparison uses `@earendil-works/pi-coding-agent` 1.12.0 (`dist/modes/interactive/interactive-mode.js`, `components/login-dialog.js`, `components/oauth-selector.js`, `docs/subscriptions.md` and `docs/providers.md`) and `@earendil-works/pi-ai` 1.12.0 (`dist/auth/oauth/` and `dist/providers/`). The [AI library](ai.md) tests use fake credentials, callbacks and HTTP responses. They do not verify live access, model entitlements or billing.

An authorized account holder must separately check local and remote sign-in, cancellation, MFA if required, allowed models, renewal or re-login and logout. Send a billable request only with separate approval. Report only redacted outcomes, not credentials, sign-in or return URLs, codes or account IDs.
