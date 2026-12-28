import assert from 'node:assert/strict';
import { readFileSync, writeFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const args = process.argv.slice(2);
const paths = args.filter(arg => arg !== '--check');
assert(paths.length <= 1 && !paths[0]?.startsWith('-'), 'Usage: node scripts/ai-catalog.mjs [pi-ai-directory] [--check]');
const root = pathToFileURL(resolve(paths[0] ?? 'node_modules/@earendil-works/pi-ai') + '/');
const pkg = JSON.parse(readFileSync(new URL('package.json', root)));
assert.equal(pkg.name, '@earendil-works/pi-ai');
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
function selectableEfforts(m) {
    if (m.type !== 'chat' || !m.reasoning) return [];
    const levels = getSupportedThinkingLevels(m).filter(level => ['low', 'medium', 'high', 'xhigh'].includes(level));
    if (m.api === 'bedrock-converse-stream' && !m.id.includes('anthropic.claude') && !m.id.includes('gpt-')) {
        return levels.filter(level => m.thinkingLevelMap?.[level]);
    }
    if (m.api === 'google-generative-ai' && m.compat?.thinkingConfig === 'budget' && !m.id.includes('2.5-')) return [];
    if (m.compat?.supportsReasoningEffort === false) {
        if (m.api !== 'openai-completions') return [];
        if (m.compat.thinkingTokenBudgetField === 'thinking_budget' || m.compat.thinkingFormat === 'openrouter') return levels;
        if (['deepseek', 'zai', 'baseten', 'qwen', 'together'].includes(m.compat.thinkingFormat)) {
            return levels.filter(level => level === 'high');
        }
        return [];
    }
    return levels;
}

function row(m) {
    assert(m.id && m.name && m.api);
    assert(m.baseUrl.startsWith('https://') || (m.provider === 'azure' && m.baseUrl === ''));
    const compat = Object.fromEntries(flags.filter(key => key in (m.compat ?? {})).map(key => [key, m.compat[key]]));
    if (m.thinkingLevelMap) compat.thinkingLevelMap = m.thinkingLevelMap;
    if (m.type === 'classifier') compat.maxImages = m.inputLimits?.images?.maxPerRequest;
    const profile = JSON.stringify(compat);
    if (!profiles.has(profile)) profiles.set(profile, profiles.size);
    const efforts = selectableEfforts(m);
    const line = JSON.stringify({
        id: m.id, name: m.name, api: m.api, base_url: m.baseUrl, context_window: m.contextWindow ?? 0,
        max_tokens: m.maxTokens ?? 0, reasoning: m.reasoning || undefined, images: m.input.includes('image') || undefined,
        text_input: m.input.includes('text') ? undefined : false, text_output: m.type === 'chat' || m.output?.includes('text') || undefined,
        efforts: efforts.length ? efforts : undefined, profile: profiles.get(profile),
    });
    assert(!/[\\$]|"""/u.test(line), `Cannot embed ${m.provider}/${m.id}`);
    return line;
}

const source = [
    'namespace ai', '', `pub const CATALOG_VERSION: str = "${pkg.version}"`, '', '@derive(Copy, Eq, Show)',
    'pub enum Provider {', ...variants.map(v => `    ${v}`), '}', '',
    'pub fn providers() -> Vec<Provider> {', '    [', ...variants.map(v => `        .${v},`), '    ]', '}', '',
    'pub fn Provider.id(p: Provider) -> str {', '    match p {',
    ...providers.map(p => `        .${variant(p)} => "${p}"`), '    }', '}', '',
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
