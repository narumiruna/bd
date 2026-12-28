import assert from 'node:assert/strict';
import { readFileSync, writeFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const profiles = new Map();

export function priceProfile(cost) {
    if (!cost || !cost.input || !cost.output) return undefined;
    const rates = [cost, ...(cost.tiers ?? [])].map((tier, i) => {
        const threshold = i ? tier.inputTokensAbove : 0;
        assert(Number.isSafeInteger(threshold) && threshold >= 0);
        const values = [tier.input, tier.output, tier.cacheRead, tier.cacheWrite];
        assert(values.every(n => Number.isFinite(n) && n >= 0));
        return [threshold, ...values];
    }).sort(([a], [b]) => b - a);
    assert.equal(new Set(rates.map(([threshold]) => threshold)).size, rates.length);
    const key = JSON.stringify(rates);
    if (!profiles.has(key)) profiles.set(key, profiles.size + 1);
    return profiles.get(key);
}

function schedule(rates) {
    const tuple = values => `(${values.map(n => Number.isInteger(n) ? n.toFixed(1) : n).join(', ')})`;
    return rates.reduceRight((base, [threshold, ...values]) => threshold
        ? `if input > ${threshold} { ${tuple(values)} } else { ${base} }`
        : tuple(values), '');
}

async function generate() {
    const args = process.argv.slice(2);
    const paths = args.filter(arg => arg !== '--check');
    assert(paths.length <= 1 && !paths[0]?.startsWith('-'), 'Usage: node scripts/ai-prices.mjs [pi-ai-directory] [--check]');
    const root = pathToFileURL(resolve(paths[0] ?? 'node_modules/@earendil-works/pi-ai') + '/');
    const pkg = JSON.parse(readFileSync(new URL('package.json', root)));
    assert.equal(pkg.name, '@earendil-works/pi-ai');
    assert.equal(pkg.version, '1.12.0');
    const pi = await import(new URL('dist/providers/all.js', root));
    const models = pi.getBuiltinProviders().flatMap(p => pi.getBuiltinModels(p));
    const prices = models.map(m => priceProfile(m.cost));
    const lines = [
        'namespace ai', '', `priv const PRICE_VERSION: str = "${pkg.version}"`, '',
        'priv fn price_rates(profile: u64, input: u64) -> (f64, f64, f64, f64) {', '    match profile {',
    ];
    for (const [key, id] of profiles) lines.push(`        ${id} => ${schedule(JSON.parse(key))}`);
    lines.push('        _ => (0.0, 0.0, 0.0, 0.0)', '    }', '}', '');
    const file = new URL('../pkg/ai/prices.blood', import.meta.url);
    const content = lines.join('\n');
    if (args.includes('--check')) {
        assert(readFileSync(file, 'utf8') === content, 'Out of date: pkg/ai/prices.blood');
        const catalog = readFileSync(new URL('../pkg/ai/catalog.blood', import.meta.url), 'utf8');
        assert(catalog.includes(`pub const CATALOG_VERSION: str = "${pkg.version}"`));
        const blocks = catalog.matchAll(/, \.Chat\) => """\n([\s\S]*?)\n +"""/gu);
        const rows = [...blocks].flatMap(([, block]) => block.split('\n').map(line => JSON.parse(line)));
        assert.deepEqual(rows.map(m => [m.id, m.price]), models.map((m, i) => [m.id, prices[i]]), 'Out of date: pkg/ai/catalog.blood');
    } else writeFileSync(file, content);
    console.log(`${pkg.name} ${pkg.version}: ${prices.filter(Boolean).length}/${models.length} priced chat models, ${profiles.size} price profiles`);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) await generate();
