import assert from 'node:assert/strict';
import { readFileSync, writeFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { priceProfile } from './ai-prices.mjs';

const args = process.argv.slice(2);
const paths = args.filter(arg => arg !== '--check');
assert(paths.length <= 1 && !paths[0]?.startsWith('-'), 'Usage: node scripts/ai-catalog.mjs [pi-ai-directory] [--check]');
const root = pathToFileURL(resolve(paths[0] ?? 'node_modules/@earendil-works/pi-ai') + '/');
const pkg = JSON.parse(readFileSync(new URL('package.json', root)));
assert.equal(pkg.name, '@earendil-works/pi-ai');
assert.equal(pkg.version, '1.12.0');
const pi = await import(new URL('dist/providers/all.js', root));
const { getSupportedThinkingLevels } = await import(new URL('dist/models.js', root));
const providers = pi.getBuiltinProviders();
const catalogs = { Chat: pi.getBuiltinModels, Image: pi.getBuiltinImageModels, Classifier: pi.getBuiltinClassifierModels };
const names = { openai: 'OpenAI', ai: 'AI', xai: 'XAI', github: 'GitHub', deepseek: 'DeepSeek', openrouter: 'OpenRouter', opencode: 'OpenCode', moonshotai: 'MoonshotAI' };
const variant = id => id.split('-').map(s => names[s] ?? s[0].toUpperCase() + s.slice(1)).join('');
const variants = providers.map(variant);
assert.equal(new Set(variants).size, providers.length);
const flags = [
    'thinkingFormat', 'supportsReasoningEffort', 'requiresReasoningContentOnAssistantMessages',
    'supportsUsageInStreaming', 'supportsStrictMode', 'maxTokensField', 'zaiToolStream',
    'thinkingTokenBudgetField', 'forceAdaptiveThinking', 'thinkingConfig', 'requiresToolCallId',
    'imageInput', 'sendImageOptInHeader',
];
const profiles = new Map();
const coverage = new Map(['off', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max'].map(level => [level, { pi: 0, bd: 0 }]));
function selectable(m, level) {
    const compat = m.compat ?? {};
    const mapped = m.thinkingLevelMap?.[level];
    if (level === 'minimal' && mapped === 'low') return false;
    if (m.api === 'bedrock-converse-stream') {
        const claude = m.id.includes('anthropic.claude');
        if (!claude && !m.id.includes('gpt-')) return typeof mapped === 'string';
        if (level === 'off') return false;
        return level !== 'minimal' || (claude && !m.thinkingLevelMap);
    }
    if (m.api === 'anthropic-messages' && compat.forceAdaptiveThinking && level === 'minimal') return mapped === 'minimal';
    if (m.api === 'google-generative-ai' && compat.thinkingConfig === 'budget') {
        return m.id.includes('2.5-flash') || (m.id.includes('2.5-pro') && level !== 'off');
    }
    if (m.api === 'pi-messages') return level !== 'off';
    if (m.api !== 'openai-completions') return compat.supportsReasoningEffort !== false;
    if (compat.thinkingFormat === 'openrouter') return true;
    const toggle = ['deepseek', 'zai', 'baseten', 'qwen', 'together'].includes(compat.thinkingFormat);
    if (level === 'off') return toggle || (compat.supportsReasoningEffort !== false && typeof mapped === 'string');
    return compat.supportsReasoningEffort !== false || compat.thinkingTokenBudgetField === 'thinking_budget' || (toggle && level === 'high');
}

function row(m) {
    assert(m.id && m.name && m.api);
    assert(m.baseUrl.startsWith('https://') || (m.provider === 'azure' && m.baseUrl === ''));
    const compat = Object.fromEntries(flags.filter(key => key in (m.compat ?? {})).map(key => [key, m.compat[key]]));
    if (m.thinkingLevelMap) compat.thinkingLevelMap = m.thinkingLevelMap;
    if (m.type === 'classifier') compat.maxImages = m.inputLimits?.images?.maxPerRequest;
    const profile = JSON.stringify(compat);
    if (!profiles.has(profile)) profiles.set(profile, profiles.size);
    const efforts = [];
    if (m.type === 'chat' && m.reasoning) {
        for (const level of getSupportedThinkingLevels(m)) {
            const count = coverage.get(level);
            count.pi++;
            if (!selectable(m, level)) continue;
            efforts.push(level);
            count.bd++;
        }
    }
    const line = JSON.stringify({
        id: m.id, name: m.name, api: m.api, base_url: m.baseUrl, context_window: m.contextWindow ?? 0,
        max_tokens: m.maxTokens ?? 0, reasoning: m.reasoning || undefined, images: m.input.includes('image') || undefined,
        text_input: m.input.includes('text') ? undefined : false, text_output: m.type === 'chat' || m.output?.includes('text') || undefined,
        efforts: efforts.length ? efforts : undefined, profile: profiles.get(profile),
        price: m.type === 'chat' ? priceProfile(m.cost) : undefined,
    });
    assert(!/[\\$]|"""/u.test(line), `Cannot embed ${m.provider}/${m.id}`);
    return line;
}

const source = [
    'namespace ai', '', `pub const CATALOG_VERSION: str = "${pkg.version}"`, '', '@derive(Copy, Eq, Show)',
    'pub enum Provider {', ...variants.map(v => `    ${v}`), '    LlamaCpp', '}', '',
    'pub fn providers() -> Vec<Provider> {', '    [', ...variants.map(v => `        .${v},`), '    ]', '}', '',
    'pub fn Provider.id(p: Provider) -> str {', '    match p {',
    ...providers.map(p => `        .${variant(p)} => "${p}"`), '        .LlamaCpp => "llama.cpp"', '    }', '}', '',
    'priv fn catalog(p: Provider, kind: ModelKind) -> str {', '    match (p, kind) {',
];
const inventory = [`# Built-in models in pi-ai ${pkg.version}`, '',
    'The [AI library](ai.md) uses this offline snapshot. Select a count to see the model IDs, names, APIs and limits in the generated catalog. Each provider and operation has its own IDs. A model can appear in more than one list.', '',
    '| Provider | Chat | Image | Classifier | APIs |', '| --- | ---: | ---: | ---: | --- |'];
const totals = [0, 0, 0];
for (const p of providers) {
    const counts = [];
    const apis = new Set();
    for (const [kind, get] of Object.entries(catalogs)) {
        const models = get(p);
        totals[counts.length] += models.length;
        const start = source.length + 2;
        counts.push(models.length ? `[${models.length}](../pkg/ai/catalog.blood#L${start}-L${start + models.length - 1})` : '0');
        if (!models.length) continue;
        for (const m of models) apis.add(`\`${m.api}\``);
        assert.equal(new Set(models.map(m => m.id)).size, models.length);
        assert(models.every(m => m.provider === p && m.type === kind.toLowerCase()));
        source.push(`        (.${variant(p)}, .${kind}) => """`, ...models.map(m => `        ${row(m)}`), '        """');
    }
    inventory.push(`| \`${p}\` | ${counts.join(' | ')} | ${[...apis].join(', ') || '—'} |`);
}
inventory.push(`| **${providers.length} providers** | **${totals.join('** | **')}** | |`);
inventory.push('', '## Reasoning levels', '',
    'Counts cover reasoning-capable chat rows only. The first column of counts uses `getSupportedThinkingLevels` from pi-ai. The second uses `Model.efforts` in bd. Each selectable level changes the request relative to the provider default (`.None`) and the other levels. These counts do not verify account access or server behavior.', '',
    '| Level | pi-ai | bd |', '| --- | ---: | ---: |',
    ...Array.from(coverage, ([level, { pi, bd }]) => `| \`${level}\` | ${pi} | ${bd} |`), '',
    '- bd omits aliases such as `minimal` mapped to `low` on Codex, adaptive Claude and Bedrock GPT. A switch without an effort control offers `high` for enabled and `off` only where the adapter can send it.',
    '- Radius, Bedrock Claude and GPT, and some Completions models cannot distinguish `off` from an omitted field. Bedrock families without a known effort field have no choices.',
    '- Gemini 2.5 Pro requires a nonzero thinking budget. Models that use only a dynamic budget do not offer fixed levels.',
    '- For budget-based Anthropic Messages, bd reserves answer space and scales lower budgets on small models. It keeps a separate 32,768-token `xhigh` budget on Vercel AI Gateway models that advertise `xhigh`; pi-ai uses the `high` budget there.');
source.push('        _ => ""', '    }', '}', '', 'priv fn compatibility(profile: u64) -> str {', '    match profile {');
for (const [profile, id] of profiles) {
    assert(!profile.includes('"#'));
    source.push(`        ${id} => r#"${profile}"#`);
}
source.push('        _ => "{}"', '    }', '}');
for (const [path, lines] of [['pkg/ai/catalog.blood', source], ['docs/ai-models.md', inventory]]) {
    const file = new URL(`../${path}`, import.meta.url);
    const content = lines.join('\n') + '\n';
    if (args.includes('--check')) assert(readFileSync(file, 'utf8') === content, `Out of date: ${path}`);
    else writeFileSync(file, content);
}
console.log(`${pkg.name} ${pkg.version}: ${providers.length} providers, ${totals[0]} chat, ${totals[1]} image, ${totals[2]} classifier`);
