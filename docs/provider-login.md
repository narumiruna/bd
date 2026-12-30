# Provider account sign-in

`bd` supports browser sign-in for **OpenRouter** and **OpenAI Codex**. This table compares the account methods in Pi 1.12.0 with `bd`. The protocol column describes Pi, not permission to use Pi's client. **Blocked** means `bd` lacks a confirmed authorization path for that service. A manual token is not interactive sign-in.

| Provider | In `bd` | Account protocol and model access | Requirement for account sign-in |
| --- | --- | --- | --- |
| `anthropic` | API key | Browser callback, token refresh; Claude plan limits | **Blocked.** [Sign in with Claude](https://platform.claude.com/docs/en/manage-claude/oauth-apps/sign-in-with-claude) alone does not grant inference access. Obtain Anthropic approval for third-party subscription access and a client with an approved redirect. Do not reuse Claude Code credentials. |
| `github-copilot` | Manual Copilot token for the individual endpoint | Device code; exchange GitHub authorization for short-lived Copilot tokens. The account determines the endpoint and model list. | **Blocked.** A [device-enabled GitHub app](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/authorizing-oauth-apps#device-flow) alone does not establish Copilot API access. Confirm both with GitHub. |
| `google-ai-ultra` | Manual access token from an authorized client | Browser loopback callback; refresh bound to a local signing key (DPoP). Sign in again after seven days. Ultra models and quota only. | **Blocked.** Obtain an approved desktop client for `bd` and [Google AI plan access](https://ai.dev/connect). Protect the signing key. |
| `kimi-coding` | Kimi Code API key | Device code, token refresh; Kimi Code membership models | **Blocked.** [Kimi Code](https://www.kimi.com/code/docs/en/) documents an API key for third-party tools. Confirm a device client for `bd` with Kimi. |
| `meta` | Model API key | Device code; exchange identity for a short-lived model key. Sign in again when the identity expires. | **Blocked.** The [Meta Model API](https://dev.meta.ai/docs/overview) documents keys. Confirm a device client and permission to issue Muse model keys with Meta. |
| `openai` | OpenAI API key | ChatGPT browser loopback callback, issued client ID and refresh token; no decision models under that grant | **Not implemented.** [Open-source sign-in](https://developers.openai.com/siwc/token-sharing-open-source/sign-in) uses dynamic registration. `bd` still needs a stable installation UUID, a loopback listener, verified OpenID Connect identity and scopes, and [separate account registrations and token revocation](https://developers.openai.com/siwc/token-sharing-open-source/profiles-and-sessions). A local-only logout is insufficient. |
| `openai-codex` | Existing browser sign-in | Browser callback and rotating refresh token; [Codex plan limits](https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan) | Existing Codex client and redirect only. This does not authorize `openai` API requests or establish [media permissions](#codex-media-authorization). |
| `openrouter` | Browser sign-in or API key | Browser callback yields an API key. No refresh token. Key restrictions apply. | [OpenRouter OAuth](https://openrouter.ai/docs/guides/overview/auth/oauth) supports a localhost callback with proof of key ownership (PKCE, S256). No pre-registered client required. |
| `radius` | API key, no account shortcut | Browser callback or device code, token refresh; gateway-specific organization catalog and recommended model | **Blocked.** Ask the [Radius](https://docs.earendil.com/radius/latest) administrator to approve a `bd` gateway client and its redirect or device flow. |
| `xai` | xAI API key | Device code and token refresh; SuperGrok or X Premium plan limits | **Blocked.** The [Grok API](https://docs.grok.com/developers/quickstart) documents keys. Confirm third-party plan access and a device client with xAI. |

## Sign in and renew access

1. Run `/login openrouter` and choose account sign-in, or run `/login openai-codex`. Open the displayed URL in your browser.
2. After you approve access, paste the **full** final URL into the hidden field, even if the browser cannot load the page. `bd` does not start a web server. It checks the pending sign-in state and the exact redirect: `http://localhost:1455/openrouter/callback` for OpenRouter or `http://localhost:1455/auth/callback` for Codex. Do not share the URL. Cancel with Esc before submitting it.
3. Use `/model` to change the destination. A stored credential or listed model does not prove access. `bd` uses its [local catalog](ai-models.md), not Pi's per-key OpenRouter `/models/user` limits, pricing or filtering.

Both OpenRouter methods store one API key for `openrouter`. If the key expires or is revoked, sign in again. Replace manually supplied tokens yourself. Codex refresh must return the same account ID. If rotation fails, sign in again instead of retrying a possibly spent refresh token. `/logout` removes a local record only. Revoke access at the provider.

## Codex media authorization

**Do not send live requests or publicly release a feature until OpenAI confirms permission for that operation.** A working chat login does not establish permission for image generation, image editing or transcription. The [public Sign in with ChatGPT flow](https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations) does not support these operations through `/v1`. That restriction does not determine permission for the separate Codex backend. Published client code is not proof of permission. The software comes [without warranty](../LICENSE).

Maintainers must confirm bd's application identity and actual [OAuth flow](../pkg/ai/oauth.blood) with OpenAI. Obtain a written answer or citable documentation covering use and distribution for each operation before [external verification](development.md#codex-media-handoff). Access, plan limits and billing are unverified.

[Imagegen and dictation](bd.md#codex-images-and-dictation) use the saved `openai-codex` account and its normal refresh process, not the active chat provider's key, Pi or Codex CLI credentials. Changing accounts or signing out invalidates pending work under the old login. While a tab has an active turn with the image tool, bd blocks Codex sign-out and login replacement in other tabs. Finish or cancel that turn first. There is no fallback to another account or paid API.

- **401:** Sign in again with `/login openai-codex` if authorized. This does not replay the operation.
- **403:** Access denied. Stop and confirm permission. Do not switch credentials to retry.
- **429:** Check quota and rate limits. Do not assume the operation is free or that a failed upload consumed no quota.

## Verification and handoff

The protocol comparison uses `pi-ai` 1.12.0 `dist/auth/oauth/` and `dist/providers/`, and `pi-coding-agent` 1.12.0 `docs/subscriptions.md` and `docs/providers.md`. The [AI library](ai.md) tests use fake callbacks, credentials and HTTP responses. No live account, model entitlement or billing behavior was verified.

For `openai`, maintainers must first approve a trusted identity-token verifier, storing multiple account registrations, and a remote revocation request at sign-out. No such changes are required to use an OpenAI API key.

For blocked rows, maintainers must confirm provider terms and obtain authorization for `bd` before enabling a method. Never copy another application's client identity. An authorized account holder must separately verify the browser or device flow, model access, a minimal billable request if approved, renewal or re-login, and local logout. Report only redacted results, not credentials, callback URLs or account IDs.
