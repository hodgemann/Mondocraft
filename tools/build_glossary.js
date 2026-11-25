#!/usr/bin/env node
/* Which form each language file already settled for every recurring English string, read back out of locales/.

   Usage (from the repository root):
     node tools/build_glossary.js                write locales/GLOSSARY.md from locales/*.json
     node tools/build_glossary.js --out FILE     write FILE instead of locales/GLOSSARY.md ('-' prints it)
     node tools/build_glossary.js --locales DIR  read the language files from DIR instead of locales/
     node tools/build_glossary.js --keys FILE    read the English keys from FILE (one per line, a trailing
                                                 " [plural]" mark is ignored) instead of collecting them from the page

   The term list is derived at build time and never hardcoded: the page's plain (non-plural) keys that every
   full language file already holds as a plain string. Diff-only files (en-*) are not read; they hold only the
   keys where British English differs, so they settle nothing.

   A term's value is the form that file uses for the term itself; a value byte-identical to the English word is
   marked [loan]. Another form of the same term seen in that file's longer strings is listed beside it marked
   exception. Inflection, declension and derivation of the settled form are expected in every language and are
   not exceptions, so an exception row is a shortlist for a Codex or Claude review, never a defect and never a
   reason to rewrite a released file. Regenerate this after every Translate batch; it is generated, so never
   hand-edit it. */
'use strict';
const fs = require('fs'), path = require('path');
const ROOT = path.resolve(__dirname, '..');

/* Related languages whose settled forms one agent can blend by accident. Divergence between them is correct;
   recording it is what keeps a pt-BR edit from drifting into pt-PT, or a Danish form into Norwegian. */
const FAMILIES = [['pt-BR', 'pt-PT'], ['zh-Hans', 'zh-Hant'], ['da', 'nb'], ['st', 'tn'], ['xh', 'zu'],
  ['am', 'ti'], ['ha', 'yo'], ['id', 'ms'], ['af', 'nl'], ['de', 'nl']];

const norm = s => String(s).normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
// One form of one word: equal after folding, or one a prefix of the other (an inflected or compounded form).
const sameWord = (a, b) => a === b || (Math.min(a.length, b.length) >= 4 && (a.startsWith(b) || b.startsWith(a)));
const asRegex = t => new RegExp('\\b' + t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\b', 'i');
const words = s => String(s).split(/\s+/).filter(Boolean);
const tokens = s => String(s).replace(/\{\w+\}/g, ' ').split(/[^\p{L}\p{N}]+/u).filter(Boolean);
const brief = s => s.length <= 60 ? s : s.slice(0, 59).trimEnd() + '…';

function languages(dir) {
  return fs.readdirSync(dir).filter(f => f.endsWith('.json')).sort()
    .map(f => ({code: f.slice(0, -5), data: JSON.parse(fs.readFileSync(path.join(dir, f), 'utf8'))}))
    .filter(l => l.code.split('-')[0] !== 'en');
}

// The recurring terms: plain keys every full language file already holds as a plain string.
function terms(plain, langs) {
  return plain.filter(k => langs.every(l => typeof l.data[k] === 'string'));
}

// How one file renders one term: its own value for the key, plus any other form seen in its longer strings.
function renderings(data, term) {
  const primary = data[term], base = norm(primary), other = new Map();
  const add = (surface, key, how) => {
    const fold = norm(surface);
    if (!fold || sameWord(fold, base)) return;
    const g = other.get(fold) || {surface, how, keys: new Set()};
    g.keys.add(key); other.set(fold, g);
  };
  const termFold = norm(term), termRe = asRegex(term), oneWord = !/\s/.test(term);
  for (const [key, value] of Object.entries(data)) {
    if (key === '_meta' || key === term || typeof value !== 'string' || !termRe.test(key)) continue;
    const loans = tokens(value).filter(w => sameWord(norm(w), termFold));
    if (loans.length) for (const w of loans) add(w, key, 'loan');
    else if (oneWord) {
      // No loan in sight: when both strings are short and have the same number of words, the word standing
      // where the English term stands is this file's rendering of it. A guess — word order differs by language.
      const kw = words(key), vw = words(value);
      if (kw.length <= 4 && kw.length === vw.length && !/[{}]/.test(key + value)) {
        const i = kw.findIndex(w => norm(w) === termFold);
        if (i >= 0 && vw[i] && !/[{}]/.test(vw[i]) && norm(vw[i]).length >= 3) add(vw[i], key, 'position');
      }
    }
  }
  return {primary, exceptions: [...other.values()]
    .sort((a, b) => b.keys.size - a.keys.size || (norm(a.surface) < norm(b.surface) ? -1 : 1))};
}

// Terms of art, for the sibling comparison: a key that also occurs inside other keys' English text.
function recurring(plain) {
  return plain.filter(k => plain.some(o => o !== k && asRegex(k).test(o)));
}

function build({dir = path.join(ROOT, 'locales'), plain}) {
  const langs = languages(dir), list = terms(plain, langs);
  const settled = new Map(langs.map(l => [l.code, new Map(list.map(t => [t, renderings(l.data, t)]))]));
  const out = ['# Mondocraft translation glossary', '',
    `Generated by \`node tools/build_glossary.js\` from the ${langs.length} full language files in \`locales/\`.`,
    'Never hand-edit it, and never rewrite a language file to match it: this file records what the language',
    'files already say. Regenerate it after every `Translate …` batch.', '',
    `${list.length} terms, derived at build time: the English keys every full language file holds as a plain`,
    'string. Read your language\'s section before writing any language file.', '',
    '- `English -> value` is the form that file uses for the term itself. `[loan]` marks a value byte-identical',
    '  to the English word.',
    '- `exception "form" (…)` is another form of that term the same file uses elsewhere. Inflection and',
    '  derivation of the settled form are expected and are not listed, so an exception is a shortlist for a',
    '  Codex or Claude review, not a defect. `(n keys: …)` counts the other strings holding the English word;',
    '  `(word position in: …)` is a guess from two short strings that line up word for word — look, don\'t fix.'];
  for (const l of langs) {
    const meta = l.data._meta || {};
    out.push('', `## ${l.code}${meta.english ? ` — ${meta.english}` : ''}${meta.name ? ` (${meta.name})` : ''}`, '');
    for (const t of list) {
      const r = settled.get(l.code).get(t);
      const loan = r.primary === t ? ' [loan]' : '';
      const ex = r.exceptions.map(e => `"${e.surface}" (${e.how === 'loan'
        ? `${e.keys.size} ${e.keys.size === 1 ? 'key' : 'keys'}: ${brief([...e.keys][0])}` : `word position in: ${brief([...e.keys][0])}`})`).join('; ');
      out.push(`- ${t} -> ${r.primary}${loan}${ex ? ` · exception ${ex}` : ''}`);
    }
  }
  const shared = recurring(list);
  out.push('', '## Sibling languages', '',
    'Divergence between related languages is correct. It is recorded so one agent does not blend two',
    `languages' settled forms while editing one of them. Compared over the ${shared.length} terms that also`,
    'occur inside other English strings, using each file\'s own value for the term.');
  for (const [a, b] of FAMILIES) {
    if (!settled.has(a) || !settled.has(b)) continue;
    const diff = shared.filter(t => settled.get(a).get(t).primary !== settled.get(b).get(t).primary);
    out.push('', `### ${a} / ${b} — ${shared.length - diff.length} of ${shared.length} settled values identical`, '');
    if (!diff.length) { out.push('No settled term differs between them.'); continue; }
    for (const t of diff) out.push(`- ${t}: ${a} "${settled.get(a).get(t).primary}" | ${b} "${settled.get(b).get(t).primary}"`);
  }
  return out.join('\n') + '\n';
}

if (require.main === module) {
  const argv = process.argv.slice(2), flag = {};
  for (let i = 0; i < argv.length; i += 2) {
    if (!argv[i + 1]) { console.error(`missing value for ${argv[i]}`); process.exit(2); }
    flag[argv[i]] = argv[i + 1];
  }
  const unknown = Object.keys(flag).filter(f => !['--out', '--locales', '--keys'].includes(f));
  if (unknown.length) { console.error(`unknown option ${unknown.join(' ')}`); process.exit(2); }
  const dir = flag['--locales'] || path.join(ROOT, 'locales');
  const plain = flag['--keys']
    ? fs.readFileSync(flag['--keys'], 'utf8').split('\n').map(l => l.replace(/\r$/, '').replace(/ \[plural\]$/, '').trim()).filter(Boolean)
    : require('./i18n.js').keys().plain;
  const text = build({dir, plain});
  if (flag['--out'] === '-') process.stdout.write(text);
  else {
    const out = flag['--out'] || path.join(dir, 'GLOSSARY.md');
    fs.writeFileSync(out, text);
    console.log(`${out}: ${languages(dir).length} languages, ${text.split('\n').length} lines`);
  }
}

module.exports = {build, languages, terms, renderings, recurring, FAMILIES};
