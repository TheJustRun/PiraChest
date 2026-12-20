// Extracts the pure-data tables from the upstream Python sources (v1.1.3-stable-chads)
// into JSON files consumed by pirachest-core via include_str!.
// Usage: node tools/extract_data.mjs <path-to-upstream-repo>
import fs from 'node:fs';
import path from 'node:path';

const upstream = process.argv[2] || 'pirachest-upstream';
const outDir = path.resolve('assets/data');
fs.mkdirSync(outDir, { recursive: true });

const mapperSrc = fs.readFileSync(path.join(upstream, 'src/core/minerva/console_mapper.py'), 'utf8');
const variantsSrc = fs.readFileSync(path.join(upstream, 'src/core/minerva/console_variants.py'), 'utf8');

const unq = (s) => JSON.parse(s);
const STR = String.raw`"(?:[^"\\]|\\.)*"`;

function blockAfter(src, marker, open = '{', close = '}') {
  const start = src.indexOf(marker);
  if (start < 0) throw new Error('marker not found: ' + marker);
  const from = src.indexOf(open, start);
  let depth = 0;
  let inStr = false;
  for (let i = from; i < src.length; i++) {
    const c = src[i];
    if (inStr) {
      if (c === '\\') { i++; continue; }
      if (c === '"') inStr = false;
    } else if (c === '"') {
      inStr = true;
    } else if (c === open) {
      depth++;
    } else if (c === close) {
      depth--;
      if (depth === 0) return src.slice(from + 1, i);
    }
  }
  throw new Error('unterminated block for ' + marker);
}

function parseFlatDict(body) {
  const out = {};
  const re = new RegExp(`(${STR})\\s*:\\s*(${STR})`, 'g');
  let m;
  while ((m = re.exec(body))) out[unq(m[1])] = unq(m[2]);
  return out;
}

function parseStringList(body) {
  const out = [];
  const re = new RegExp(STR, 'g');
  let m;
  while ((m = re.exec(body))) out.push(unq(m[0]));
  return out;
}

const canonical = parseFlatDict(blockAfter(mapperSrc, '_CONSOLE_CANONICAL: dict[str, str] = {'));
const providers = parseFlatDict(blockAfter(mapperSrc, '_KNOWN_PROVIDERS_NORM: dict[str, str] = {'));
const dbMappers = parseFlatDict(blockAfter(mapperSrc, '_DB_CONSOLE_MAPPERS: dict[str, str] = {'));
const nonGamePrefixes = parseStringList(blockAfter(mapperSrc, '_NON_GAME_PREFIXES: frozenset[str] = frozenset({', '{', '}'));
const nonGameSubstrings = parseStringList(blockAfter(mapperSrc, '_NON_GAME_SUBSTRINGS: frozenset[str] = frozenset({', '{', '}'));

// console variants
const cfgBody = blockAfter(variantsSrc, 'CONSOLE_VARIANT_CONFIG: Dict[str, ConsoleVariantConfig] = {');
const variants = {};
const entryRe = new RegExp(
  `(${STR})\\s*:\\s*ConsoleVariantConfig\\(\\s*console=(${STR}),\\s*variants=\\[(.*?)\\],\\s*default_variant=(${STR}|None),?\\s*\\)`,
  'gs',
);
let em;
while ((em = entryRe.exec(cfgBody))) {
  variants[unq(em[1])] = {
    console: unq(em[2]),
    variants: parseStringList(em[3]),
    default_variant: em[4] === 'None' ? null : unq(em[4]),
  };
}
const genericKeywords = parseFlatDict(blockAfter(variantsSrc, '_GENERIC_VARIANT_KEYWORDS: Dict[str, str] = {'));

const files = {
  'console_canonical.json': canonical,
  'known_providers.json': providers,
  'db_console_mappers.json': dbMappers,
  'non_game_prefixes.json': nonGamePrefixes,
  'non_game_substrings.json': nonGameSubstrings,
  'console_variants.json': variants,
  'generic_variant_keywords.json': genericKeywords,
};
for (const [name, data] of Object.entries(files)) {
  fs.writeFileSync(path.join(outDir, name), JSON.stringify(data, null, 1));
  const n = Array.isArray(data) ? data.length : Object.keys(data).length;
  console.log(`${name}: ${n} entries`);
}

// Order-sensitive tables: emit as [key, value] pair lists so Rust sees the same iteration
// order as the Python dicts (needed for substring fallbacks and keyword precedence).
const pairs = {
  'known_providers_pairs.json': providers,
  'generic_variant_keywords_pairs.json': genericKeywords,
};
for (const [name, data] of Object.entries(pairs)) {
  fs.writeFileSync(path.join(outDir, name), JSON.stringify(Object.entries(data), null, 1));
  console.log(`${name}: ${Object.keys(data).length} pairs`);
}
