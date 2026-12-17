#!/usr/bin/env node
/* The page's translatable text, and a check of every language file against it.

   Usage (from the repository root):
     node tools/i18n.js                 list every English key, one per line (plural keys marked "[plural]")
     node tools/i18n.js --json          the keys as a JSON object {key: ""} (plural keys: {one: "", other: ""}), to start a language
     node tools/i18n.js --check         check locales/*.json: {placeholders} and plural forms must be right (exit 1 if not);
                                        missing keys (shown in English) and keys the page no longer uses are counted
     node tools/i18n.js --prune         remove keys the page no longer uses from every language file
                                        (obsolete keys are kept for possible later reuse: prune only when the user asks)
     node tools/i18n.js --missing CODE  the keys locales/CODE.json lacks, as JSON, to fill in
     node tools/i18n.js --numbered      every key with a number, for writing a language as numbered lines
     node tools/i18n.js --import CODE FILE
                                        write locales/CODE.json from FILE: line "0<TAB>{_meta JSON}", then "N<TAB>text"
                                        per --numbered key; a plural key's text may be a JSON object such as {"one":"…","other":"…"}
     node tools/i18n.js --merge FILE    add translations to existing language files from FILE, a JSON object
                                        {CODE: {key: text}}; keys the page does not use are refused, files keep key order

   Keys come from t('…') and tn(n, '…', '…') calls in ui_core.js and index.html, and from the static page text
   (text, title, placeholder, aria-label) in index.html. A tn() key is its second (plural) text.
   A language may leave keys out: they show in English until filled in, so new or reworded page text never blocks a
   change. Fill them later with --missing CODE (English variants, en-*, list only the strings that differ). */
'use strict';
const fs = require('fs'), path = require('path');
const ROOT = path.resolve(__dirname, '..');
const read = f => fs.readFileSync(path.join(ROOT, f), 'utf8');
const EXTRA = ['Mondocraft version'];   // text server.py writes into the page

/* Image and video option labels come from the provider modules and pass through t() in optionsHTML: every
   dict(key="…", label="…") in providers/*.py. An option whose label varies (BFL's safety maximum) also carries
   label_key="… {n} …", which is the key instead. WaveSpeed's catalog videos build labels from field names
   (_catalog_video): the names in its `for name in (…)` list that the saved video_catalog.json offers as a
   boolean or a choice. */
function optionLabels() {
  const out = new Set(), dir = path.join(ROOT, 'providers');
  for (const f of fs.readdirSync(dir).filter(f => f.endsWith('.py')).sort()) {
    const src = read(`providers/${f}`);
    for (const m of src.matchAll(/\bkey=["']\w+["'],\s*label=(f?)("[^"\n]*"|'[^'\n]*')(?:,\s*label_key=("[^"\n]*"|'[^'\n]*'))?/g))
      if (m[3]) out.add(unquote(m[3])); else if (!m[1]) out.add(unquote(m[2]));
    for (const m of src.matchAll(/\bhelp_key=(?:"([^"\n]*)"|'([^'\n]*)')/g)) out.add(m[1] ?? m[2]);
  }
  const ws = read('providers/wavespeed.py'), list = /controls = \[\]\s*for name in \(([^)]*)\)/.exec(ws);
  if (!list) throw new Error('providers/wavespeed.py: the catalog video control list (_catalog_video) was not found');
  const names = [...list[1].matchAll(/"(\w+)"/g)].map(m => m[1]);
  for (const spec of Object.values(JSON.parse(read('providers/video_catalog.json'))))
    for (const entry of Object.values(spec.endpoints || {})) for (const name of names) {
      const prop = (entry.fields || {})[name];
      if (prop && (prop.type === 'boolean' || prop.enum)) { const l = name.replaceAll('_', ' '); out.add(l[0].toUpperCase() + l.slice(1).toLowerCase()); }
    }
  return out;
}

const LIT = String.raw`'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*"`;
const unquote = lit => Function(`return ${lit}`)();
const decode = s => s.replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"');
const wanted = s => /\p{L}/u.test(s) && !/^https?:/.test(s);

function keys() {
  const plain = new Set([...EXTRA, ...optionLabels()]), plural = new Map();
  // Meshy option labels/help come from the saved provider schemas. These fields
  // match _meshy_models; the other inputs use static page keys.
  for (const [id, entry] of Object.entries(JSON.parse(read('providers/meshy_catalog.json')))) {
    const handled = new Set(['prompt','image','images','seed','negative_prompt','model',
      ...(id.endsWith('text-to-3d') || id.endsWith('retexture') ? ['texture_image'] : [])]);
    for (const [name, prop] of Object.entries(entry.api_schema.api_schemas[0].request_schema.properties)) {
      if (handled.has(name)) continue;
      const label = name.replaceAll('_',' '); plain.add(label[0].toUpperCase()+label.slice(1));
      if (prop.type !== 'boolean' && prop.description) plain.add(prop.description);
      for (const choice of prop.enum || []) if (typeof choice === 'string' && !/^\d/.test(choice)) plain.add(choice);
    }
  }
  // The other WaveSpeed 3D schemas (_ws_3d_models): image inputs are the uploader fields, the rest are options.
  for (const entry of Object.values(JSON.parse(read('providers/wavespeed_3d_catalog.json')))) {
    const handled = new Set(['prompt','seed','negative_prompt','model']);
    for (const [name, prop] of Object.entries(entry.api_schema.api_schemas[0].request_schema.properties)) {
      if (handled.has(name) || ['uploader','uploaders'].includes(prop['x-ui-component'])) continue;
      const label = name.replaceAll('_',' '); plain.add(label[0].toUpperCase()+label.slice(1));
      if (prop.type !== 'boolean' && prop.description) plain.add(prop.description);
      for (const choice of prop.enum || []) if (typeof choice === 'string' && !/^\d/.test(choice)) plain.add(choice);
    }
  }
  const html = read('index.html'), code = read('ui_core.js') + '\n' + html.slice(html.indexOf('<script>'));
  for (const m of code.matchAll(new RegExp(String.raw`(?<![\w.$])(?:Core\.)?t\(\s*(${LIT})`, 'g'))) plain.add(unquote(m[1]));
  for (const m of code.matchAll(new RegExp(String.raw`(?<![\w.$])(?:Core\.)?tn\([^,]+,\s*(${LIT})\s*,\s*(${LIT})`, 'g')))
    plural.set(unquote(m[2]), unquote(m[1]));
  const bodyStart = html.indexOf('<body>');
  const body = html.slice(bodyStart, html.indexOf('<script', bodyStart));
  for (const m of body.matchAll(/>([^<]+)</g)) { const s = decode(m[1]).trim(); if (wanted(s)) plain.add(s); }
  for (const m of body.matchAll(/\s(?:data-tooltip|title|placeholder|aria-label)="([^"]*)"/g)) { const s = decode(m[1]).trim(); if (wanted(s)) plain.add(s); }
  for (const k of plural.keys()) plain.delete(k);
  return {plain: [...plain].sort(), plural};
}

const holes = s => [...String(s).matchAll(/\{(\w+)\}/g)].map(m => m[1]).sort().join(',');
const CATEGORIES = new Set(['zero', 'one', 'two', 'few', 'many', 'other']);

function check() {
  const {plain, plural} = keys(), all = new Set([...plain, ...plural.keys()]), problems = [], missing = {}, unknown = {};
  const dir = path.join(ROOT, 'locales');
  const files = fs.existsSync(dir) ? fs.readdirSync(dir).filter(f => f.endsWith('.json')).sort() : [];
  for (const f of files) {
    const code = f.slice(0, -5), partial = code.split('-')[0] === 'en';
    let data;
    try { data = JSON.parse(fs.readFileSync(path.join(dir, f), 'utf8')); } catch (e) { problems.push(`${f}: ${e.message}`); continue; }
    const meta = data._meta || {};
    if (!meta.name || !meta.english) problems.push(`${f}: _meta needs name and english`);
    if (meta.dir && !['ltr', 'rtl'].includes(meta.dir)) problems.push(`${f}: _meta.dir must be ltr or rtl`);
    let rules; try { rules = new Intl.PluralRules(code); } catch { problems.push(`${f}: ${code} is not a language tag`); continue; }
    for (const [k, v] of Object.entries(data)) {
      if (k === '_meta') continue;
      if (!all.has(k)) { (unknown[code] ||= []).push(k); continue; }
      const want = holes(k);
      if (typeof v === 'string') {
        if (!v.trim()) problems.push(`${f}: empty text for ${JSON.stringify(k)}`);
        else if (holes(v) !== want) problems.push(`${f}: placeholders {${holes(v)}} should be {${want}} in ${JSON.stringify(k)}`);
      } else if (v && typeof v === 'object' && plural.has(k)) {
        const forms = Object.keys(v);
        if (!forms.includes('other')) problems.push(`${f}: plural ${JSON.stringify(k)} needs "other"`);
        for (const c of forms) if (!CATEGORIES.has(c)) problems.push(`${f}: plural ${JSON.stringify(k)} has unknown form "${c}"`);
        for (const c of rules.resolvedOptions().pluralCategories) if (!(c in v)) problems.push(`${f}: plural ${JSON.stringify(k)} needs "${c}"`);
        for (const c of forms) if (holes(v[c]).split(',').filter(x => x !== 'n').join(',') !== want.split(',').filter(x => x !== 'n').join(','))
          problems.push(`${f}: placeholders in the "${c}" form of ${JSON.stringify(k)} should be {${want}}`);
      } else problems.push(`${f}: ${JSON.stringify(k)} needs text${plural.has(k) ? ' or plural forms' : ''}`);
    }
    if (!partial) for (const k of all) if (!(k in data)) (missing[code] ||= []).push(k);
  }
  return {problems, missing, unknown, files: files.length, keys: all.size};
}

if (require.main === module) {
  const arg = process.argv[2], {plain, plural} = keys();
  if (arg === '--check') {
    const r = check();
    for (const p of r.problems) console.log(p);
    for (const [c, ks] of Object.entries(r.missing)) console.log(`${c}: ${ks.length} keys show in English (fill with --missing ${c})`);
    for (const [c, ks] of Object.entries(r.unknown)) console.log(`${c}: ${ks.length} keys the page no longer uses (kept on purpose; --prune only on request)`);
    console.log(`${r.files} language files, ${r.keys} keys, ${r.problems.length} problems`);
    process.exit(r.problems.length ? 1 : 0);
  } else if (arg === '--prune') {
    const all = new Set([...plain, ...plural.keys()]), dir = path.join(ROOT, 'locales');
    for (const f of fs.readdirSync(dir).filter(f => f.endsWith('.json'))) {
      const data = JSON.parse(fs.readFileSync(path.join(dir, f), 'utf8'));
      const kept = Object.fromEntries(Object.entries(data).filter(([k]) => k === '_meta' || all.has(k)));
      if (Object.keys(kept).length !== Object.keys(data).length) {
        fs.writeFileSync(path.join(dir, f), JSON.stringify(kept, null, 1) + '\n');
        console.log(`${f}: removed ${Object.keys(data).length - Object.keys(kept).length}`);
      }
    }
  } else if (arg === '--numbered') {
    [...plain, ...plural.keys()].forEach((k, i) => console.log(`${i + 1}\t${k}${plural.has(k) ? '  [plural; one: ' + plural.get(k) + ']' : ''}`));
  } else if (arg === '--import') {
    const [code, file] = process.argv.slice(3), list = [...plain, ...plural.keys()], out = {};
    for (const line of fs.readFileSync(file, 'utf8').split('\n')) {
      const m = /^(\d+)\t(.*)$/.exec(line.replace(/\r$/, ''));
      if (!m) { if (line.trim()) console.error(`skipped: ${line}`); continue; }
      const i = +m[1], text = m[2].trim();
      if (i === 0) { out._meta = JSON.parse(text); continue; }
      if (!list[i - 1]) { console.error(`no key ${i}`); continue; }
      out[list[i - 1]] = plural.has(list[i - 1]) && text.startsWith('{"') ? JSON.parse(text) : text;
    }
    const ordered = {_meta: out._meta, ...Object.fromEntries(list.filter(k => k in out).map(k => [k, out[k]]))};
    fs.mkdirSync(path.join(ROOT, 'locales'), {recursive: true});
    fs.writeFileSync(path.join(ROOT, 'locales', `${code}.json`), JSON.stringify(ordered, null, 1) + '\n');
    console.log(`locales/${code}.json: ${Object.keys(ordered).length - 1} of ${list.length} keys`);
  } else if (arg === '--merge') {
    const list = [...plain, ...plural.keys()], known = new Set(list), add = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
    let bad = 0;
    for (const [code, entries] of Object.entries(add)) for (const k of Object.keys(entries))
      if (!known.has(k)) { console.error(`${code}: the page does not use ${JSON.stringify(k)}`); bad++; }
    if (bad) process.exit(1);
    for (const [code, entries] of Object.entries(add)) {
      const file = path.join(ROOT, 'locales', `${code}.json`), data = JSON.parse(fs.readFileSync(file, 'utf8'));
      Object.assign(data, entries);
      const rest = Object.keys(data).filter(k => k !== '_meta' && !known.has(k));
      const ordered = {_meta: data._meta, ...Object.fromEntries([...list, ...rest].filter(k => k in data).map(k => [k, data[k]]))};
      fs.writeFileSync(file, JSON.stringify(ordered, null, 1) + '\n');
      console.log(`locales/${code}.json: +${Object.keys(entries).length}`);
    }
  } else if (arg === '--json' || arg === '--missing') {
    const have = arg === '--missing' ? JSON.parse(read(`locales/${process.argv[3]}.json`)) : {};
    const out = {};
    for (const k of plain) if (!(k in have)) out[k] = '';
    for (const [k, one] of plural) if (!(k in have)) out[k] = {one, other: k};
    console.log(JSON.stringify(out, null, 1));
  } else {
    for (const k of plain) console.log(k);
    for (const k of plural.keys()) console.log(`${k} [plural]`);
  }
}
module.exports = {keys, check};
