// Unit tests for tools/build_glossary.js, the generated translation glossary. Run: node --test tests/test_build_glossary.js
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const fs = require('node:fs'), os = require('node:os'), path = require('node:path');

const TOOL = path.join(__dirname, '..', 'tools', 'build_glossary.js');
const KEYS = ['Download', 'Download folder', 'Backup [plural]', 'Backup zip', 'Video', 'Generate',
  'Generate audio', 'Seed', 'Saved {n} files [plural]', 'Advanced options', 'Colour theme'].join('\n') + '\n';

// A fixture locales directory: two sibling Portuguese files, three unrelated languages, and a diff-only en-GB.
function fixture(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'glossary-'));
  t.after(() => fs.rmSync(dir, {recursive: true, force: true}));
  const files = {
    'pt-BR': {name: 'Português (Brasil)', english: 'Portuguese (Brazil)'},
    'pt-PT': {name: 'Português', english: 'Portuguese'},
    de: {name: 'Deutsch', english: 'German'},
    fi: {name: 'Suomi', english: 'Finnish'},
    cs: {name: 'Čeština', english: 'Czech'}
  };
  const body = {
    'pt-BR': {Download: 'Baixar', 'Download folder': 'Pasta de downloads', Backup: 'Backup', 'Backup zip': 'Zip de backup',
      Video: 'Vídeo', Generate: 'Gerar', 'Generate audio': 'Gerar áudio', Seed: 'Semente',
      'Saved {n} files': {one: '{n} arquivo salvo', other: '{n} arquivos salvos'}, 'Advanced options': 'Opções avançadas'},
    'pt-PT': {Download: 'Descarregar', 'Download folder': 'Pasta de transferências', Backup: 'Cópia de segurança', 'Backup zip': 'Zip de cópia de segurança',
      Video: 'Vídeo', Generate: 'Gerar', 'Generate audio': 'Gerar áudio', Seed: 'Semente',
      'Saved {n} files': {one: '{n} ficheiro guardado', other: '{n} ficheiros guardados'}, 'Advanced options': 'Opções avançadas'},
    de: {Download: 'Herunterladen', 'Download folder': 'Download-Ordner', Backup: 'Backup', 'Backup zip': 'Backup-Zip',
      Video: 'Video', Generate: 'Generieren', 'Generate audio': 'Audio generieren', Seed: 'Seed',
      'Saved {n} files': {one: '{n} Datei gespeichert', other: '{n} Dateien gespeichert'}, 'Advanced options': 'Erweiterte Optionen'},
    fi: {Download: 'Lataa', 'Download folder': 'Latauskansio', Backup: 'Varmuuskopio', 'Backup zip': 'Varmuuskopio-zip',
      Video: 'Video', Generate: 'Generoi', 'Generate audio': 'Luo ääni', Seed: 'Siemen',
      'Saved {n} files': {one: '{n} tallennettu tiedosto', other: '{n} tallennettua tiedostoa'}, 'Advanced options': 'Lisäasetukset'},
    // cs has no "Advanced options", so that key is not a term: a term needs every full language to hold it.
    cs: {Download: 'Stáhnout', 'Download folder': 'Složka pro stahování', Backup: 'Záloha', 'Backup zip': 'Záloha zip',
      Video: 'Video', Generate: 'Generovat', 'Generate audio': 'Vygenerovat zvuk', Seed: 'Seed',
      'Saved {n} files': {one: '{n} uložený soubor', other: '{n} uložených souborů'}}
  };
  for (const [code, data] of Object.entries(body))
    fs.writeFileSync(path.join(dir, `${code}.json`), JSON.stringify({_meta: files[code], ...data}, null, 1) + '\n');
  fs.writeFileSync(path.join(dir, 'en-GB.json'), JSON.stringify({_meta: {name: 'English (UK)', english: 'English (UK)'}, 'Colour theme': 'Colour theme'}, null, 1) + '\n');
  const keys = path.join(dir, 'keys.txt');
  fs.writeFileSync(keys, KEYS);
  return {dir, keys};
}

function glossary(t) {
  const {dir, keys} = fixture(t);
  return execFileSync(process.execPath, [TOOL, '--locales', dir, '--keys', keys, '--out', '-'], {encoding: 'utf8'});
}
const line = (text, term) => text.split('\n').filter(l => l.startsWith(`- ${term} -> `));
const section = (text, code) => {
  const start = text.indexOf(`\n## ${code} —`);
  assert.notEqual(start, -1, `no section for ${code}`);
  return text.slice(start, text.indexOf('\n## ', start + 1));
};

test('the glossary lists one section per full language and skips the diff-only en-GB file', t => {
  const text = glossary(t);
  for (const code of ['pt-BR', 'pt-PT', 'de', 'fi', 'cs']) assert.match(text, new RegExp(`\n## ${code} — `));
  assert.ok(!text.includes('## en-GB'), 'en-GB is diff-only and settles nothing');
  assert.match(section(text, 'de'), /^## de — German \(Deutsch\)$/m);
});

test('a term is an English key every full language holds as a plain string', t => {
  const text = glossary(t);
  assert.ok(line(text, 'Download').length, 'Download is in every file');
  assert.equal(line(text, 'Advanced options').length, 0, 'cs lacks it, so it is not a term');
  assert.equal(line(text, 'Colour theme').length, 0, 'only en-GB holds it, and en-GB is not read');
  assert.equal(line(text, 'Saved {n} files').length, 0, 'plural keys are not terms');
  // The keys file marks plurals with a trailing " [plural]"; the mark is stripped, not treated as part of the key.
  assert.equal(line(text, 'Backup [plural]').length, 0);
  assert.equal(line(text, 'Backup').length, 5);
});

test('the value is the file\'s own form, and only a byte-identical one is a loan', t => {
  const text = glossary(t);
  assert.match(section(text, 'pt-BR'), /^- Download -> Baixar · exception "downloads" \(1 key: Download folder\)$/m);
  assert.match(section(text, 'de'), /^- Video -> Video \[loan\]$/m);
  assert.match(section(text, 'pt-BR'), /^- Video -> Vídeo$/m, 'Vídeo differs from English, so it is not marked [loan]');
  assert.match(section(text, 'de'), /^- Seed -> Seed \[loan\]$/m);
  assert.match(section(text, 'fi'), /^- Seed -> Siemen$/m);
});

test('another form of the term in the same file is an exception; inflection and derivation are not', t => {
  const text = glossary(t);
  // de keeps the English word inside a compound while its own label is translated.
  assert.match(section(text, 'de'), /^- Download -> Herunterladen · exception "Download" \(1 key: Download folder\)$/m);
  // cs renders the term with a derived noun in the other string: expected in every language, so not listed.
  assert.match(section(text, 'cs'), /^- Download -> Stáhnout$/m);
  // fi uses a different verb in the other string; only word position reveals it, and the row says so.
  assert.match(section(text, 'fi'), /^- Generate -> Generoi · exception "Luo" \(word position in: Generate audio\)$/m);
  // An inflected form of the settled value stays inside the same family and is not an exception.
  assert.match(section(text, 'de'), /^- Backup -> Backup \[loan\]$/m);
});

test('sibling families record where their settled values differ, and only those', t => {
  const text = glossary(t);
  assert.match(text, /^### pt-BR \/ pt-PT — \d+ of \d+ settled values identical$/m);
  assert.ok(text.includes('- Download: pt-BR "Baixar" | pt-PT "Descarregar"'));
  assert.ok(text.includes('- Backup: pt-BR "Backup" | pt-PT "Cópia de segurança"'));
  assert.ok(!text.includes('- Video: pt-BR'), 'identical settled values are not listed');
  assert.ok(!text.includes('### zh-Hans / zh-Hant'), 'a family absent from the fixture is skipped');
  // Only terms that also occur inside other English strings are compared: "Seed" occurs on its own.
  assert.ok(!text.includes('- Seed: pt-BR'), 'a term no other string mentions is not compared');
});

test('the glossary is generated output: same files, same bytes, and it lands in the locales directory', t => {
  const {dir, keys} = fixture(t);
  const run = out => execFileSync(process.execPath, [TOOL, '--locales', dir, '--keys', keys, '--out', out], {encoding: 'utf8'});
  const first = run('-'), second = run('-');
  assert.equal(first, second);
  const target = path.join(dir, 'GLOSSARY.md');
  assert.match(run(target), new RegExp(`${target}: 5 languages, \\d+ lines`));
  assert.equal(fs.readFileSync(target, 'utf8'), first);
});

test('a bad option is refused instead of writing a glossary', t => {
  const {dir, keys} = fixture(t);
  let code = 0, err = '';
  try { execFileSync(process.execPath, [TOOL, '--locales', dir, '--keys', keys, '--term', 'Prompt'], {encoding: 'utf8'}); }
  catch (e) { code = e.status; err = e.stderr; }
  assert.equal(code, 2);
  assert.match(err, /unknown option --term/);
  assert.ok(!fs.existsSync(path.join(dir, 'GLOSSARY.md')), 'nothing was written');
});
