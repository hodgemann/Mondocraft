// Unit tests for ui_core.js, the page's pure logic. Run: node --test tests/test_ui_core.js
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const C = require('../ui_core.js');

test('prompt transfer searches without changing text and retains hidden selections', () => {
  const prompts = [{key:'a', kind:'image', text:'A bright dark harbor\nno text <script>'},
    {key:'b', kind:'video', text:'A ceramic bowl'}, {key:'c', kind:'3d', text:'A harbor sculpture'}];
  const view = C.transferPromptRows(prompts, 'DARK harbor', ['a','b']);
  assert.deepEqual(view.keys, ['a']);
  assert.equal(view.count, '2 selected · 3 prompts');
  assert.ok(view.html.includes('checked'));
  assert.ok(view.html.includes('A bright dark harbor\nno text &lt;script&gt;'));
  assert.ok(!view.html.includes('<script>'));
  assert.ok(!view.html.includes('A ceramic bowl'));
  assert.deepEqual(C.transferPromptRows(prompts, '', []).keys, ['a','b','c']);
  assert.deepEqual(C.transferPromptRows(prompts, 'absent', []).keys, []);
});

test('prompt transfer select-all reflects the shown rows and the actions name their count', () => {
  const prompts = [{key:'a', kind:'image', text:'A harbor'}, {key:'b', kind:'video', text:'A harbor at night'},
    {key:'c', kind:'3d', text:'A bowl'}];
  assert.equal(C.transferPromptRows(prompts, '', []).all, 'none');
  assert.equal(C.transferPromptRows(prompts, '', ['a']).all, 'some');
  assert.equal(C.transferPromptRows(prompts, '', ['a','b','c']).all, 'all');
  // Only the shown rows count: a hidden selection neither fills nor empties the checkbox.
  assert.equal(C.transferPromptRows(prompts, 'harbor', ['a','b']).all, 'all');
  assert.equal(C.transferPromptRows(prompts, 'harbor', ['c']).all, 'none');
  const none = C.transferPromptRows(prompts, 'absent', ['a']);
  assert.equal(none.all, 'none');
  assert.ok(none.html.includes('No matching prompts.'));
  assert.ok(C.transferPromptRows([], '', []).html.includes('No saved prompts.'));
  assert.deepEqual(C.transferActionText(0), {copy:'Copy', move:'Move'});
  assert.deepEqual(C.transferActionText(1), {copy:'Copy 1 prompt', move:'Move 1 prompt'});
  assert.deepEqual(C.transferActionText(12), {copy:'Copy 12 prompts', move:'Move 12 prompts'});
});

test('Stereo Bench resolves local companion files before returning blob URLs', () => {
  const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
  for (const file of ['viewer3d.html']) {
    const html = fs.readFileSync(path.join(__dirname, '..', file), 'utf8');
    const source = html.slice(html.indexOf('function basename(url)'), html.indexOf('const MODEL_PRIORITY'));
    const sandbox = { THREE: { LoadingManager: class { setURLModifier(fn) { this.resolve = fn; } } },
      URL: { createObjectURL: file => 'blob:local/' + file.name }, loadUrls: [] };
    vm.createContext(sandbox); vm.runInContext(source, sandbox);
    const missing = new Set(), bin = { name: 'model.bin' }, texture = { name: 'base color.png' };
    const manager = sandbox.buildManager(new Map([['model.bin', bin], ['base color.png', texture]]), missing);
    assert.equal(manager.resolve('blob:http://localhost/model.bin'), 'blob:local/model.bin', file);
    assert.equal(manager.resolve('blob:http://localhost/textures/base%20color.png'), 'blob:local/base color.png', file);
    assert.equal(manager.resolve('blob:http://localhost/4abc-1234'), 'blob:http://localhost/4abc-1234', file);
    assert.equal(manager.resolve('data:image/png;base64,AA=='), 'data:image/png;base64,AA==', file);
    assert.equal(manager.resolve('https://example.com/map.png'), 'https://example.com/map.png', file);
    manager.resolve('blob:http://localhost/missing.png');
    assert.deepEqual([...missing], ['missing.png'], file);
    assert.equal(sandbox.loadUrls.length, 2, file);
  }
});

const img = (over = {}) => ({kind: 'image', label: 'Img', provider: 'wavespeed', max_refs: 4, aspects: ['1:1', '16:9'], default_aspect: '1:1',
  resolutions: ['1k', '2k'], default_resolution: '2k', formats: ['png', 'jpeg'], options: [], ...over});
const vid = (over = {}) => ({kind: 'video', label: 'Vid', provider: 'wavespeed', modes: ['frames', 'refs'], frames_max: 2, refs_max: 3,
  aspects: ['16:9', '9:16'], aspects_frames: ['auto'], aspects_refs: ['16:9'], default_aspect: '16:9', resolutions: ['720p'],
  default_resolution: '720p', formats: [], options: [], min_duration: 3, max_duration: 10, default_duration: 5, refs_hint: 'Refs.', ...over});
const form = (over = {}) => ({model: 'a', rmode: 'frames', res: '', fmt: '', dur: '', count: '1', countOptions: 8, neg: '', seed: '',
  prompt: 'p', savePrompt: false, apiInputList: [], apiInputs: {}, opts: {}, ...over});

test('every Meshy endpoint has 3D controls, reference requirements and a separate picker group', () => {
  const catalog = require('../providers/meshy_catalog.json');
  assert.ok(catalog['meshy/v7.5/multi-image-to-3d'].api_schema.api_schemas[0].request_schema.properties.images.maxItems === 4);
  for (const [id, entry] of Object.entries(catalog)) {
    const fields = entry.api_schema.api_schemas[0].request_schema.properties;
    const retexture = id.endsWith('retexture'), text = id.endsWith('text-to-3d'), multi = id.endsWith('multi-image-to-3d');
    const m = img({kind: '3d', mesh_schema: fields, max_refs: retexture || multi ? 4 : 1, needs_image: !text,
      no_aspect: true, aspects: ['auto'], default_aspect: 'auto', resolutions: [], formats: [],
      api_fields: retexture ? {model: fields.model} : {}, priority_refs: retexture || multi ? 1 : 0,
      min_refs: multi ? 1 : 0,
      seed: !!fields.seed, negative: !!fields.negative_prompt});
    const server = {models: {a: m, image: img(), video: vid()}};
    const refs = text ? [{}] : [{url: 'https://example.com/front.png'}];
    const f = form({apiInputList: retexture ? [{name: 'model', type: 'string', value: 'https://example.com/model.glb'}] : []});
    const v = C.panel(server, f, refs, 'auto', {reset: true});
    assert.equal(v.showModes, false, id); assert.equal(v.showDuration, false, id);
    assert.equal(v.showPrompt, text, id); assert.deepEqual(v.resolutions, [], id); assert.deepEqual(v.formats, [], id);
    assert.equal(C.generateRequest(server, f, refs, 'auto').body.prompt, text ? 'p' : '', id);
    assert.equal(C.promptKind(m), '3d', id);
    assert.match(C.modelPickerHTML(server), /<optgroup label="3D"><option value="a"/);
    if (retexture || multi) {
      assert.equal(C.slotLabel(m, null, 0), 'Front view');
      assert.equal(C.slotLabel(m, null, 1), 'View 2');
    }
    if (retexture) {
      assert.match(v.apiInputsHTML, /data-model-source/);
      assert.match(v.apiInputsHTML, /data-pick-model/);
      assert.equal(C.generateRequest(server, form(), refs, 'auto').error, 'Choose a source 3D model.');
    }
    if (multi) assert.equal(C.generateRequest(server, f, [], 'auto').error, 'Add a source image in reference slot 1.');
    if (!text) assert.ok(C.generateRequest(server, f, [], 'auto').error);
  }
});

const ws3d = (over = {}) => img({kind: '3d', no_aspect: true, aspects: ['auto'], default_aspect: 'auto',
  resolutions: [], formats: [], options: [], api_fields: {}, seed: false, negative: false, ...over});

test('the nine WaveSpeed 3D endpoints keep named views, slot order and a leading front view', () => {
  const catalog = require('../providers/wavespeed_3d_catalog.json');
  assert.deepEqual(Object.keys(catalog).sort(), [
    'bytedance/seed3d-3.0/image-to-3d', 'tripo3d/h3.5/image-to-3d', 'tripo3d/h3.5/multiview-to-3d',
    'tripo3d/h3.5/text-to-3d', 'tripo3d/v2.5/image-to-3d', 'tripo3d/v2.5/multiview-to-3d',
    'wavespeed-ai/hunyuan-3d-v3.6/image-to-3d', 'wavespeed-ai/hunyuan-3d-v3.6/text-to-3d',
    'wavespeed-ai/idol/image-to-3d'].sort());
  for (const id of ['tripo3d/v2.5/multiview-to-3d', 'tripo3d/h3.5/multiview-to-3d']) {
    const multi = catalog[id].api_schema.api_schemas[0].request_schema.properties.images;
    assert.equal(multi.minItems, 2, id); assert.equal(multi.maxItems, 4, id);
  }
  for (const id of ['wavespeed-ai/hunyuan-3d-v3.6/text-to-3d', 'tripo3d/h3.5/text-to-3d']) {
    const fields = catalog[id].api_schema.api_schemas[0].request_schema.properties;
    assert.ok(fields.prompt, id);   // a prompt, and no image uploader field, so the panel shows no slots
    assert.ok(!Object.values(fields).some(p => ['uploader', 'uploaders'].includes(p['x-ui-component'])), id);
  }

  const url = 'https://example.com/view.png', f = form();
  // Named views (Seed3D): a gap keeps each view in its own slot, and the front view leads.
  const seed3d = ws3d({needs_image: true, max_refs: 6, mesh_schema: {front_image: {type: 'string'}},
    slot_views: ['front', 'back', 'left', 'right', 'top', 'bottom'],
    view_fields: ['front_image', 'back_image', 'left_image', 'right_image', 'top_image', 'bottom_image']});
  const server = {models: {a: seed3d}};
  assert.equal(C.slotLabel(seed3d, null, 0), 'Front view');
  assert.equal(C.slotLabel(seed3d, null, 1), 'Back view');
  assert.equal(C.slotLabel(seed3d, null, 2), 'Left view');
  assert.equal(C.generateRequest(server, f, [{}, {}, {}, {}, {}, {}], 'auto').error, 'Add the front view in reference slot 1.');
  const gap = [{url}, {}, {}, {}, {url}, {}];   // front + top only
  assert.equal(C.generateRequest(server, f, gap, 'auto').error, undefined);
  assert.deepEqual(C.generateRequest(server, f, gap, 'auto').body.refs, [{url, slot: 0}, {url, slot: 4}]);
  assert.equal(C.panel(server, f, gap, 'auto', {reset: true}).showPrompt, false);

  // Ordered multiview (Tripo): at least two views, filled in slot order without gaps.
  const tripo = ws3d({needs_image: true, max_refs: 4, min_refs: 2, ordered_views: true, mesh_schema: {images: {type: 'array'}},
    slot_views: ['front', 'left', 'back', 'right']});
  const ts = {models: {a: tripo}};
  assert.equal(C.slotLabel(tripo, null, 1), 'Left view');
  assert.equal(C.generateRequest(ts, f, [{url}, {}, {}, {}], 'auto').error, 'Add at least 2 views.');
  assert.equal(C.generateRequest(ts, f, [{url}, {}, {url}, {}], 'auto').error, 'Fill the views in slot order, without gaps.');
  assert.equal(C.generateRequest(ts, f, [{url}, {url}, {}, {}], 'auto').error, undefined);

  // Text-to-3d (Hunyuan): a prompt, no reference slots.
  const t23d = ws3d({needs_image: false, max_refs: 0, mesh_schema: {prompt: {type: 'string'}}});
  const tserver = {models: {a: t23d}};
  const tv = C.panel(tserver, f, [], 'auto', {reset: true});
  assert.equal(tv.showPrompt, true); assert.equal(tv.hideRefs, true);
  assert.equal(C.generateRequest(tserver, f, [], 'auto').body.prompt, 'p');

  // Single-image models (Tripo image-to-3d, Idol): a source image, no named views.
  const single = ws3d({needs_image: true, max_refs: 1, mesh_schema: {image: {type: 'string'}}});
  const ss = {models: {a: single}};
  assert.equal(C.slotLabel(single, null, 0), 'Source image');
  assert.ok(C.generateRequest(ss, f, [{}], 'auto').error);
  assert.equal(C.generateRequest(ss, f, [{url}], 'auto').error, undefined);
});

test('3D results filter separately and companion files stay out of the image tiles', () => {
  const b = {id: 'mesh', model: 'gone', kind: '3d', created: 1, prompt: 'A wooden chair', jobs: [{id: 'j', status: 'done', files: ['/x/model.glb', '/x/model.stl', '/x/model.bin', '/x/depth.png']}]};
  assert.equal(C.filterBatches([{...b, kind: undefined}], {type: '3d'}, {}).length, 1);
  assert.equal(C.filterBatches([b], {type: '3d'}, {}).length, 1);
  assert.equal(C.filterBatches([b], {type: 'image'}, {}).length, 0);
  const html = C.batchHTML({}, b, 'now', null);
  assert.equal((html.match(/data-model-result=/g) || []).length, 2);
  assert.equal((html.match(/<img /g) || []).length, 1);
  assert.match(html, /download>model.bin/);
  assert.equal(C.exportDropFile([b], 'mesh', '/x/model.glb'), '/x/model.glb');
  assert.match(C.filtersHTML({models: [], providers: []}, C.NO_FILTERS), /value="3d"/);
  assert.match(C.filtersHTML({models: [], providers: []}, C.NO_FILTERS), /value="audio"/);
});

test('the module and its exports are frozen', () => {
  assert.ok(Object.isFrozen(C));
  assert.ok(Object.isFrozen(C.SOURCE_MODES));
});

test('money keeps two to four decimals', () => {
  assert.equal(C.money(0.03), '$0.03');
  assert.equal(C.money(1.2), '$1.20');
  assert.equal(C.money(0.123), '$0.123');
  assert.equal(C.money(0.12345), '$0.1235');
  assert.equal(C.money(0), '$0.00');
  assert.equal(C.money(1234.5), '$1,234.50');
});

test('money converts US dollars to the display currency', () => {
  assert.equal(C.money(0.04, {code: 'GBP', rate: 0.75}), '£0.03');
  assert.equal(C.money(0.04, {code: 'NZD', rate: 1.8}), 'NZ$0.072');
  assert.equal(C.money(0.04, {code: 'AUD', rate: 1.5}), 'A$0.06');
  assert.equal(C.money(0.04, {code: 'EUR', rate: 0.9}), '€0.036');
  assert.equal(C.money(0.04, {code: 'CNY', rate: 6.7}), 'CN¥0.268');
  assert.equal(C.money(0.04, {code: 'BRL', rate: 5.5}), 'R$0.22');
  assert.equal(C.money(0.04, {code: 'JPY', rate: 158}), '¥6.32');  // yen: no usual decimals, two for small prices
});

test('localeCurrency reads the region of the browser languages', () => {
  assert.equal(C.localeCurrency(['en-US']), 'USD');
  assert.equal(C.localeCurrency(['en-GB', 'en']), 'GBP');
  assert.equal(C.localeCurrency(['en-NZ']), 'NZD');
  assert.equal(C.localeCurrency(['en-AU']), 'AUD');
  assert.equal(C.localeCurrency(['pt-BR']), 'BRL');
  assert.equal(C.localeCurrency(['de-DE']), 'EUR');
  assert.equal(C.localeCurrency(['zh-CN']), 'CNY');
  assert.equal(C.localeCurrency(['zh']), 'CNY');            // no region: the language's main region
  assert.equal(C.localeCurrency(['en']), 'USD');
  assert.equal(C.localeCurrency(['es-AR', 'en-NZ']), 'NZD');  // first region with a listed currency
  assert.equal(C.localeCurrency(['not a tag']), 'USD');
  assert.equal(C.localeCurrency([]), 'USD');
});

test('fxOf uses the chosen or system currency once it has a rate', () => {
  const rates = {USD: 1, GBP: 0.75, NZD: 1.8};
  assert.deepEqual(C.fxOf({}), C.USD);
  assert.deepEqual(C.fxOf({currency: {choice: 'auto', system: 'NZD', rates, date: 'd'}}), {code: 'NZD', rate: 1.8, date: 'd'});
  assert.deepEqual(C.fxOf({currency: {choice: 'GBP', system: 'NZD', rates, date: 'd'}}), {code: 'GBP', rate: 0.75, date: 'd'});
  assert.deepEqual(C.fxOf({currency: {choice: 'auto', system: 'USD', rates}}), C.USD);
  assert.deepEqual(C.fxOf({currency: {choice: 'BRL', rates}}), C.USD);  // no BRL rate saved yet
});

test('prices, balances and quotes show in the display currency', () => {
  const gbp = {code: 'GBP', rate: 0.5, date: '2026-11-06'};
  const server = {models: {a: img({price: {t2i: {'2k': 0.04}}})}, discounts: {}, currency: {choice: 'GBP', rates: {GBP: 0.5}}};
  assert.equal(C.localPrice(server, form({res: '2k', count: '2'}), []).text, 'Generate · £0.04');
  assert.deepEqual(C.quoteButton({total_after_discount_usd: 1, count: 2, seconds: 5, per_second_usd: 0.1, note: 'List price.'}, gbp),
    {text: 'Generate · £0.50', title: ''});
  assert.equal(C.quoteButton({total_after_discount_usd: 1, note: 'Quote.'}).text, 'Generate · $1.00');
  assert.equal(C.balanceText({provider: 'WaveSpeed', balance_usd: 10}, gbp), 'WaveSpeed balance: £5.00');
  assert.match(C.creditsHTML([{provider: 'BFL', credits: 100, balance_usd: 1}], 'WaveSpeed', gbp), /100 credits \(£0\.50\)/);
});

test('prices show in a credit provider\'s credits when its option is on', () => {
  const adv = on => ({providers: {bfl: {values: {usd_per_credit: 0.01, prices_in_credits: on}}}});
  const bfl = img({provider: 'bfl'}), ws = img({});
  const server = {currency: {choice: 'GBP', rates: {GBP: 0.5}}, advanced: adv(true)};
  assert.equal(C.money(0.045, C.priceFx(server, bfl)), '4.5 credits');
  assert.equal(C.money(0.01, C.priceFx(server, bfl)), '1 credit');
  assert.equal(C.money(1, C.priceFx(server, ws)), '£0.50');   // other providers keep the display currency
  assert.equal(C.money(1, C.priceFx({...server, advanced: adv(false)}, bfl)), '£0.50');   // off by default
  assert.equal(C.quoteButton({total_after_discount_usd: 0.04, note: 'Quote.'}, C.priceFx(server, bfl)).text, 'Generate · 4 credits');
  const cheap = {...server, models: {a: bfl, b: ws}, cheaper: {a: {model: 'b', price: 0.03, current_price: 0.04}},
    provider_labels: {bfl: 'Black Forest Labs', wavespeed: 'WaveSpeed'}, providers: [{name: 'wavespeed', key: 'ready'}]};
  assert.match(C.cheaperView(cheap, 'a').text, /£0\.015 per image from WaveSpeed \(Black Forest Labs: 4 credits\)/);
});

test('the currency menu and its note', () => {
  const choices = [{code: 'USD', name: 'US dollar'}, {code: 'NZD', name: 'New Zealand dollar'}];
  const cur = over => ({choice: 'auto', system: 'NZD', choices, rates: {USD: 1, NZD: 1.80391}, date: '2026-11-06', ...over});
  assert.equal(C.currencyOptionsHTML(cur({choice: 'NZD'})),
    '<option value="auto">Automatic · from your system (NZD)</option><option value="USD">USD · US dollar</option><option value="NZD" selected>NZD · New Zealand dollar</option>');
  assert.match(C.currencyOptionsHTML(cur()), /<option value="auto" selected>/);
  assert.equal(C.currencyNote({currency: cur({choice: 'USD'})}), 'Providers charge in US dollars.');
  assert.equal(C.currencyNote({currency: cur()}),
    'Providers charge in US dollars. Prices and balances show in NZD at the European Central Bank rate of 2026-11-06: 1 USD = 1.8039 NZD.');
  assert.match(C.currencyNote({currency: cur({rates: {USD: 1}})}), /No NZD exchange rate is saved yet/);
});

test('deepFreeze freezes nested values and returns its argument', () => {
  const x = {a: {b: [1, {c: 2}]}};
  assert.equal(C.deepFreeze(x), x);
  assert.ok(Object.isFrozen(x.a.b[1]));
  assert.throws(() => { 'use strict'; x.a.b[1].c = 3; }, TypeError);
});

test('setAt returns a new list and leaves the old one alone', () => {
  const list = [1, 2, 3], next = C.setAt(list, 1, 9);
  assert.deepEqual(next, [1, 9, 3]);
  assert.deepEqual(list, [1, 2, 3]);
});

test('slotsHTML glows the slots a model weighs most', () => {
  const glow = (m, n) => (C.slotsHTML(m, 'refs', Array(n).fill({})).match(/class="slot prime"/g) || []).length;
  assert.equal(glow({max_refs: 14, priority_refs: 6}, 14), 6);
  assert.equal(glow({max_refs: 14, priority_refs: 6}, 4), 4);
  assert.equal(glow({max_refs: 10}, 10), 0);
  assert.equal(glow({kind: 'video', priority_refs: 3}, 5), 0);
});
test('untaggedRefs flags attached references the prompt does not tag', () => {
  const refs = [{url: 'https://x/1.png'}, {}];
  assert.equal(C.untaggedRefs(img(), null, 'a cat on a sofa', refs), true);
  assert.equal(C.untaggedRefs(img(), null, 'a cat like @image1', refs), false);
  assert.equal(C.untaggedRefs(img(), null, 'a cat like @Image 2', refs), false);
  assert.equal(C.untaggedRefs(img(), null, 'a cat', [{}, {}]), false);
  assert.equal(C.untaggedRefs(img({no_aspect: true, needs_image: true}), null, 'make it blue', refs), false);
  assert.equal(C.untaggedRefs(vid(), 'refs', 'a dog runs', refs), true);
  assert.equal(C.untaggedRefs(vid(), 'frames', 'a dog runs', refs), false);
  assert.equal(C.untaggedRefs(undefined, null, 'a cat', refs), false);
});
test('fitSlots keeps images when a model has fewer slots', () => {
  const refs = [{}, {url: 'https://x/1.png'}, {}, {data: 'd'}];
  assert.deepEqual(C.fitSlots(refs, 2), [{url: 'https://x/1.png'}, {data: 'd'}]);
  assert.deepEqual(C.fitSlots([{file: 'f'}], 3), [{file: 'f'}, {}, {}]);
  assert.deepEqual(C.fitSlots(refs, 0), []);
});

test('free slots and target slot', () => {
  const refs = [{url: 'https://a'}, {}, {file: 'f'}, {}];
  assert.deepEqual(C.freeSlots(refs, 0, 5), [1, 3]);
  assert.deepEqual(C.freeSlots(refs, 2, 1), [3]);
  assert.equal(C.targetSlot(refs, null), 1);
  assert.equal(C.targetSlot(refs, 2), 2);
  assert.equal(C.targetSlot([{data: 'x'}], null), -1);
  assert.equal(C.occupied({url: '  '}), false);
});

test('slot labels follow the video mode', () => {
  const m = vid();
  assert.equal(C.slotLabel(img(), 'frames', 0), 'Ref 1');
  assert.equal(C.slotLabel(m, 'frames', 0), 'First frame');
  assert.equal(C.slotLabel(m, 'frames', 1), 'Last frame');
  assert.equal(C.slotLabel(vid({frames_max: 4}), 'frames', 2), 'Frame 3');
  assert.equal(C.slotLabel(m, 'refs', 1), 'Image 2');
  assert.equal(C.slotLabel(vid({slots: {avatar: {kind: 'frames'}}}), 'avatar', 0), 'Avatar image');
  assert.equal(C.slotLabel(vid({slots: {extend: {kind: 'last'}}}), 'extend', 0), 'Last frame');
});

test('maxRefs and the duration limits', () => {
  const m = vid({mode_max: {edit: 1}});
  assert.equal(C.maxRefs(m, 'frames'), 2);
  assert.equal(C.maxRefs(m, 'refs'), 3);
  assert.equal(C.maxRefs(m, 'edit'), 1);
  assert.equal(C.maxRefs(img(), 'refs'), 4);
  const ctx = {mode: 'frames', n: 0};
  assert.equal(C.clampDur(m, ctx, '4.2'), 5);
  assert.equal(C.clampDur(m, ctx, '99'), 10);
  assert.equal(C.clampDur(m, ctx, ''), 5);
  assert.equal(C.clampDur(vid({durations: [5, 10]}), ctx, '8'), 10);
});

test('catalog mode picks the endpoint for the slots and mode', () => {
  const m = vid({catalog_endpoints: {text: {}, frames: {}, frames_last: {}, refs: {}, edit: {}}});
  assert.equal(C.catalogMode(m, {mode: 'frames', n: 0}), 'text');
  assert.equal(C.catalogMode(m, {mode: 'frames', n: 1}), 'frames');
  assert.equal(C.catalogMode(m, {mode: 'frames', n: 2}), 'frames_last');
  assert.equal(C.catalogMode(m, {mode: 'refs', n: 1}), 'refs');
  assert.equal(C.catalogMode(m, {mode: 'edit', n: 0}), 'edit');
  assert.equal(C.catalogMode(vid(), {mode: 'frames', n: 0}), null);
  const re = vid({catalog_endpoints: {text: {}, frames: {}, frames_last: {}, refs: {}, ref_edit: {}}});
  assert.equal(C.catalogMode(re, {mode: 'ref_edit', n: 0}), 'text');
  assert.equal(C.catalogMode(re, {mode: 'ref_edit', n: 1}), 'ref_edit');
  assert.equal(C.catalogMode(re, {mode: 'ref_edit', n: 2}), 'ref_edit');   // never falls through to frames_last
});

test('parseApiInputs converts by type and reports bad JSON', () => {
  assert.deepEqual(C.parseApiInputs([
    {name: 'a', type: 'integer', value: ' 3 '}, {name: 'b', type: 'boolean', value: 'false'},
    {name: 'c', type: 'array', value: '[1]'}, {name: 'd', type: 'string', value: ''}, {name: 'e', type: 'string', value: 'x'}]),
    {value: {a: 3, b: false, c: [1], e: 'x'}});
  assert.deepEqual(C.parseApiInputs([{name: 'refs', type: 'array', value: '[oops'}]), {error: 'refs needs valid JSON'});
});

test('apiInputsHTML leaves out inputs the panel already covers', () => {
  const m = vid({options: [{key: 'audio_on'}], catalog_endpoints: {frames: {required: ['camera'], fields: {
    prompt: {}, duration: {}, aspect_ratio: {}, audio_on: {}, camera: {enum: ['pan', 'tilt']}, strength: {type: 'number'}}}}});
  const html = C.apiInputsHTML(m, {mode: 'frames', n: 1}, {strength: '0.5'});
  assert.match(html, /data-api-input="camera"/);
  assert.match(html, /camera \*/);
  assert.match(html, /value="0.5"/);
  assert.doesNotMatch(html, /data-api-input="(prompt|duration|aspect_ratio|audio_on)"/);
  assert.equal(C.apiInputsHTML(img(), {mode: 'frames', n: 0}, {}), '');
});

test('an option accepted by every endpoint shows even where the endpoint schema leaves it out', () => {
  const m = vid({options: [{key: 'audio_on', type: 'bool'}, {key: 'enable_content_filter', type: 'bool', default: false, every_endpoint: true}],
    catalog_endpoints: {frames: {required: [], fields: {prompt: {}, audio_on: {}}}, extend: {required: [], fields: {prompt: {}}}}});
  assert.equal(C.optionShown(m, {mode: 'frames', n: 1}, 'enable_content_filter'), true);
  assert.equal(C.optionShown(m, {mode: 'extend', n: 0}, 'enable_content_filter'), true);
  assert.equal(C.optionShown(m, {mode: 'extend', n: 0}, 'audio_on'), false);
  assert.doesNotMatch(C.optionsHTML(m), /enable_content_filter" checked/);
});

test('image option labels from provider metadata are translated', () => {
  try {
    C.setLanguage('de', {'Watermark': 'Wasserzeichen'});
    const html = C.optionsHTML({kind: 'image', options: [{key: 'watermark', label: 'Watermark', type: 'bool', default: false},
      {key: 'other', label: 'Untranslated', type: 'bool'}]});
    assert.match(html, />Wasserzeichen</);
    assert.match(html, />Untranslated</);
  } finally { C.setLanguage('en-US'); }
});

test('an option label that varies uses its label_key and fills label_vars', () => {
  const opt = {key: 'safety_tolerance', label: 'Safety tolerance (0 strictest, 5 least strict)', type: 'number', default: 5,
    label_key: 'Safety tolerance (0 strictest, {n} least strict)', label_vars: {n: 5}};
  try {
    assert.match(C.optionsHTML({kind: 'image', options: [opt]}), />Safety tolerance \(0 strictest, 5 least strict\)</);
    C.setLanguage('de', {'Safety tolerance (0 strictest, {n} least strict)': 'Sicherheitstoleranz (0 am strengsten, {n} am lockersten)'});
    assert.match(C.optionsHTML({kind: 'image', options: [opt]}), />Sicherheitstoleranz \(0 am strengsten, 5 am lockersten\)</);
  } finally { C.setLanguage('en-US'); }
});

test('the i18n key collector picks up every provider option label', () => {
  const {keys} = require('../tools/i18n.js'), {plain} = keys();
  for (const k of ['Watermark', 'Background', 'Prompt upsampling', 'Raw (less processed, natural look)', 'Weird (0 to 3000)',
    'Safety tolerance (0 strictest, {n} least strict)', 'Generate audio', 'Movement amplitude'])
    assert.ok(plain.includes(k), k);
  assert.ok(!plain.some(k => /Safety tolerance \(0 strictest, \d/.test(k)));
});

test('addVideoUrl fills a single box or appends to a JSON list', () => {
  assert.deepEqual(C.addVideoUrl({single: true, value: 'old'}, 'u'), {value: 'u'});
  assert.deepEqual(C.addVideoUrl({single: false, value: '["a"]', maxItems: '3'}, 'u'), {value: '["a","u"]'});
  assert.deepEqual(C.addVideoUrl({single: false, value: '["a"]', maxItems: '1'}, 'u'), {error: 'This model accepts at most 1 reference videos.'});
  assert.deepEqual(C.addVideoUrl({single: false, value: '{}', maxItems: '3'}, 'u'), {error: 'Reference videos needs a JSON array of URLs.'});
  assert.match(C.addVideoUrl({single: true, value: ''}, null).error, /expired/);
});

test('a dropped result video is its hosted URL, or the file itself for a provider that takes local files', () => {
  assert.equal(C.droppedVideo(vid(), 'https://h/v.mp4', '/dl/v.mp4'), 'https://h/v.mp4');
  assert.equal(C.droppedVideo(vid({local_media: true}), null, '/dl/v.mp4'), '/dl/v.mp4');
  assert.equal(C.droppedVideo(vid(), null, '/dl/v.mp4'), null);
});

test('panel: FLUX 3 Video shows the source video box only in Extend, with its shorter duration range', () => {
  const common = {prompt: {}, resolution: {enum: ['hd', 'fhd']}, generate_audio: {}, safety_tolerance: {}};
  const m = vid({provider: 'bfl', local_media: true, modes: ['frames', 'extend'], frames_max: 10, refs_max: 0,
    mode_max: {frames: 10, extend: 0}, slots: {frames: {kind: 'frames', field: 'keyframes', max: 10}, extend: {kind: 'none', field: null, max: 0}},
    aspects: ['auto', '16:9'], aspects_frames: ['auto', '16:9'], aspects_extend: ['auto'], resolutions: ['hd', 'fhd'], default_resolution: 'hd',
    options: [{key: 'generate_audio', type: 'bool', default: true}, {key: 'safety_tolerance', type: 'number', default: 2}],
    catalog_endpoints: {
      text: {required: ['prompt'], fields: {...common, aspect_ratio: {}, duration: {type: 'integer', minimum: 5, maximum: 20}}},
      frames: {required: ['prompt', 'keyframes'], fields: {...common, aspect_ratio: {}, keyframes: {type: 'array'}, duration: {type: 'integer', minimum: 5, maximum: 20}}},
      extend: {required: ['prompt', 'video'], fields: {...common, video: {type: 'string'}, duration: {type: 'integer', minimum: 5, maximum: 15}}}}});
  const server = {models: {a: m}, max_generations: 4};
  const frames = C.panel(server, form(), [{data: 'd'}], '16:9');
  assert.equal(frames.apiInputsHTML, null);   // every input is already on the panel: no empty box
  assert.equal(frames.duration.label, 'Duration (5–20 s)');
  assert.deepEqual(frames.modes, {frames: true, refs: false, ref_edit: false, edit: false, extend: true, motion: false, avatar: false, draft: false});
  const extend = C.panel(server, form({rmode: 'extend', dur: '20'}), [], '16:9');
  assert.equal(extend.aspect, 'auto');
  assert.equal(extend.duration.label, 'Added length (5–15 s)');
  assert.equal(extend.duration.value, 15);
  assert.match(extend.apiInputsHTML, /data-api-input="video"/);
  assert.match(extend.apiInputsHTML, /Drop a result video here, or paste a video URL\./);
  assert.ok(extend.optionShown.generate_audio && extend.optionShown.safety_tolerance);
});

test('panel: FLUX 3.1 Video takes one start frame, then images, a clip and audio as references', () => {
  const common = {prompt: {}, resolution: {enum: ['hd', 'fhd']}, safety_tolerance: {},
    duration: {type: 'integer', minimum: 5, maximum: 20}};
  const m = vid({provider: 'bfl', local_media: true, modes: ['frames', 'refs'], frames_max: 1, refs_max: 8, refs_hint: '',
    mode_max: {frames: 1, refs: 8}, default_duration: 5,
    slots: {frames: {kind: 'frames', field: 'start_frame', max: 1}, refs: {kind: 'list', field: 'references', max: 8}},
    aspects: ['auto', '16:9'], aspects_frames: ['auto', '16:9'], aspects_refs: ['auto', '16:9'], default_aspect: 'auto',
    resolutions: ['hd', 'fhd'], default_resolution: 'hd',
    options: [{key: 'variant', label: 'Mode', type: 'select', choices: ['quality', 'fast'], default: 'quality',
      every_endpoint: true},   // one endpoint takes `mode` for every task, so the panel always shows it
      {key: 'safety_tolerance', type: 'number', default: 4}], variants: {quality: 'flux-3.1-video', fast: 'flux-3.1-video'},
    variant_field: 'mode',
    catalog_endpoints: {
      frames: {required: ['prompt', 'start_frame'], fields: {...common, start_frame: {type: 'string'}}},
      refs: {required: ['prompt', 'references'],
        fields: {...common, references: {type: 'array', maxItems: 8}, video: {type: 'string'}, audio: {type: 'string'}}}}});
  const server = {models: {a: m}, max_generations: 4};
  const frames = C.panel(server, form({rmode: 'frames'}), [{data: 'd'}], '16:9');
  assert.equal(frames.apiInputsHTML, null);   // the start frame comes from slot 1: no extra box
  assert.equal(frames.duration.label, 'Duration (5–20 s)');
  assert.deepEqual(frames.modes, {frames: true, refs: true, ref_edit: false, edit: false, extend: false, motion: false, avatar: false, draft: false});
  assert.equal(C.slotLabel(m, 'frames', 0), 'First frame');
  assert.equal(C.maxRefs(m, 'frames'), 1);
  assert.ok(frames.optionShown.variant && frames.optionShown.safety_tolerance);   // quality/fast in Frames too
  // References mode offers the clip and audio boxes before any image is added, so a clip can be edited alone.
  const refs = C.panel(server, form({rmode: 'refs'}), [], 'auto');
  assert.match(refs.apiInputsHTML, /data-api-input="video"/);
  assert.match(refs.apiInputsHTML, /data-api-input="audio"/);
  assert.equal(refs.aspect, 'auto');
  assert.equal(refs.duration.label, 'Duration (5–20 s)');
  assert.equal(C.maxRefs(m, 'refs'), 8);
  assert.ok(refs.optionShown.variant);
  assert.deepEqual([0, 1, 2].map(i => C.slotLabel(m, 'refs', i)), ['Image 1', 'Image 2', 'Image 3']);
  assert.equal(C.generateRequest(server, form({rmode: 'refs', dur: '12'}), [], '16:9').body.duration, 12);
});

test('panel: a new model resets to its defaults; the same model keeps the user choices', () => {
  const server = {models: {a: img({aspects_edit: ['auto', '1:1']})}, max_generations: 6};
  const fresh = C.panel(server, form({res: '1k', fmt: 'jpeg'}), [], '16:9', {reset: true});
  assert.equal(fresh.aspect, '1:1');
  assert.equal(fresh.resolution, '2k');
  assert.equal(fresh.format, 'png');
  assert.equal(fresh.count.options, 6);
  assert.equal(fresh.count.label, 'Generations (max 6)');
  assert.equal(fresh.modes, null);
  const kept = C.panel(server, form({res: '1k', fmt: 'jpeg', countOptions: 6}), [], '16:9');
  assert.equal(kept.aspect, '16:9');
  assert.equal(kept.resolution, '1k');
  assert.equal(kept.count.options, null);
  assert.equal(kept.optionsHTML, null);
  const edit = C.panel(server, form(), [{url: 'https://x'}], '16:9');
  assert.match(edit.aspectsHTML, /data-a="auto">Auto</);
  assert.equal(edit.aspect, '1:1');
});

test('panel: video modes, hints and duration', () => {
  const server = {models: {a: vid()}};
  const v = C.panel(server, form(), [], null, {reset: true});
  assert.equal(v.mode, 'refs');
  assert.equal(v.modeHint, 'Refs.');
  assert.deepEqual(v.modes, {frames: true, refs: true, ref_edit: false, edit: false, extend: false, motion: false, avatar: false, draft: false});
  assert.equal(v.showModes, true);
  assert.deepEqual(v.duration, {min: 3, max: 10, label: 'Duration (3–10 s)', value: 5});
  const draft = C.panel(server, form({dur: '12'}), [{data: 'x'}], null, {reset: true, draftMode: 'frames'});
  assert.equal(draft.mode, 'frames');
  assert.equal(draft.duration.value, 10);
  assert.equal(draft.aspectsHTML, '<span class="chip on" data-a="auto">Auto (follows the first frame)</span>');
  assert.equal(draft.modeHint, 'Slot 1 is the first frame; slot 2 is an optional last frame.');
  const single = C.panel({models: {a: vid({modes: ['edit'], aspects_edit: ['auto']})}}, form({rmode: 'refs'}), [], null);
  assert.equal(single.mode, 'edit');
  assert.equal(single.showModes, false);
  assert.equal(single.showDuration, false);
});

test('panel: the ref_edit mode keeps its own controls, hint and videos box', () => {
  const m = vid({modes: ['frames', 'refs', 'ref_edit'], mode_max: {frames: 2, refs: 3, ref_edit: 9}, aspects_ref_edit: ['auto', '16:9'],
    slots: {frames: {kind: 'frames', field: 'image', max: 2}, refs: {kind: 'list', field: 'images', max: 3},
      ref_edit: {kind: 'list', field: 'images', max: 9}},
    catalog_endpoints: {text: {required: [], fields: {prompt: {}, duration: {}, resolution: {}}},
      frames: {required: [], fields: {image: {}, prompt: {}, duration: {}, resolution: {}}},
      refs: {required: [], fields: {images: {}, prompt: {}, duration: {}, resolution: {}}},
      ref_edit: {required: ['images', 'videos'], fields: {images: {}, videos: {type: 'array', maxItems: 3},
        prompt: {}, duration: {minimum: 3, maximum: 16}, resolution: {}}}}});
  const v = C.panel({models: {a: m}}, form({rmode: 'ref_edit'}), [{data: 'x'}], null);
  assert.equal(v.mode, 'ref_edit');
  assert.equal(v.modeHint, 'Refs.');
  assert.deepEqual(v.modes, {frames: true, refs: true, ref_edit: true, edit: false, extend: false, motion: false, avatar: false, draft: false});
  assert.equal(v.showDuration, true);
  assert.equal(v.duration.min, 3);
  assert.equal(v.duration.max, 16);
  assert.match(v.apiInputsHTML, /data-api-input="videos"/);
  assert.match(v.apiInputsHTML, /videos \*/);
  assert.doesNotMatch(v.apiInputsHTML, /data-api-input="images"/);
  assert.equal(C.maxRefs(m, 'ref_edit'), 9);
});

test('panel: a video opens at one generation and keeps edits on the same model', () => {
  const server = {models: {a: vid()}, max_generations: 8};
  const previous = form({count: '8'});
  const fresh = C.panel(server, previous, [], null, {reset: true});
  assert.equal(fresh.count.value, '1');
  assert.equal(fresh.count.label, 'Videos (max 8)');
  assert.equal(C.panel(server, previous, [], null).count.value, '8');
});

test('options show with or without reference images', () => {
  const m = img({options: [{key: 'a'}, {key: 'b'}, {key: 'c'}], t2i_only_options: ['a'], edit_only_options: ['b']});
  assert.deepEqual(C.panel({models: {a: m}}, form(), [], null).optionShown, {a: true, b: false, c: true});
  assert.deepEqual(C.panel({models: {a: m}}, form(), [{file: 'f'}], null).optionShown, {a: false, b: true, c: true});
});

test('local prices: per image, extra references, discount and per second', () => {
  const m = img({price: {t2i: {'2k': 0.04}, edit: {'2k': 0.05}, extra_ref: 0.01, free_refs: 1}});
  const server = {models: {a: m}, discounts: {a: 10}};
  assert.deepEqual(C.localPrice(server, form({res: '2k', count: '2'}), []),
    {text: 'Generate · $0.072', title: ''});
  assert.equal(C.localPrice(server, form({res: '2k'}), [{data: 'a'}, {data: 'b'}, {data: 'c'}]).text, 'Generate · $0.063');
  assert.equal(C.localPrice(server, form({res: '2k'}), [{data: 'a'}, {data: 'b'}, {data: 'c'}]).title, '');
  assert.deepEqual(C.localPrice(server, form({res: '1k'}), []), {text: 'Generate', title: ''});
  const v = vid({price: {per_second: {'720p': 0.1}}});
  assert.equal(C.localPrice({models: {a: v}}, form({res: '720p', dur: '6'}), []).text, 'Generate · $0.60');
  const keyed = img({options: [{key: 'q', type: 'select'}], price: {key: 'q', t2i: {high: {'2k': 0.2}}}});
  assert.equal(C.localPrice({models: {a: keyed}}, form({res: '2k', opts: {q: {value: 'high'}}}), []).text, 'Generate · $0.20');
});

test('quote and generate requests', () => {
  const m = vid({options: [{key: 'audio', type: 'bool'}, {key: 'style', type: 'select'}], seed: true});
  const server = {models: {a: m}};
  const f = form({rmode: 'frames', res: '720p', dur: '4', count: '2', seed: '7', opts: {audio: {checked: true, value: 'on'}, style: {value: 'x'}},
    apiInputList: [{name: 'n', type: 'number', value: '2'}]});
  const refs = [{url: 'https://a'}, {data: 'D', name: 'd.png'}];
  assert.deepEqual(C.quoteRequest(server, f, refs, '16:9').body, {model: 'a', aspect: '16:9', resolution: '720p', format: null,
    options: {audio: true, style: 'x'}, reference_count: 2, count: 2, negative: '', duration: 4, ref_mode: 'frames', api_inputs: {n: 2}});
  const g = C.generateRequest(server, f, refs, '16:9').body;
  assert.equal(g.seed, '7');
  assert.deepEqual(g.refs, [{url: 'https://a', slot: 0}, {data: 'D', name: 'd.png', slot: 1}]);
  assert.deepEqual(C.refSnapshot(refs), {1: 'D'});
  assert.equal(C.generateRequest(server, form({apiInputList: [{name: 'j', type: 'object', value: '{'}]}), [], null).error, 'j needs valid JSON');
});

test('several aspects keep the per-aspect count and sum differently priced quotes', () => {
  const server = {models: {a: img({remote_price: true})}};
  const f = form({count: '8', res: '2k', fmt: 'png'});
  const requests = ['4:5', '5:4'].map(aspect => C.generateRequest(server, f, [], aspect).body);
  assert.deepEqual(requests.map(r => [r.aspect, r.count]), [['4:5', 8], ['5:4', 8]]);
  assert.deepEqual(['4:5', '5:4'].map(aspect => C.quoteRequest(server, f, [], aspect).body.count), [8, 8]);
  const button = C.aspectQuoteButton([
    {aspect: '4:5', quote: {total_after_discount_usd: 0.64, note: 'First price.'}},
    {aspect: '5:4', quote: {total_after_discount_usd: 0.8, note: 'Second price.'}},
  ]);
  assert.equal(button.text, 'Generate · $1.44');
  assert.equal(button.title, '');
  const local = {models: {a: img({price: {t2i: {'2k': 0.04}}})}};
  assert.equal(C.localPrice(local, f, [], 2).text, 'Generate · $0.64');
});

test('layer decomposition requires one source and quotes the chosen output cap', () => {
  const m = img({needs_image: true, no_aspect: true, max_refs: 1,
    options: [{key: 'max_images', type: 'number', default: 5}]});
  const server = {models: {layers: m}};
  const f = form({model: 'layers', prompt: '', res: '1k', fmt: 'png', opts: {max_images: {value: '5'}}});
  assert.match(C.quoteRequest(server, f, [], 'auto').error, /source image/);
  assert.match(C.generateRequest(server, f, [], 'auto').error, /source image/);
  const refs = [{url: 'https://example.com/source.png'}];
  assert.equal(C.quoteRequest(server, f, refs, 'auto').body.options.max_images, '5');
  assert.equal(C.generateRequest(server, f, refs, 'auto').body.prompt, '');
  assert.equal(C.slotLabel(m, 'frames', 0), 'Source image');
});

test('moveSlot moves one slot and shifts the slots between', () => {
  const list = ['a', 'b', 'c', 'd'];
  assert.deepEqual(C.moveSlot(list, 0, 2), ['b', 'c', 'a', 'd']);
  assert.deepEqual(C.moveSlot(list, 3, 1), ['a', 'd', 'b', 'c']);
  assert.deepEqual(C.moveSlot(list, 1, 1), list);
  assert.deepEqual(list, ['a', 'b', 'c', 'd']);
});

test('retagPrompt renumbers @image tags to follow their images, keeping each spelling', () => {
  assert.equal(C.retagPrompt('@image1 beside @image 3, lit like @IMAGE2', 3, 0, 2), '@image3 beside @image 2, lit like @IMAGE1');
  assert.equal(C.retagPrompt('@image 2 and @image 9', 4, 3, 0), '@image 3 and @image 9');   // past the slots: as written
  assert.equal(C.retagPrompt('mail me@image1.com, @image10', 2, 0, 1), 'mail me@image1.com, @image10');
  assert.equal(C.retagPrompt('no tags', 3, 0, 2), 'no tags');
});

test('fillUploads finds an uploaded image in the slot it was dragged to', () => {
  const refs = [{data: 'B'}, {url: ' '}, {data: 'A'}];
  const pending = {b1: {0: 'A', 1: 'B'}};
  const batches = [{id: 'b1', uploaded: [{slot: 0, url: 'u0'}, {slot: 1, url: 'u1'}], jobs: [{status: 'running'}]}];
  assert.deepEqual(C.fillUploads(refs, pending, batches).refs, [{data: 'B', url: 'u1'}, {url: ' '}, {data: 'A', url: 'u0'}]);
});

test('fillUploads puts hosted URLs into slots that still hold the same image', () => {
  const refs = [{data: 'A'}, {data: 'B'}, {file: 'C'}];
  const pending = {b1: {0: 'A', 1: 'old', 2: 'C'}};
  const batches = [{id: 'b1', uploaded: [{slot: 0, url: 'u0'}, {slot: 1, url: 'u1'}], jobs: [{status: 'running'}]}];
  const r = C.fillUploads(refs, pending, batches);
  assert.deepEqual(r.refs, [{data: 'A', url: 'u0'}, {data: 'B'}, {file: 'C'}]);
  assert.deepEqual(r.pendingFill, {});
  assert.equal(r.changed, true);
  assert.deepEqual(refs[0], {data: 'A'});
  const waiting = C.fillUploads(refs, pending, [{id: 'b1', jobs: [{status: 'running'}]}]);
  assert.equal(waiting.changed, false);
  assert.deepEqual(waiting.pendingFill, pending);
});

test('results: hidden failures, counts, saved-only jobs and settling', () => {
  const batches = [{id: 'b', jobs: [{id: 'j1', status: 'failed', files: []}, {id: 'j2', status: 'failed', files: ['x.png']},
    {id: 'j3', status: 'running', files: []}]}];
  const v = C.resultsView(batches, ['j1', 'j2', 'gone']);
  assert.equal(v.failedCount, 0);
  assert.equal(v.active, 1);
  assert.deepEqual(v.visible[0].jobs.map(j => j.status), ['saved-only', 'running']);
  assert.equal(C.busy(batches), true);
  const done = [{id: 'b', jobs: [{id: 'j3', status: 'done', files: []}]}];
  assert.equal(C.settled(batches, done), true);
  assert.equal(C.settled(done, done), false);
});

test('results: a search showing only some results keeps the other hidden failures hidden', () => {
  const all = [{id: 'a', prompt: 'red fox', jobs: [{id: 'f1', status: 'failed', files: []}]},
    {id: 'b', prompt: 'blue owl', jobs: [{id: 'f2', status: 'failed', files: []}]}];
  const hidden = ['f1', 'f2'];
  C.resultsView(all.filter(b => b.id === 'a'), hidden);  // the server sent only the search matches
  assert.deepEqual(hidden, ['f1', 'f2']);
  const after = C.resultsView(all, hidden);  // search cleared: everything comes back
  assert.equal(after.failedCount, 0);
  assert.equal(after.visible.length, 0);
});

test('tileRows splits more than 8 tiles into even rows', () => {
  const lens = n => C.tileRows(Array.from({length: n}, (_, i) => i)).map(r => r.length);
  assert.deepEqual(lens(8), [8]);
  assert.deepEqual(lens(10), [5, 5]);
  assert.deepEqual(lens(12), [6, 6]);
  assert.deepEqual(lens(14), [7, 7]);
  assert.deepEqual(lens(20), [7, 7, 6]);
  assert.deepEqual(lens(0), [[]].map(r => r.length));
});

test('isFave reads the job\'s faves record, not the file name', () => {
  const job = {faves: {'/x/fox 1 +++.png': ' +++', '/x/owl.png': ''}};
  assert.equal(C.isFave(job, '/x/fox 1 +++.png'), true);
  assert.equal(C.isFave(job, '/x/owl.png'), true);
  assert.equal(C.isFave(job, '/x/cat +++.png'), false);
  assert.equal(C.isFave({}, '/x/fox 1 +++.png'), false);
  assert.equal(C.isFave({faves: {}}, 'toString'), false);
});
test('faveTip names the mark the star adds or removes, and leaves it out when there is none', () => {
  assert.equal(C.faveTip(false, ' +++'), 'Mark as a fave: adds +++ to the file name');
  assert.equal(C.faveTip(false, ''), 'Mark as a fave');
  assert.equal(C.faveTip(true, '_fav'), 'Fave. Click to remove _fav from the file name.');
  assert.equal(C.faveTip(true, ''), 'Fave. Click to unmark it.');
});
test('batchHTML gives image and video tiles a fave star, filled for faves', () => {
  const b = { id: 'b', model: 'm', prompt: 'p', jobs: [{ id: 'j', status: 'done', files: ['/x/a.png', '/x/b +++.png', '/x/c.mp4', '/x/d.png', '/x/e +++.webm'],
    faves: {'/x/b +++.png': ' +++', '/x/d.png': '', '/x/e +++.webm': ' +++'} }] };
  const html = C.batchHTML({}, b, '', null, '_new');
  assert.equal((html.match(/data-fave=/g) || []).length, 5);
  assert.match(html, /<div class="tile vid"><video [^>]*><\/video><button class="act reveal"[^>]*>.*?<\/button><button class="act fave" data-fave="%2Fx%2Fc.mp4" aria-label="[^"]*" aria-pressed="false" data-tooltip="Mark as a fave: adds _new to the file name">☆/);
  assert.match(html, /<div class="tile vid"><video [^>]*><\/video><button class="act reveal"[^>]*>.*?<\/button><button class="act fave on" data-fave="%2Fx%2Fe%20%2B%2B%2B.webm" aria-label="[^"]*" aria-pressed="true"[^>]*>★/);
  assert.match(html, /class="act fave on" data-fave="%2Fx%2Fb%20%2B%2B%2B.png" aria-label="[^"]*" aria-pressed="true" data-tooltip="Fave. Click to remove \+\+\+ from the file name.">★/);
  assert.match(html, /class="act fave on" data-fave="%2Fx%2Fd.png" aria-label="[^"]*" aria-pressed="true" data-tooltip="Fave. Click to unmark it.">★/);
  assert.match(html, /class="act fave" data-fave="%2Fx%2Fa.png" aria-label="[^"]*" aria-pressed="false" data-tooltip="Mark as a fave: adds _new to the file name">☆/);
  assert.match(C.batchHTML({}, b, '', null, ''), /data-fave="%2Fx%2Fa.png" aria-label="[^"]*" aria-pressed="false" data-tooltip="Mark as a fave">☆/);
});
test('batchHTML gives image and video tiles a reveal button, and 3D and zip tiles none', () => {
  const b = { id: 'b', model: 'm', prompt: 'p', jobs: [{ id: 'j', status: 'done', files: ['/x/a.png', '/x/c.mp4'] }] };
  const html = C.batchHTML({}, b, '', null, '_new');
  assert.equal((html.match(/data-reveal=/g) || []).length, 2);
  assert.match(html, /data-full="%2Fx%2Fa.png"[^>]*><button class="act reveal" data-reveal="%2Fx%2Fa.png" aria-label="Show in folder" data-tooltip="Show in folder"><svg width="14" height="14"/);
  assert.match(html, /<button class="act reveal" data-reveal="%2Fx%2Fa.png"[^>]*>.*?<\/button><button class="act fave" data-fave="%2Fx%2Fa.png"/);
  assert.match(html, /<button class="act reveal" data-reveal="%2Fx%2Fc.mp4" aria-label="Show in folder" data-tooltip="Show in folder"><svg width="14" height="14"/);
  const mesh = {id: 'mesh', model: 'gone', kind: '3d', created: 1, prompt: 'A wooden chair',
    jobs: [{id: 'j', status: 'done', files: ['/x/model.glb', '/x/model.stl', '/x/frames.zip']}]};
  const meshHtml = C.batchHTML({}, mesh, '', null);
  assert.match(meshHtml, /data-model-result="%2Fx%2Fmodel.glb"/);
  assert.doesNotMatch(meshHtml, /data-reveal=/);
});
test('resultJob finds the job that holds an output', () => {
  const j2 = {id: 'j2', files: ['/x/v.mp4']}, bs = [{jobs: [{id: 'j1', files: ['/x/a.png']}]}, {jobs: [j2, {id: 'j3'}]}];
  assert.equal(C.resultJob(bs, '/x/v.mp4'), j2);
  assert.equal(C.resultJob(bs, '/x/none.png'), null);
  assert.equal(C.resultJob(undefined, '/x/a.png'), null);
});
test('renamedVideoBox follows a fave rename in a single video box or a JSON list, and leaves other text as it is', () => {
  assert.equal(C.renamedVideoBox('/x/c.mp4', true, '/x/c.mp4', '/x/c +++.mp4'), '/x/c +++.mp4');
  assert.equal(C.renamedVideoBox('https://h/v.mp4', true, '/x/c.mp4', '/x/c +++.mp4'), 'https://h/v.mp4');
  assert.equal(C.renamedVideoBox('["https://h/v.mp4","C:\\\\o\\\\c.mp4"]', false, 'C:\\o\\c.mp4', 'C:\\o\\c +++.mp4'),
    JSON.stringify(['https://h/v.mp4', 'C:\\o\\c +++.mp4']));
  const other = '[ "https://h/v.mp4" ]';
  assert.equal(C.renamedVideoBox(other, false, '/x/c.mp4', '/x/c +++.mp4'), other);
  assert.equal(C.renamedVideoBox('not json /x/c.mp4', false, '/x/c.mp4', '/x/c +++.mp4'), 'not json /x/c.mp4');
  assert.equal(C.renamedVideoBox('', false, '/x/c.mp4', '/x/c +++.mp4'), '');
});
test('exportDropFile names the .txt only after one of the dragged batch\'s own outputs', () => {
  const batches = [{id: 'a', jobs: [{files: ['a1.png']}, {files: ['a2.png']}]}, {id: 'b', jobs: [{files: ['b1.png']}]}];
  assert.equal(C.exportDropFile(batches, 'a', 'a2.png'), 'a2.png');
  assert.equal(C.exportDropFile(batches, 'a', 'b1.png'), null);
  assert.equal(C.exportDropFile(batches, 'a', null), null);
  assert.equal(C.exportDropFile(batches, 'x', 'a1.png'), null);
});
test('batchHTML makes Export .txt a draggable button', () => {
  const html = C.batchHTML({m: {label: 'M'}}, {id: 'b', model: 'm', prompt: 'p', jobs: [{id: 'j', status: 'done', files: ['a.png']}]}, '1:00', null);
  assert.match(html, /<span class="mini" role="button" tabindex="0" draggable="true" data-export="b"/);
});
test('batchHTML escapes the prompt and counts generations', () => {
  const html = C.batchHTML({m: {label: 'M'}}, {id: 'b', model: 'm', prompt: '<x>', aspect: '16:9', jobs: [{id: 'j', status: 'done', files: ['a.png']}]}, '1:00', null);
  assert.match(html, /&lt;x&gt;/);
  assert.match(html, /1 gen</);
  assert.match(html, /--a:1\.7777/);
  assert.match(html, /data-export="b"/);
});

test('saved prompts viewer: whole text as written, Edit and Remove, the draft and the undo row', () => {
  const text = 'a <red> door,\nno doors at all';
  const prompts = [{id: 'a', text, kind: 'image'}, {id: 'b', text: 'a blue sky', kind: 'image'}];
  const r = C.promptViewerRows(prompts, '', 'image', null, null, null);
  assert.equal(r.count, '2 prompts');
  assert.ok(r.html.includes('<div class="pvtext" dir="auto">a &lt;red&gt; door,\nno doors at all</div>'));   // line breaks and contradictions kept
  assert.match(r.html, /data-pvedit="a"/); assert.match(r.html, /data-pvdel="b"/);
  assert.doesNotMatch(r.html, /data-pvundo/);
  // The prompt being edited shows its draft in a text box and stays listed when the search no longer matches it.
  const e = C.promptViewerRows(prompts, 'sky', 'image', 'a', 'a draft', {text: 'gone', kind: 'image'});
  assert.equal(e.count, 'Showing 2 of 2 prompts');
  assert.match(e.html, /<textarea class="pvedit"[^>]*>a draft<\/textarea>/);
  assert.match(e.html, /data-pvsave="a"/); assert.match(e.html, /Undo delete: gone/);
  // The undo row belongs to the kind it was removed from.
  assert.doesNotMatch(C.promptViewerRows(prompts, '', 'video', null, null, {text: 'gone', kind: 'image'}).html, /Undo delete/);
  assert.match(C.promptViewerRows([], 'x', 'image', null, null, null).html, /No matching prompts/);
});

test('saved prompts viewer: search and replace marks matches, ticks every match and counts what changes', () => {
  const prompts = [{id: 'a', text: 'a Red  door, no red at all', kind: 'image'}, {id: 'b', text: 'red <sky>', kind: 'image'},
    {id: 'c', text: 'a blue sky', kind: 'image'}];
  const r = C.promptViewerRows(prompts, ' red ', 'image', null, null, null);
  assert.deepEqual(r.matched, ['a', 'b']); assert.deepEqual(r.ticked, ['a', 'b']);
  assert.ok(r.html.includes('a <mark>Red</mark>  door, no <mark>red</mark> at all'));
  assert.ok(r.html.includes('<mark>red</mark> &lt;sky&gt;'));
  assert.equal((r.html.match(/class="pvpick"/g) || []).length, 2);
  // Unticked prompts keep their row but lose the tick; the prompt being edited gets no checkbox.
  const u = C.promptViewerRows(prompts, 'red', 'image', 'a', 'draft', null, ['b']);
  assert.deepEqual(u.ticked, []); assert.deepEqual(u.matched, ['b']);
  assert.match(u.html, /data-pvpick="b"(?! checked)/); assert.doesNotMatch(u.html, /data-pvpick="a"/);
  // No search, no checkboxes or marks.
  assert.doesNotMatch(C.promptViewerRows(prompts, '', 'image', null, null, null).html, /pvpick|<mark>/);
  // The pattern is literal: no regular expressions, and $ patterns in the replacement are kept as typed.
  const p = C.promptFindPattern('sky (1.5) *');
  assert.equal('A  SKY (1.5) * end'.replace(p, () => '$1'), 'A  $1 end');
  assert.equal(C.promptFindPattern('   '), null);
  // Replace counts only ticked prompts whose text changes.
  assert.deepEqual(C.promptReplaceIds(prompts, 'red', 'blue', ['a', 'b', 'c']), ['a', 'b']);
  assert.deepEqual(C.promptReplaceIds(prompts, 'red', 'red', ['a', 'b']), ['a']);   // only the case of 'Red' changes
  assert.equal(C.replaceButtonText(2), 'Replace in 2 prompts'); assert.equal(C.replaceButtonText(1), 'Replace in 1 prompt');
  // The Undo row belongs to the kind the replace changed.
  const undo = {kind: 'image', changed: [{id: 'a', old: 'x', new: 'y'}, {id: 'b', old: 'x', new: 'z'}]};
  assert.match(C.promptViewerRows(prompts, '', 'image', null, null, null, [], undo).html, /data-pvundoreplace="1">↩ Undo replace in 2 prompts/);
  assert.doesNotMatch(C.promptViewerRows(prompts, '', 'video', null, null, null, [], undo).html, /pvundoreplace/);
});

test('saved prompts: kinds, search rows and the undo row', () => {
  const all = [{id: '1', text: 'a red fox in the snow', kind: 'image', successes: 1, rejections: 1}, {id: '2', text: 'a slow pan', kind: 'video'}];
  const images = C.promptsOfKind(all, 'image');
  assert.deepEqual(images.map(p => p.id), ['1']);
  const rows = C.promptRows(images, '  FOX ', {text: 'gone'}, 'image');
  assert.equal(rows.count, 'Showing 1 of 1 prompt');
  assert.match(rows.html, /Undo delete: gone/);
  assert.match(rows.html, /50% \(1\/2\)/);
  assert.match(C.promptRows(images, 'zebra', null, 'image').html, /No matching prompts/);
  assert.equal(C.savedPromptFor({m: vid()}, all, {model: 'm', prompt: ' a slow pan '}).id, '2');
  assert.equal(C.savedPromptFor({m: vid()}, all, {model: 'm', prompt: ''}), null);
  assert.equal(C.promptsHeader('image', images).remixDisabled, true);
  const long = 'a red fox sleeps under a tall oak tree in the quiet morning forest light';
  const refs = ['@image 1', '@ image 2', '@IMAGE3'].map((tag, i) => ({id: 'r' + i, text: `${long} ${tag}`, kind: 'image'}));
  assert.deepEqual(C.remixable([...refs, {id: 'k', text: long, kind: 'image'}]).map(p => p.id), ['k']);
  assert.deepEqual(C.remixable([{id: 'e', text: `${long} mail me @images`, kind: 'image'}]).map(p => p.id), ['e']);
  assert.deepEqual(C.newPrompt(all, '  a red fox in the snow ', 'image'), {error: 'This prompt is already in your saved image prompts.'});
  // Remix styles: no menu when the server offers Splice only; a remembered style the server dropped falls back.
  assert.deepEqual(C.remixStyles({remix_styles: ['splice']}), []);
  assert.deepEqual(C.remixStyles({}), []);
  const styles = C.remixStyles({remix_styles: ['splice', 'swap', 'mystery', 'surprise']});
  assert.deepEqual(styles.map(s => [s.value, s.label]), [['splice', 'Splice'], ['swap', 'Cast swap'], ['surprise', 'Surprise me']]);
  assert.equal(C.remixStyle({remix_styles: ['splice', 'swap']}, 'swap'), 'swap');
  assert.equal(C.remixStyle({remix_styles: ['splice']}, 'swap'), 'splice');
  assert.equal(C.remixStyle({remix_styles: ['splice', 'fever']}, ''), 'fever');
  assert.equal(C.remixStyle({remix_styles: ['splice', 'fever']}, 'splice'), 'splice');
  const ready = [{id: 'a', text: long, kind: 'image'}, {id: 'b', text: long + ' at dusk', kind: 'image'}];
  assert.match(C.promptsHeader('image', ready, 'crossover').remixTitle, /subjects of two saved prompts/);
  assert.match(C.promptsHeader('image', ready).remixTitle, /shared wording/);
  assert.equal(C.remixMessage('mutate'), 'Mutate: remixed from saved prompts. Review and edit before generating.');
  assert.equal(C.remixMessage('splice'), 'Remixed from two saved prompts. Review and edit before generating.');
  assert.equal(C.remixMessage('swap', true), 'Cast swap: remixed from this prompt and a saved prompt. Review and edit before generating.');
  assert.equal(C.remixMessage('splice', true), 'Remixed from this prompt and a saved prompt. Review and edit before generating.');
  assert.ok(styles.every(s => s.title), 'every style has a hover description');
  assert.equal(C.remixAnchor(true, ' a fox '), ' a fox ');
  assert.equal(C.remixAnchor(true, '   '), undefined);
  assert.equal(C.remixAnchor(false, 'a fox'), undefined);
  const remix = { kind: 'image', prompt: 'a fox in a hat' };
  assert.equal(C.remixShown(remix, 'image', 'a fox in a hat'), true);
  assert.equal(C.remixShown(remix, 'image', 'a fox in a cap'), false);
  assert.equal(C.remixShown(remix, 'video', 'a fox in a hat'), false);
  assert.equal(C.remixShown(null, 'image', 'a fox in a hat'), false);
  assert.deepEqual(C.newPrompt(all, ' new ', 'video'), {text: 'new', kind: 'video'});
});

test('model picker: provider names for shared labels and the NSFW group', () => {
  const server = {models: {a: img({label: 'X'}), b: img({label: 'X', provider: 'bfl'}), s: img({label: 'S', nsfw: true})},
    provider_labels: {wavespeed: 'WaveSpeed', bfl: 'Black Forest Labs'}, nsfw_group: 'Spicy'};
  const html = C.modelPickerHTML(server);
  assert.match(html, />X \(WaveSpeed\)</);
  assert.match(html, />X \(Black Forest Labs\)</);
  assert.match(html, /<optgroup label="Spicy">/);
  assert.doesNotMatch(C.modelPickerHTML({...server, nsfw_group: null}), /Spicy/);
  assert.equal(C.modelCountText({...server, visible_models: ['a']}, ['a', 'b']), '3 available · 2 will be in picker after saving');
});

test('model checkboxes: provider filter and provider tags', () => {
  const server = {models: {a: img({label: 'X'}), b: img({label: 'Y', provider: 'bfl'}), c: img({label: 'Z', provider: 'bfl'})},
    provider_labels: {wavespeed: 'WaveSpeed', bfl: 'Black Forest Labs', fal: 'fal'}};
  const html = C.providerFilterHTML(server, 'bfl');
  assert.match(html, /^<option value="">All providers \(3\)<\/option><option value="bfl" selected>Black Forest Labs \(2\)<\/option>/);
  assert.match(html, /<option value="wavespeed">WaveSpeed \(1\)<\/option>$/);
  assert.equal(C.providerFilterHTML({...server, models: {b: server.models.b}}), '');
  assert.match(C.modelChecksHTML(server), /data-provider="bfl"[^>]*><input type="checkbox" data-model-visible="b"/);
});

test('discount tags in the model list', () => {
  const server = {models: {a: {label: 'A'}, b: {label: 'B'}, c: {label: 'C'}}, visible_models: ['a'], discounts: {a: 10, b: 0}};
  assert.equal(C.discTag(server, 'a'), '10% off');
  assert.equal(C.discTag(server, 'b'), '');
  assert.equal(C.discTag(server, 'c'), '');
  const html = C.modelChecksHTML(server);
  assert.match(html, /data-disc-tag="a">10% off<\/span>/);
  assert.match(html, /data-disc-tag="b" hidden><\/span>/);
});

test('advanced provider help uses escaped popup text without inline explanations', () => {
  const html = C.advancedHTML({providers: {demo: {label: 'Demo', values: {}, options: {
    enabled: {type: 'bool', label: 'Enabled', default: true, help: 'Use "fast" & safe settings'},
    rate: {type: 'number', label: 'Rate', default: 1, help: 'Rate description'},
    url: {type: 'url', label: 'URL', default: '', help: 'Address description'},
  }}}});
  assert.match(html, /data-tooltip="Use &quot;fast&quot; &amp; safe settings"/);
  assert.match(html, /data-tooltip="Rate description"/);
  assert.match(html, /data-tooltip="Address description"/);
  assert.doesNotMatch(html, /<small/);
});

test('options panel helpers', () => {
  assert.deepEqual(C.advancedValues('8000', [{provider: 'bfl', option: 'rate', type: 'number', value: ''},
    {provider: 'bfl', option: 'on', type: 'bool', checked: true}, {provider: 'ws', option: 'url', type: 'url', value: 'https://x'}]),
    {listen_port: 8000, lan_https_port: 9443, providers: {bfl: {rate: null, on: true}, ws: {url: 'https://x'}}});
  assert.equal(C.advancedValues('8000', [], '9555').lan_https_port, 9555);
  assert.deepEqual(C.maxGenerations('3'), {value: 3});
  assert.ok(C.maxGenerations('2.5').error);
  assert.equal(C.keyView({key: 'ready', remembered: true}).warn, null);
  assert.match(C.keyView({key: 'locked'}).warn, /locked/);
  // Any provider with a usable key clears the warning; none shows one pointing at API keys.
  assert.equal(C.keyView({key: 'missing', providers: [{name: 'bfl', key: 'ready'}]}).warn, null);
  assert.match(C.keyView({key: 'missing', providers: [{name: 'bfl', key: 'missing'}]}).warn, /API keys/);
  const server = {key: 'locked', providers: [{name: 'wavespeed', key: 'locked'}, {name: 'bfl', key: 'missing'}]};
  assert.equal(C.providerKeyState(server, {provider: 'wavespeed'}), 'locked');
  assert.equal(C.providerKeyState(server, {provider: 'bfl'}), 'missing');
  const rows = C.providerKeysHTML([{name: 'bfl', label: 'Black Forest Labs', key: 'missing', models: 11, key_page: 'https://x/'},
    {name: 'wavespeed', label: 'WaveSpeed', key: 'ready', models: 1, key_page: null}]);
  assert.match(rows, /data-provider-key="bfl"/);
  assert.match(rows, /11 models/);
  assert.match(rows, /1 model</);
  assert.match(rows, /Get a key/);
  assert.equal((rows.match(/data-provider-remove/g) || []).length, 1);  // only the provider with a key
  assert.deepEqual(C.providerSavedText({provider: 'Black Forest Labs', credits: 250, balance_usd: 2.5, added_models: ['a', 'b']}),
    {text: 'Black Forest Labs key saved. Black Forest Labs balance: 250 credits ($2.50). 2 models added to the picker.', bad: false});
  assert.equal(C.balanceText({provider: 'fal', balance_unavailable: true}), 'fal balance unavailable with this key.');
  assert.deepEqual(C.providerSavedText({provider: 'fal', balance_unavailable: true, added_models: ['x']}),
    {text: 'fal key verified. Balance is unavailable with this key. 1 model added to the picker.', bad: false});
  // Switch on a cheaper version whose provider has no key opens that key field instead.
  const cheap = {models: {a: {label: 'A', provider: 'wavespeed', kind: 'image'}, b: {label: 'A', provider: 'bfl', kind: 'image'}},
    provider_labels: {wavespeed: 'WaveSpeed', bfl: 'Black Forest Labs'}, key: 'ready',
    cheaper: {a: {model: 'b', price: 0.01, current_price: 0.02}}, providers: [{name: 'bfl', key: 'missing'}]};
  assert.deepEqual([C.cheaperView(cheap, 'a').button, C.cheaperView(cheap, 'a').needsKey], ['Add key', 'bfl']);
  assert.match(C.cheaperView(cheap, 'a').title, /Paste your Black Forest Labs key/);
  const keyed = C.cheaperView({...cheap, providers: [{name: 'bfl', key: 'ready'}]}, 'a');
  assert.deepEqual([keyed.button, keyed.needsKey], ['Switch', null]);
  assert.equal(C.providerSavedText({provider: 'WaveSpeed', check_error: 'Balance check failed: no', added_models: []}).bad, true);
  const sync = C.discSyncView({checking: false, changes: [{label: 'M', from: 5, to: 10}]}, 'today');
  assert.equal(sync.msg, 'Checked today.');
  assert.equal(sync.bad, false);
  assert.match(sync.changesHTML, /10% off \(new discount, was 5%\)/);
  assert.doesNotMatch(sync.changesHTML, /not in your picker/);
  assert.match(C.discSyncView({changes: [{label: 'M', from: 0, to: 10, in_picker: false}]}, null).changesHTML, /· not in your picker/);
  assert.equal(C.discSyncView({}, null).bad, true);
  assert.match(C.discSyncView({changes: [{label: 'K', provider: 'fal', from_price: 0.01, to_price: 0.008, unit: 'image'}]}, null).changesHTML,
    /K<\/b>: \$0\.008 per image \(price drop from fal, was \$0\.01\)/);
  const updates = [{id: 'a/b', name: 'AB', type: 'video'}, {id: 'x/y', name: 'XY', type: 'text-to-image', provider: 'fal'}];
  assert.match(C.modelUpdatesHTML(updates), /wavespeed\.ai\/models\/a\/b.*WaveSpeed · video.*fal\.ai\/models\/x\/y.*fal · text-to-image/);
  assert.equal(C.modelUpdatesCopy(updates), 'WaveSpeed a/b video\nfal x/y text-to-image');
  const notes = [{id: 'flux-tools/relight-v1', name: 'FLUX Relight', type: 'image', provider: 'bfl', url: 'https://docs.bfl.ml/release-notes'}];
  assert.match(C.modelUpdatesHTML(notes), /href="https:\/\/docs\.bfl\.ml\/release-notes".*Black Forest Labs · image/);
  assert.equal(C.modelUpdatesCopy(notes), 'Black Forest Labs flux-tools/relight-v1 image');
});

test('draftValues restores what the panel can show', () => {
  const m = img({options: [{key: 'hd', type: 'bool'}, {key: 'q', type: 'select'}]});
  const v = C.draftValues(m, {aspect: '16:9', resolution: '4k', format: 'jpeg', options: {hd: 1, q: 'x'}, api_inputs: {a: [1], b: 2},
    seed: -1, count: 12, prompt: 'p'}, ['1:1', '16:9'], 8);
  assert.equal(v.aspect, '16:9');
  assert.equal(v.resolution, null);
  assert.equal(v.format, 'jpeg');
  assert.deepEqual(v.options, [{key: 'hd', bool: true, value: true}, {key: 'q', bool: false, value: 'x'}]);
  assert.deepEqual(v.apiInputs, {a: '[1]', b: '2'});
  assert.equal(v.seed, '');
  assert.equal(v.extraCount, '12');
  assert.equal(v.count, '12');
});

test('promptPopoverPlace opens above when there is more room there', () => {
  const pane = {top: 0, bottom: 900, right: 1400, width: 1000};
  const low = C.promptPopoverPlace(pane, {top: 850, bottom: 870, right: 1300}, 400, 900);
  assert.equal(low.bottom, '100%');
  const high = C.promptPopoverPlace(pane, {top: 50, bottom: 70, right: 1300}, 400, 900);
  assert.equal(high.top, '100%');
  assert.equal(high.width, '600px');
});

test('@image tags are marked; tags without an image in their slot are marked missing', () => {
  const refs = [{url: 'https://x/a.png'}, {}, {file: '/b.png'}];
  assert.equal(C.tagHTML('put @image 1 in <b> @Image3, not me@image1.com or @image 2', refs),
    'put <mark class="reftag">@image 1</mark> in &lt;b&gt; <mark class="reftag">@Image3</mark>, not me@image1.com or ' +
    '<mark class="reftag missing">@image 2</mark>');
  assert.equal(C.tagHTML('@image1 and @image 1', refs), '<mark class="reftag">@image1</mark> and <mark class="reftag">@image 1</mark>');
  assert.equal(C.tagHTML('@image 9'), '<mark class="reftag">@image 9</mark>');   // no slots given: no missing check
  assert.equal(C.tagHTML('@image 4', refs), '<mark class="reftag missing">@image 4</mark>');
  assert.equal(C.promptBackdropHTML('a\n', refs), 'a\n ');
  assert.equal(C.promptBackdropHTML('', refs), ' ');
});

test('FLUX 3 Video resolutions show their delivered size for the chosen shape', () => {
  const m = vid({resolutions: ['hd', 'uhd'], resolution_sizes: {'16:9': {hd: '1280×704', uhd: '3840×2176'}, '9:16': {hd: '704×1280', uhd: '2176×3840'}}});
  assert.equal(C.resolutionLabel(m, 'hd', '9:16'), '704×1280');
  assert.equal(C.resolutionLabel(m, 'uhd', 'auto'), '3840×2176 at 16:9');
  assert.equal(C.resolutionLabel(vid(), '720p', '16:9'), '720p');
  assert.equal(C.resolutionOptionsHTML(m, ['hd', 'uhd'], '16:9'), '<option value="hd">1280×704</option><option value="uhd">3840×2176</option>');
});

test('aspect chips: each ratio gets a shape icon fitted to 16×12', () => {
  assert.deepEqual(C.aspectShape('16:9'), {w: 16, h: 9});
  assert.deepEqual(C.aspectShape('9:16'), {w: 6.8, h: 12});
  assert.deepEqual(C.aspectShape('1:1'), {w: 12, h: 12});
  assert.deepEqual(C.aspectShape('8:1'), {w: 16, h: 2});
  assert.equal(C.aspectShape('auto'), null);
  const html = C.aspectChipsHTML(['auto', '21:9'], '21:9', 'Auto');
  assert.match(html, /data-a="auto">Auto</);
  assert.match(html, /<span class="chip on" data-a="21:9"><i class="ar" aria-hidden="true"><i style="width:16px;height:6.9px"><\/i><\/i>21:9<\/span>/);
});

test('aspect chips follow the order the user dragged them into', () => {
  assert.deepEqual(C.orderAspects(['1:1', '16:9', '9:16', '4:3'], ['9:16', 'gone', '1:1', '9:16']), ['9:16', '1:1', '16:9', '4:3']);
  assert.deepEqual(C.orderAspects(['1:1', '16:9'], []), ['1:1', '16:9']);
  // 4:3 dragged onto 1:1; auto, from the model's other list, stays in the order after them
  assert.deepEqual(C.movedAspectOrder(['1:1', '16:9', '4:3'], ['auto', '16:9'], 2, 0), ['4:3', '1:1', '16:9', 'auto']);
  const m = img();
  const d = C.defaultsFromForm(m, form({res: '1k'}), '1:1', ['16:9', '1:1']);
  assert.deepEqual(d.aspect_order, ['16:9', '1:1']);
  assert.ok(!('aspect_order' in C.defaultsFromForm(m, form({res: '1k'}), '1:1')));
  assert.deepEqual(C.draftValues(m, d, ['1:1', '16:9'], 8).aspectOrder, ['16:9', '1:1']);
  assert.equal(C.draftValues(m, {aspect: '1:1'}, ['1:1'], 8).aspectOrder, null);
});

test('cheaperView offers the cheaper provider of the selected model', () => {
  const server = {provider_labels: {wavespeed: 'WaveSpeed', bfl: 'Black Forest Labs'},
    models: {a: img({label: 'K'}), b: img({label: 'K', provider: 'bfl'}), v: vid()},
    cheaper: {a: {model: 'b', price: 0.009, current_price: 0.01}}};
  assert.deepEqual(C.cheaperView(server, 'a'), {model: 'b', needsKey: null, button: 'Switch',
    text: '💰 $0.009 per image from Black Forest Labs (WaveSpeed: $0.01)',
    title: 'Load K from Black Forest Labs in the picker. Prices are at default settings.',
    flag: '⚑ Cheaper from Black Forest Labs: save $0.001 per image'});
  assert.equal(C.cheaperView(server, 'b'), null);
  assert.equal(C.cheaperView(server, 'v'), null);
  assert.equal(C.cheaperView({...server, cheaper: {a: {model: 'gone', price: 1, current_price: 2}}}, 'a'), null);
  assert.equal(C.cheaperView({models: server.models}, 'a'), null);
});

test('defaultsFromForm keeps the settings but not the prompt or references', () => {
  const m = img({options: [{key: 'hd', type: 'bool'}, {key: 'q', type: 'select'}], seed: true, negative: true});
  const d = C.defaultsFromForm(m, form({res: '1k', fmt: 'jpeg', count: '3', seed: '7', neg: 'blur', prompt: 'secret',
    opts: {hd: {checked: true}, q: {value: 'high'}}, apiInputs: {x: '1'}}), '16:9');
  assert.deepEqual(d, {aspect: '16:9', resolution: '1k', format: 'jpeg', options: {hd: true, q: 'high'}, api_inputs: {x: '1'},
    negative: 'blur', seed: '7', count: '3'});
  const v = C.defaultsFromForm(vid(), form({rmode: 'refs', dur: '8', res: '720p'}), '16:9');
  assert.equal(v.ref_mode, 'refs');
  assert.equal(v.duration, '8');
  assert.equal(v.format, null);
  assert.ok(!('seed' in v) && !('negative' in v) && !('prompt' in v));
});

test('saved defaults read back through draftValues', () => {
  const m = img({options: [{key: 'q', type: 'select'}]});
  const v = C.draftValues(m, C.defaultsFromForm(m, form({res: '1k', fmt: 'png', count: '2', neg: 'x', opts: {q: {value: 'low'}}}), '1:1'),
    ['1:1', '16:9'], 8);
  assert.equal(v.aspect, '1:1');
  assert.equal(v.resolution, '1k');
  assert.equal(v.count, '2');
  assert.equal(v.negative, null);   // this model has no negative prompt
  assert.deepEqual(v.options, [{key: 'q', bool: false, value: 'low'}]);
  assert.equal(v.prompt, undefined);
});

test('the language closest to the browser languages', () => {
  const codes = ['en-US', 'en-GB', 'de', 'pt-BR', 'pt-PT', 'zh-Hans', 'zh-Hant', 'sw', 'nb', 'fil'];
  assert.equal(C.matchLanguage(['en-US'], codes), 'en-US');
  assert.equal(C.matchLanguage(['en'], codes), 'en-US');
  assert.equal(C.matchLanguage(['en-NZ'], codes), 'en-GB');
  assert.equal(C.matchLanguage(['de-AT', 'en'], codes), 'de');
  assert.equal(C.matchLanguage(['pt'], codes), 'pt-BR');
  assert.equal(C.matchLanguage(['pt-AO'], codes), 'pt-PT');
  assert.equal(C.matchLanguage(['zh-TW'], codes), 'zh-Hant');
  assert.equal(C.matchLanguage(['zh-CN'], codes), 'zh-Hans');
  assert.equal(C.matchLanguage(['sw-KE'], codes), 'sw');
  assert.equal(C.matchLanguage(['no'], codes), 'nb');
  assert.equal(C.matchLanguage(['xx-YY', 'fr', 'sw-TZ'], codes), 'sw');   // the first available one wins
  assert.equal(C.matchLanguage(['fr'], codes), 'en-US');
  assert.equal(C.chosenLanguage({choice: 'auto', system: 'de'}), 'de');
  assert.equal(C.chosenLanguage({choice: 'sw', system: 'de'}), 'sw');
  assert.equal(C.languageLocale({choice: 'auto', system: 'en-GB'}, 'en-NZ'), 'en-NZ');
  assert.equal(C.languageLocale({choice: 'de', system: 'en-GB'}, 'en-NZ'), 'de');
});

test('t and tn read the chosen language and fall back to English', () => {
  try {
    assert.equal(C.t('Saved.'), 'Saved.');
    assert.equal(C.tn(1, '{n} prompt', '{n} prompts'), '1 prompt');
    assert.equal(C.tn(3, '{n} prompt', '{n} prompts'), '3 prompts');
    C.setLanguage('ru', {'Saved.': 'Сохранено.', 'Generate · {price}': 'Создать · {price}',
      '{n} prompts': {one: '{n} промпт', few: '{n} промпта', many: '{n} промптов', other: '{n} промпта'}});
    assert.equal(C.t('Saved.'), 'Сохранено.');
    assert.equal(C.t('Done.'), 'Done.');   // missing: English
    assert.equal(C.tn(1, '{n} prompt', '{n} prompts'), '1 промпт');
    assert.equal(C.tn(3, '{n} prompt', '{n} prompts'), '3 промпта');
    assert.equal(C.tn(5, '{n} prompt', '{n} prompts'), '5 промптов');
    const sp = x => x.replace(/\s/g, ' ');   // Intl spaces are non-breaking
    assert.equal(sp(C.money(1234.5)), '1 234,50 $');   // the language's number format
    assert.equal(sp(C.quoteButton({total_after_discount_usd: 2, note: ''}).text), 'Создать · 2,00 $');
  } finally { C.setLanguage('en-US'); }
  assert.equal(C.money(1234.5), '$1,234.50');
});

test('the language menu', () => {
  const lg = {choice: 'auto', system: 'sw', choices: [{code: 'en-US', name: 'English (US)', english: 'English (US)'},
    {code: 'sw', name: 'Kiswahili', english: 'Swahili'}, {code: 'de', name: 'Deutsch', english: 'German'}]};
  assert.equal(C.languageOptionsHTML(lg), '<option value="auto" selected>Automatic · from your system (Kiswahili)</option>'
    + '<option value="en-US">English (US)</option><option value="de">Deutsch · German</option><option value="sw">Kiswahili · Swahili</option>');
  assert.match(C.languageOptionsHTML({...lg, choice: 'de'}), /<option value="de" selected>/);
  assert.equal(C.languageDir({choices: [{code: 'ar', dir: 'rtl'}]}, 'ar'), 'rtl');
  assert.equal(C.languageDir({choices: [{code: 'ar', dir: 'rtl'}]}, 'de'), 'ltr');
});

test('every language file has well-formed placeholders and plural forms', () => {
  const r = require('../tools/i18n.js').check();   // missing keys show in English and do not fail
  assert.deepEqual(r.problems, []);
});

test('translation extraction includes static theme controls after the head scripts', () => {
  const {plain} = require('../tools/i18n.js').keys();
  for (const key of ['Colour theme', 'Dark teal', 'Dark purple', 'Charcoal and sage',
    'Midnight blue and slate', 'Random theme at startup', 'Warm graphite and amber',
    'Ink and muted olive', 'Deep aubergine and pewter', 'Monochrome', 'Espresso and soft copper', 'Garnet and ivory', 'Claret and pearl', 'Scarlet and graphite', 'Crimson and steel', 'Cardinal red', 'Oxblood red',
    'Green phosphor CRT', 'Amber phosphor CRT']) {
    assert.ok(plain.includes(key), `missing static page key: ${key}`);
  }
  assert.ok(!plain.some(key => key.includes('const ') || key.includes('--bg:')));
});

test('frameDuration averages the frame gaps and ignores skipped frames', () => {
  assert.equal(C.frameDuration([]), 0);
  assert.equal(C.frameDuration([0.5]), 0);
  assert.ok(Math.abs(C.frameDuration([0, 0.16, 0.2, 0.24, 0.28]) - 0.04) < 1e-9);
  assert.ok(Math.abs(C.frameDuration([0, 0.033, 0.067, 0.1, 0.133, 0.167]) - 0.0334) < 1e-9);
});

test('frameStepTime lands in the middle of the frame n steps away, within the video', () => {
  assert.ok(Math.abs(C.frameStepTime(1, 1.01, 0.04, 1, 3) - 1.06) < 1e-9);
  assert.ok(Math.abs(C.frameStepTime(1, 1.01, 0.04, -1, 3) - 0.98) < 1e-9);
  assert.equal(C.frameStepTime(0, 0, 0.04, -1, 3), 0);
  assert.ok(Math.abs(C.frameStepTime(2.96, 2.97, 0.04, 1, 3) - 2.98) < 1e-9);
  assert.ok(Math.abs(C.frameStepTime(null, 1.5, 0.04, 1, NaN) - 1.54) < 1e-9);
});

test('networkView shows the Windows step WSL still needs, then the address and code', () => {
  const net = over => ({on: true, url: 'https://192.168.1.5:9443', code: '123456', qr: '<svg/>', error: '', devices: [], windows: null, ...over});
  assert.deepEqual(C.networkView({on: false}), {on: false, windows: null, ready: false, note: '', devices: []});
  assert.equal(C.networkView(net()).ready, true);
  const nat = over => ({mode: 'nat', address: '192.168.1.5', forward: false, stale: false, firewall: false, public: false, ...over});
  const todo = C.networkView(net({url: '', windows: nat()}));
  assert.equal(todo.windows.button, true);
  assert.match(todo.windows.text, /port forward and a firewall rule/);
  assert.equal(todo.ready, false);
  assert.equal(todo.note, '');
  const moved = C.networkView(net({url: '', windows: nat({stale: true, firewall: true})}));
  assert.equal(moved.windows.button, true);
  assert.match(moved.windows.text, /new address/);
  assert.equal(C.networkView(net({windows: nat({forward: true, firewall: true})})).windows, null);
  const mirrored = C.networkView(net({windows: {mode: 'mirrored', address: '', forward: true, stale: false, firewall: false, public: false}}));
  assert.match(mirrored.windows.text, /adds a firewall rule/);
  const ready = C.networkView(net({windows: {mode: 'mirrored', address: '', forward: true, stale: false, firewall: true, public: true}}));
  assert.equal(ready.windows, null);
  assert.match(ready.note, /public/);
  assert.match(C.networkView(net({url: ''})).note, /not connected/);
  const rows = C.devicesHTML(C.networkView(net({devices: [{id: 'a1', name: 'iPhone · <Safari>', paired: 1767225600}]})).devices);
  assert.match(rows, /data-remove-device="a1"/);
  assert.match(rows, /&lt;Safari&gt;/);
});

test('developer mode: CSS path from the nearest id, page state and debug info without prompt text', () => {
  assert.equal(C.devCssPath([{tag: 'BUTTON', nth: 2, of: 3}, {tag: 'DIV', nth: 1, of: 1}, {tag: 'SECTION', id: 'network'}, {tag: 'DIV', id: 'modal'}]),
    '#network > div > button:nth-of-type(2)');
  assert.equal(C.devCssPath([{tag: 'SPAN', nth: 1, of: 1}, {tag: 'BODY', nth: 1, of: 1}]), 'body > span');
  const server = {models: {a: vid({label: 'Vid'})}, provider_labels: {wavespeed: 'WaveSpeed'}, providers: [{label: 'WaveSpeed', key: 'ready'}]};
  const f = form({prompt: 'secret prompt words', neg: 'secret negative', rmode: 'refs', apiInputList: [{name: 'lyrics', value: 'secret lyrics'}]});
  assert.deepEqual(C.devPage(server, f, 'Options'), {model: 'a (Vid, WaveSpeed)', mode: 'refs', open: 'Options', language: C.languageCode()});
  const text = C.debugInfoText(server, f, {version: 'v1.2.3', userAgent: 'UA', viewport: '800×600 at 1x', currency: 'USD', local: true,
    refs: [{url: 'u'}, {}], aspects: ['16:9'], errors: ['boom at x.js:1:2']});
  assert.match(text, /^Mondocraft v1\.2\.3\nBrowser: UA\n/);
  assert.match(text, /Mode: refs/);
  assert.match(text, /reference slots filled 1 of 2/);
  assert.match(text, /Additional inputs: lyrics \(set\)/);
  assert.match(text, /boom at x\.js:1:2/);
  assert.doesNotMatch(text, /secret/);
});

test('the full-screen viewer steps through results and holds at the ends', () => {
  // leaving the viewer: the last viewed result takes the clicked one's place, inside the visible band
  assert.equal(C.viewerReturnScroll(500, 300, 1100, 200, 50, 800), 1300);   // 800 px further down
  assert.equal(C.viewerReturnScroll(1300, 300, -500, 200, 50, 800), 500);   // back up
  assert.equal(C.viewerReturnScroll(500, -100, 900, 200, 50, 800), 1350);   // a clicked tile half under the bar: lands below it
  assert.equal(C.viewerReturnScroll(500, 780, 900, 200, 50, 800), 750);     // one cut off at the bottom: lands whole
  assert.equal(C.viewerReturnScroll(100, 300, -400, 200, 50, 800), 0);      // never above the top
  assert.equal(C.viewerReturnScroll(500, 300, 1100, 1000, 50, 800), 1550);  // taller than the pane: its top at the band's top
  assert.equal(C.viewerIndex(2, 5, 1), 3);
  assert.equal(C.viewerIndex(2, 5, -1), 1);
  assert.equal(C.viewerIndex(4, 5, 1), 4);
  assert.equal(C.viewerIndex(0, 5, -1), 0);
});

test('viewer zoom goes from fitted to eight times, and back to exactly fitted', () => {
  assert.equal(C.viewerZoom(1, 1), 1.25);
  assert.equal(C.viewerZoom(1, -1), 1);
  assert.equal(C.viewerZoom(8, 1), 8);
  let z = 1;
  for (let i = 0; i < 20; i++) z = C.viewerZoom(z, 1);
  assert.equal(z, 8);
  for (let i = 0; i < 20; i++) z = C.viewerZoom(z, -1);
  assert.equal(z, 1);
  // 100% of a small image is below fitted, of a large one above 8: + and - keep working from there
  assert.equal(C.viewerZoom(0.5, 1), 0.625);
  assert.equal(C.viewerZoom(0.5, -1), 0.5);
  assert.equal(C.viewerZoom(12, -1), 9.6);
  assert.equal(C.viewerZoom(12, 1), 12);
});

test('viewer panning stops at the image edges', () => {
  const size = {w: 800, h: 600}, view = {w: 1000, h: 700};
  assert.deepEqual(C.viewerPan({x: 50, y: 50}, size, 1, view), {x: 0, y: 0});
  assert.deepEqual(C.viewerPan({x: 999, y: -999}, size, 2, view), {x: 300, y: -250});
  assert.deepEqual(C.viewerPan({x: 10, y: -20}, size, 2, view), {x: 10, y: -20});
});

test('viewer arrow keys pan a zoomed image an eighth of the screen per press', () => {
  const view = {w: 1280, h: 720};
  assert.deepEqual(C.viewerArrowPan({x: 10, y: 0}, 1, view), {x: 10, y: 90});    // Up: the image moves down
  assert.deepEqual(C.viewerArrowPan({x: 10, y: 0}, -1, view), {x: 10, y: -90});  // Down: the image moves up
  assert.deepEqual(C.viewerArrowPan({x: 10, y: -200}, -1, view), {x: 10, y: -290});
  assert.deepEqual(C.viewerPan(C.viewerArrowPan({x: 10, y: 0}, -1, view), {w: 800, h: 600}, 2, view), {x: 10, y: -90});
});

test('viewer wheel adds deltas up to one notch per step', () => {
  assert.deepEqual(C.viewerWheel(0, 100, 0), {step: 1, acc: 0});
  assert.deepEqual(C.viewerWheel(0, -3, 1), {step: -1, acc: 0});
  assert.deepEqual(C.viewerWheel(0, 10, 0), {step: 0, acc: 10});
  assert.deepEqual(C.viewerWheel(30, 10, 0), {step: 1, acc: 0});
});

test('Home and End jump the results pane to its top or bottom', () => {
  assert.equal(C.homeEndScroll('Home', 4000, 800), 0);
  assert.equal(C.homeEndScroll('End', 4000, 800), 3200);
  assert.equal(C.homeEndScroll('End', 800, 800), 0);      // the content fills the pane exactly
  assert.equal(C.homeEndScroll('End', 700, 800), 0);      // shorter than the pane: there is no bottom to reach
  assert.equal(C.homeEndScroll('ArrowUp', 4000, 800), null);
  assert.equal(C.homeEndScroll('a', 4000, 800), null);
});

test('PageUp and PageDown turn the results page only where a page follows', () => {
  assert.equal(C.pageKeyStep('PageUp', true, true), -1);
  assert.equal(C.pageKeyStep('PageDown', true, true), 1);
  assert.equal(C.pageKeyStep('PageUp', false, true), null);   // newest page: no newer one
  assert.equal(C.pageKeyStep('PageDown', true, false), null); // last page: no older one
  assert.equal(C.pageKeyStep('PageDown', false, false), null); // every result fits on one page
  assert.equal(C.pageKeyStep('Home', true, true), null);
});

test('searchBatches keeps batches whose prompt holds every word', () => {
  const bs = [{id: 'a', prompt: 'A red Fox at dawn'}, {id: 'b', prompt: 'blue fox, night'}, {id: 'c'}];
  assert.deepEqual(C.searchBatches(bs, 'fox').map(b => b.id), ['a', 'b']);
  assert.deepEqual(C.searchBatches(bs, '  DAWN   red ').map(b => b.id), ['a']);
  assert.deepEqual(C.searchBatches(bs, 'fox owl'), []);
  assert.equal(C.searchBatches(bs, '   '), bs);
});

test('filterBatches: model, type, provider and date filters combine', () => {
  const models = {a: img({label: 'Flux', provider: 'wavespeed'}), b: img({label: 'Flux', provider: 'bfl'}), v: vid({label: 'Clip'})};
  const day = (d, h = 12) => new Date(2026, 10, d, h).getTime() / 1000;   // November 2026; the 9th is a Monday
  const bs = [{id: 1, model: 'a', created: day(9)}, {id: 2, model: 'b', created: day(8)}, {id: 3, model: 'v', created: day(2)},
    {id: 4, model: 'gone', created: day(9, 1), jobs: [{files: ['x.mp4']}]}, {id: 5, model: 'gone', created: day(20)}];
  const now = new Date(2026, 10, 9, 15), ids = f => C.filterBatches(bs, {...C.NO_FILTERS, ...f}, models, now).map(b => b.id);
  assert.equal(C.filterBatches(bs, C.NO_FILTERS, models, now), bs);
  assert.deepEqual(ids({models: ['a', 'v']}), [1, 3]);
  assert.deepEqual(ids({type: 'video'}), [3, 4]);   // a model no longer listed goes by its files
  assert.deepEqual(ids({type: 'image'}), [1, 2, 5]);
  assert.deepEqual(ids({providers: ['bfl']}), [2]);
  assert.deepEqual(ids({date: 'today'}), [1, 4, 5]);
  assert.deepEqual(ids({date: 'week'}), [1, 4, 5]);   // the week starts on Monday the 9th
  assert.deepEqual(ids({date: 'month'}), [1, 2, 3, 4, 5]);
  assert.deepEqual(ids({date: 'range', from: '2026-11-02', to: '2026-11-08'}), [2, 3]);   // both days included
  assert.deepEqual(ids({date: 'range', to: '2026-11-02'}), [3]);
  assert.equal(C.filtersActive({...C.NO_FILTERS, date: 'range'}), 0);
  assert.deepEqual(ids({date: 'today', type: 'image', providers: ['wavespeed']}), [1]);
});

test('filterChoices lists the results\' models, marking a label two providers share, and every provider', () => {
  const server = {models: {a: img({label: 'Flux', provider: 'wavespeed'}), b: img({label: 'Flux', provider: 'bfl'}), c: img({label: 'Apple'})},
    provider_labels: {wavespeed: 'WaveSpeed', bfl: 'Black Forest Labs', fal: 'fal'}};
  const ch = C.filterChoices(server, [{model: 'b'}, {model: 'a'}, {model: 'c'}, {model: 'a'}, {model: 'gone'}]);
  assert.deepEqual(ch.models.map(m => m.label), ['Apple', 'Flux · Black Forest Labs', 'Flux · WaveSpeed', 'gone']);
  assert.deepEqual(ch.providers, [{id: 'bfl', label: 'Black Forest Labs'}, {id: 'fal', label: 'fal'}, {id: 'wavespeed', label: 'WaveSpeed'}]);   // every provider, with results or not
  assert.equal(C.filterChoices(server, [{model: 'a'}]).providers.length, 3);
  const html = C.filtersHTML(ch, {...C.NO_FILTERS, models: ['a'], date: 'range'});
  assert.match(html, /data-rf="models" value="a" checked/);
  assert.doesNotMatch(html, /rf-range"\s*hidden/);
  assert.match(html, /^<button type="button" class="rf-reset" data-rf-clear data-tooltip="Clear filters" aria-label="Clear filters">/);   // first, at the top
  assert.match(C.filtersHTML(ch, C.NO_FILTERS), /^<button[^>]* data-rf-clear [^>]*disabled>/);
  assert.equal(html.match(/data-rf-clear/g).length, 1);   // no second Clear filters link at the bottom
});

test('filtersHTML: every section collapses from its heading, closed unless opened, and a set filter lights its heading', () => {
  const ch = {models: [{id: 'a', label: 'A'}], providers: [{id: 'bfl', label: 'BFL'}], aspects: ['1:1'], resolutions: ['4k']};
  const secs = html => [...html.matchAll(/<details class="rf-sec[^"]*" data-rf-sec="(\w+)"( open)?><summary( class="set")?>/g)].map(m => m[1] + (m[2] ? '+' : '') + (m[3] ? '*' : ''));
  assert.deepEqual(secs(C.filtersHTML(ch, C.NO_FILTERS)), ['type', 'date', 'aspect', 'resolution', 'refs', 'fave', 'model', 'provider']);
  assert.deepEqual(secs(C.filtersHTML(ch, {...C.NO_FILTERS, type: 'video', shape: 'square', models: ['a']}, ['date', 'model'])),
    ['type*', 'date+', 'aspect*', 'resolution', 'refs', 'fave', 'model+*', 'provider']);
  assert.doesNotMatch(C.filtersHTML(ch, C.NO_FILTERS), /<fieldset|<legend/);
  assert.deepEqual(Object.entries(C.filterSectionsSet({...C.NO_FILTERS, date: 'today', resolutions: ['4k']})).filter(([, v]) => v).map(([k]) => k), ['date', 'resolution']);
});

test('batchQuery sends the search and filters for the server to search the whole history', () => {
  const now = new Date(2026, 10, 9, 15), f = over => ({...C.NO_FILTERS, ...over});
  assert.equal(C.batchQuery(C.NO_FILTERS, '  ', now), '');
  assert.equal(C.batchQuery(C.NO_FILTERS, '', now, 0), '');   // the newest page is the default
  assert.equal(C.batchQuery(C.NO_FILTERS, '', now, 2), '?page=2');
  assert.equal(C.batchQuery(f({type: 'video'}), 'fox', now, 1), '?q=fox&type=video&page=1');
  assert.equal(C.batchQuery(f({date: 'range'}), '', now), '');   // a range with no days is unset
  assert.equal(C.batchQuery(f({models: ['a', 'b'], providers: ['bfl'], type: 'video'}), ' red fox ', now), '?q=red+fox&model=a&model=b&provider=bfl&type=video');
  assert.equal(C.batchQuery(f({date: 'today'}), '', now), `?after=${new Date(2026, 10, 9).getTime() / 1000}`);
  assert.equal(C.batchQuery(f({date: 'range', from: '2026-11-02', to: '2026-11-08'}), '', now),
    `?after=${new Date(2026, 10, 2).getTime() / 1000}&before=${new Date(2026, 10, 9).getTime() / 1000}`);
  const ch = C.filterChoices({models: {a: img({label: 'A'})}}, [{model: 'a'}], ['old', 'a']);
  assert.deepEqual(ch.models.map(m => m.id), ['a', 'old']);   // models only in the older history are listed too
});

test('filterBatches: aspect ratio, shape, resolution and reference image filters', () => {
  const models = {a: img({label: 'A'})};
  const bs = [{id: 1, model: 'a', aspect: '16:9', resolution: '4k', refs: 2}, {id: 2, model: 'a', aspect: '4:5', resolution: '1k', refs: 0},
    {id: 3, model: 'a', aspect: '1:1', resolution: '2k', refs: 1}, {id: 4, model: 'a', aspect: null, resolution: null, refs: 0}];
  const ids = f => C.filterBatches(bs, {...C.NO_FILTERS, ...f}, models).map(b => b.id);
  assert.deepEqual(ids({aspects: ['16:9', '1:1']}), [1, 3]);
  assert.deepEqual(ids({shape: 'portrait'}), [2]);
  assert.deepEqual(ids({shape: 'landscape'}), [1]);
  assert.deepEqual(ids({shape: 'square'}), [3]);
  assert.deepEqual(ids({resolutions: ['4k']}), [1]);
  assert.deepEqual(ids({refs: 'with'}), [1, 3]);
  assert.deepEqual(ids({refs: 'without'}), [2, 4]);
  assert.deepEqual(ids({refs: 'with', shape: 'square'}), [3]);
  assert.equal(C.filtersActive({...C.NO_FILTERS, refs: 'with', aspects: ['1:1']}), 2);
  assert.deepEqual(['21:9', '9:16', '1:1', 'auto', '', '3:0'].map(C.shapeOf), ['landscape', 'portrait', 'square', '', '', '']);
  assert.equal(C.batchQuery({...C.NO_FILTERS, aspects: ['16:9', '1:1'], shape: 'portrait', resolutions: ['4k'], refs: 'without'}, ''),
    '?aspect=16%3A9&aspect=1%3A1&shape=portrait&resolution=4k&refs=without');
});

test('Faves filter: batches with a fave, each showing only its faves, sent to the server too', () => {
  const models = {a: img({label: 'A'})};
  const bs = [{id: 1, model: 'a', jobs: [{id: 'j1', files: ['/o/cat 1 +++.png', '/o/cat 2.png'], faves: {'/o/cat 1 +++.png': ' +++'}}, {id: 'j2', files: ['/o/cat 3.png']}]},
    {id: 2, model: 'a', jobs: [{id: 'j3', files: ['/o/dog +++.png']}]}, {id: 3, model: 'a', jobs: [{id: 'j4', status: 'failed', files: []}]},
    {id: 4, model: 'a', jobs: [{id: 'j5', files: ['/o/a b.png', '/o/owl.jpg'], faves: {'/o/owl.jpg': ''}}]}];
  const kept = C.filterBatches(bs, {...C.NO_FILTERS, fave: 'only'}, models);
  assert.deepEqual(kept.map(b => [b.id, b.jobs.map(j => j.files)]), [[1, [['/o/cat 1 +++.png']]], [4, [['/o/owl.jpg']]]]);
  assert.equal(bs[0].jobs[0].files.length, 2);   // the batches themselves are left as they were
  assert.equal(C.filterBatches(bs, {...C.NO_FILTERS, fave: 'only', models: ['b']}, models).length, 0);
  assert.equal(C.filtersActive({...C.NO_FILTERS, fave: 'only'}), 1);
  assert.equal(C.batchQuery({...C.NO_FILTERS, fave: 'only', refs: 'with'}, ''), '?refs=with&fave=only');
  const html = C.filtersHTML({models: [], providers: [], aspects: [], resolutions: []}, {...C.NO_FILTERS, fave: 'only'});
  assert.match(html, /<details class="rf-sec" data-rf-sec="fave"><summary class="set">Faves<\/summary>/);
  assert.match(html, /name="rf-fave" value="only" checked>Faves/);
  assert.match(html, /name="rf-fave" value="" >All/);
});

test('filterChoices lists the history\'s aspect ratios widest first and its resolutions in size order', () => {
  const server = {models: {a: img({label: 'A'})}, history_looks: {aspects: ['4:5', '1:1', 'auto'], resolutions: ['4k', '720p', '1k', 'hd']}};
  const ch = C.filterChoices(server, [{model: 'a', aspect: '21:9', resolution: '1.5k'}, {model: 'a', aspect: null, resolution: null}]);
  assert.deepEqual(ch.aspects, ['21:9', '1:1', '4:5']);
  assert.deepEqual(ch.resolutions, ['1k', '1.5k', '4k', '720p', 'hd']);
  const html = C.filtersHTML(ch, {...C.NO_FILTERS, aspects: ['1:1'], shape: 'portrait', refs: 'with'});
  assert.match(html, /data-rf="aspects" value="1:1" checked><i class="ar"/);
  assert.match(html, /name="rf-shape" value="portrait" checked/);
  assert.match(html, /name="rf-refs" value="with" checked/);
  assert.match(html, /data-rf="resolutions" value="4k" >/);
  assert.doesNotMatch(C.filtersHTML({...ch, resolutions: []}, C.NO_FILTERS), /data-rf="resolutions"/);   // no resolutions: no section
});

test('Same prompt filter: every batch of that exact prompt, across models, sent to the server too', () => {
  const models = {a: img({label: 'A'}), b: img({label: 'B'})};
  const bs = [{id: 1, model: 'a', prompt: 'a red fox'}, {id: 2, model: 'b', prompt: ' a  red fox\n'}, {id: 3, model: 'a', prompt: 'a red fox at dawn'},
    {id: 4, model: 'b', prompt: 'A red fox'}];
  const ids = f => C.filterBatches(bs, {...C.NO_FILTERS, ...f}, models).map(b => b.id);
  assert.deepEqual(ids({prompt: 'a red fox'}), [1, 2]);
  assert.deepEqual(ids({prompt: 'a red fox', models: ['b']}), [2]);
  assert.deepEqual(ids({prompt: 'never made'}), []);
  assert.equal(C.filtersActive({...C.NO_FILTERS, prompt: 'x'}), 1);
  assert.equal(C.promptKey('  a \n b '), 'a b');
  assert.equal(C.batchQuery({...C.NO_FILTERS, prompt: ' a  red fox '}, 'fox'), '?q=fox&prompt=a+red+fox');
  const html = C.filtersHTML({models: [], providers: [], aspects: [], resolutions: []}, {...C.NO_FILTERS, prompt: 'a <red> fox'});
  assert.match(html, /^<button[^]*?<\/button><details class="rf-sec rf-prompt" data-rf-sec="prompt"><summary class="set">.*data-rf="prompt" value="a &lt;red&gt; fox" checked/);
  assert.doesNotMatch(C.filtersHTML({models: [], providers: [], aspects: [], resolutions: []}, C.NO_FILTERS), /rf-prompt/);
});

test('filtersWithPeek: a hovered saved prompt stands in for the Same prompt filter; none leaves the filters as set', () => {
  const f = {...C.NO_FILTERS, models: ['a'], prompt: 'set'};
  assert.equal(C.filtersWithPeek(f, ''), f);
  assert.deepEqual(C.filtersWithPeek(f, 'hovered'), {...f, prompt: 'hovered'});
});

test('promptRowStep: the arrow keys move through the saved prompt rows, Up from the first goes back to the search box', () => {
  assert.equal(C.promptRowStep('ArrowDown', -1, 3), 0);
  assert.equal(C.promptRowStep('ArrowDown', 2, 3), 2);
  assert.equal(C.promptRowStep('ArrowUp', 0, 3), -1);
  assert.equal(C.promptRowStep('ArrowUp', -1, 3), 2);
  assert.equal(C.promptRowStep('ArrowDown', -1, 0), null);
  assert.equal(C.promptRowStep('a', 0, 3), null);
});

test('searchHotKey: Ctrl/Cmd+F opens unless already in the search, / only outside text boxes', () => {
  const k = (key, over = {}) => ({key, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, ...over});
  assert.equal(C.searchHotKey(k('f', {ctrlKey: true}), false, true), true);
  assert.equal(C.searchHotKey(k('f', {metaKey: true}), false, false), true);
  assert.equal(C.searchHotKey(k('f', {ctrlKey: true}), true, true), false);
  assert.equal(C.searchHotKey(k('f', {ctrlKey: true, shiftKey: true}), false, false), false);
  assert.equal(C.searchHotKey(k('/'), false, false), true);
  assert.equal(C.searchHotKey(k('/'), false, true), false);
  assert.equal(C.searchHotKey(k('f'), false, false), false);
});

test('workspaceView shows the active workspace and hides the main one\'s folder fields', () => {
  const ws = { active: 'w1', download_dir: '/home/u/downloads', list: [
    { id: 'main', name: 'Main', folder: '/app', save_dir: '', main: true },
    { id: 'w1', name: 'Test set', folder: '/app/workspaces/test', save_dir: '/app/workspaces/test/out', main: false }] };
  const v = C.workspaceView(ws);
  assert.deepEqual(v.options, [{ id: 'main', name: 'Main', selected: false }, { id: 'w1', name: 'Test set', selected: true }]);
  assert.equal(v.id, 'w1'); assert.equal(v.main, false);
  assert.equal(v.folder, '/app/workspaces/test'); assert.equal(v.saveDir, '/app/workspaces/test/out');
  assert.equal(v.saveDefault, '/home/u/downloads');
  const m = C.workspaceView({ ...ws, active: 'gone' });   // an unknown id falls back to the main workspace
  assert.equal(m.id, 'main'); assert.equal(m.main, true); assert.equal(m.folder, '');
  assert.equal(C.workspaceView({ active: 'main', list: [{ id: 'main', name: 'My catalog', main: true }] }).name, 'My catalog');
  assert.equal(C.workspaceView({ list: [] }), null);
  assert.equal(C.workspaceView(undefined), null);
});

test('workspaceThemeOnSwitch applies a workspace\'s colour theme only after a switch', () => {
  const ws = { active: 'w1', list: [{ id: 'main', name: 'Main', theme: '', main: true }, { id: 'w1', name: 'Red', theme: 'oxblood' }] };
  assert.equal(C.workspaceView(ws).theme, 'oxblood');
  assert.equal(C.workspaceThemeOnSwitch(ws, 'main'), 'oxblood');
  assert.equal(C.workspaceThemeOnSwitch(ws, 'w1'), '');     // same workspace: the browser's own choice stays
  assert.equal(C.workspaceThemeOnSwitch(ws, ''), '');       // first visit records without applying
  assert.equal(C.workspaceThemeOnSwitch({ ...ws, active: 'main' }, 'w1'), '');   // no theme set
  assert.equal(C.workspaceThemeOnSwitch(undefined, 'main'), '');
});

test('workspaceView offers a registered Test workspace while the main one stays active', () => {
  const v = C.workspaceView({ active: 'main', download_dir: '/d', list: [
    { id: 'main', name: 'Main', folder: '/app', save_dir: '', main: true },
    { id: 't1', name: 'Test', folder: '/app/workspaces/test', save_dir: '/app/workspaces/test/downloads', main: false }] });
  assert.deepEqual(v.options, [{ id: 'main', name: 'Main', selected: true }, { id: 't1', name: 'Test', selected: false }]);
  assert.equal(v.main, true); assert.equal(v.folder, '');
});

test('model hover summarizes saved settings without inventing missing values', () => {
  const b = {id: 'hover', model: 'gone', prompt: 'fox', resolution: '1k', aspect: '5:4',
    settings: {options: {quality: 'low'}, seed: -1}, jobs: []};
  assert.equal(C.batchSettings({}, b), 'low 1k 5:4');
  assert.match(C.batchHTML({}, b, '', null), /class="prompt-popover" role="tooltip">low 1k 5:4<\/span>/);
  b.settings = {options: {quality: '<high>"', enable_content_filter: true, audio: false, steps: 0}, duration: 5, format: 'mp4', seed: 0};
  assert.equal(C.batchSettings({}, b), '<high>" audio ✕ steps 0 1k 5:4 5s Seed 0');
  assert.match(C.batchHTML({}, b, '', null), /role="tooltip">&lt;high&gt;&quot;/);
  assert.equal(C.batchSettings({}, {model: 'gone'}), '');
  assert.doesNotMatch(C.batchHTML({}, {...b, settings: undefined, resolution: null, aspect: null}, '', null), /class="model-wrap"/);
});

test('result settings popups omit file formats for every model without changing saved settings', () => {
  for (const model of ['seedream5-pro', 'seedream55', 'gpt2', 'bfl-flux2-pro', 'fal-h3-image', 'unknown']) {
    for (const format of ['png', 'jpeg', 'webp', 'mp4']) {
      const b = {id: 'format-hover', model, resolution: '2k', aspect: '5:4',
        settings: {format, seed: 42}, jobs: []};
      const saved = JSON.stringify(b);
      assert.equal(C.batchSettings({}, b), '2k 5:4 Seed 42');
      assert.doesNotMatch(C.batchHTML({}, b, '', null), /png|jpeg|webp|mp4/);
      assert.equal(JSON.stringify(b), saved);
    }
    assert.equal(C.batchSettings({}, {model, settings: {format: 'png'}}), '');
  }
});

test('Seedream 5 result popups omit prompt optimization while preserving saved settings', () => {
  for (const model of ['seedream5-pro', 'seedream5-flash', 'seedream5-lite', 'seedream55', 'seedream55-layers']) {
    const b = {id: 'seedream-hover', model, prompt: 'fox', resolution: '2k', aspect: '5:4',
      settings: {options: {prompt_optimization_mode: 'standard'}, seed: 42}, jobs: []};
    const saved = JSON.stringify(b);
    assert.equal(C.batchSettings({}, b), '2k 5:4 Seed 42');
    assert.doesNotMatch(C.batchHTML({}, b, '', null), /standard|prompt_optimization/);
    assert.equal(JSON.stringify(b), saved);
  }
  assert.equal(C.batchSettings({}, {model: 'other', settings: {options: {prompt_optimization_mode: 'standard'}}}), 'standard');
});

test('countdownText counts down to the expected arrival, then up past it', () => {
  assert.equal(C.countdownText(42), '0:42');
  assert.equal(C.countdownText(41.2), '0:42');
  assert.equal(C.countdownText(0), '0:00');
  assert.equal(C.countdownText(-8.6), '+0:08');
  assert.equal(C.countdownText(125), '2:05');
  assert.equal(C.countdownText(3723), '1:02:03');
});

test('batchHTML shows the countdown only on running jobs with a due time', () => {
  const b = {id: 'b', model: 'm', created: 1, prompt: 'p', jobs: [
    {id: 'j1', status: 'running', files: [], due: 1042},
    {id: 'j2', status: 'running', files: [], due: null},
    {id: 'j3', status: 'queued', files: [], due: 1042}]};
  const html = C.batchHTML({}, b, '', null, '', 1000);
  assert.equal((html.match(/class="eta/g) || []).length, 1);
  assert.match(html, /<small class="eta dim" data-due="1042">0:42<\/small>/);
  assert.doesNotMatch(html, /~|estimat/i);
});


test('LTX video processing hides prompt and duration and uses the existing source video field', () => {
  const m = vid({no_prompt: true, prompt_optional: true, modes: ['edit'], mode_max: {edit: 0},
    aspects: [], aspects_edit: [], default_aspect: null, frames_max: 0, refs_max: 0,
    catalog_endpoints: {edit: {required: ['video'], fields: {video: {type: 'string'}}}}});
  const server = {models: {a: m}}, f = form();
  const v = C.panel(server, f, [], null, {reset: true});
  assert.equal(v.showPrompt, false);
  assert.equal(v.showDuration, false);
  assert.equal(v.showModes, false);
  assert.equal(v.mode, 'edit');
  assert.match(v.apiInputsHTML, /data-api-input="video"/);
  assert.match(v.apiInputsHTML, /data-video-refs="1"/);
  const request = C.generateRequest(server, {...f, savePrompt: true}, [], null).body;
  assert.equal(request.prompt, '');
  assert.equal(request.save_prompt, false);
});

test('HDR EXR archives render as downloadable files', () => {
  const b = {id: 'hdr', model: 'fal-ltx25-hdr', kind: 'video', created: 1,
    jobs: [{id: 'j', status: 'done', files: ['/x/hdr.mp4', '/x/frames.zip']}]};
  const html = C.batchHTML({}, b, 'now', null);
  assert.match(html, /download>frames.zip<\/a>/);
  assert.doesNotMatch(html, /<img[^>]+frames.zip/);
});


test('startup theme choices cover the shared palette and viewers never randomize', () => {
  const fs = require('node:fs'), vm = require('node:vm');
  const source = fs.readFileSync(require('node:path').join(__dirname, '..', 'themes.js'), 'utf8');
  const run = (store, startup, random, blocked = false) => {
    const document = {currentScript: {dataset: {startup}}, documentElement: {dataset: {}},
      getElementById: () => null, addEventListener: () => {}};
    vm.runInNewContext(source, {document, window: {addEventListener: () => {}}, Math: {random: () => random, floor: Math.floor},
      localStorage: {getItem: key => { if (blocked) throw Error('blocked'); return store.get(key); },
        setItem: (key, value) => store.set(key, value)}});
    return document.documentElement.dataset.theme;
  };
  const themes = ['teal', 'purple', 'sage', 'midnight', 'amber', 'olive', 'aubergine', 'monochrome', 'espresso', 'storm', 'abyss', 'galactic', 'garnet', 'claret', 'scarlet', 'crimson', 'cardinal', 'oxblood', 'crtgreen', 'crtamber'];
  for (const [index, theme] of themes.entries()) {
    const store = new Map([['mondocraft-random-theme', 'true'], ['mondocraft-theme', 'purple']]);
    assert.equal(run(store, 'start', (index + 0.5) / themes.length), theme);
    assert.equal(run(store, 'start', 0), theme, 'reload retains the choice');
    assert.equal(run(store, undefined, 0), theme, 'viewer inherits the choice');
    assert.equal(run(store, 'new-start', 0.99), 'crtamber');
  }
  assert.equal(run(new Map(), 'start', 0.99), 'teal', 'random defaults off');
  assert.equal(run(new Map(), 'start', 0.99, true), 'teal', 'blocked storage uses the default');
});


test('polling startup IDs choose once across tabs and keep manual themes when disabled', async () => {
  const source = require('node:fs').readFileSync(require('node:path').join(__dirname, '..', 'themes.js'), 'utf8');
  const store = new Map([['mondocraft-random-theme', 'true'], ['mondocraft-theme', 'purple'], ['mondocraft-theme-startup', 'original']]);
  let draws = 0, queue = Promise.resolve();
  const locks = {request: (_name, callback) => { queue = queue.then(callback); return queue; }};
  const tab = () => {
    const document = {currentScript:{dataset:{startup:'original'}}, documentElement:{dataset:{}}, getElementById:()=>null, addEventListener:()=>{}};
    const window = {navigator:{locks}, addEventListener:()=>{}};
    require('node:vm').runInNewContext(source, {document, window, Math:{random:()=>{draws++;return 0.15;}, floor:Math.floor},
      localStorage:{getItem:key=>store.get(key), setItem:(key,value)=>store.set(key,value)}});
    return {document, startup:window.MondocraftTheme.serverStartup};
  };
  const a = tab(), b = tab();
  await queue;
  await Promise.all([a.startup('restart'), b.startup('restart')]);
  assert.equal(draws, 1);
  assert.equal(a.document.documentElement.dataset.theme, 'midnight');
  assert.equal(b.document.documentElement.dataset.theme, 'midnight');
  await a.startup('restart');
  await a.startup(null);
  assert.equal(draws, 1);
  store.set('mondocraft-random-theme', 'false');
  store.set('mondocraft-theme', 'crtgreen');
  await Promise.all([a.startup('disabled'), b.startup('disabled')]);
  assert.equal(draws, 1);
  assert.equal(a.document.documentElement.dataset.theme, 'crtgreen');
  store.set('mondocraft-random-theme', 'true');
  await a.startup('next-restart');
  assert.equal(draws, 2);
});


test('startup themes still apply when the browser refuses Web Locks', async () => {
  const source = require('node:fs').readFileSync(require('node:path').join(__dirname, '..', 'themes.js'), 'utf8');
  for (const synchronous of [false, true]) {
    const store = new Map([['mondocraft-random-theme', 'true'], ['mondocraft-theme', 'purple'], ['mondocraft-theme-startup', 'original']]);
    const document = {currentScript:{dataset:{}}, documentElement:{dataset:{}}, getElementById:()=>null, addEventListener:()=>{}};
    const window = {navigator:{locks:{request:()=>{
      if (synchronous) throw Error('lock unavailable');
      return Promise.reject(Error('lock unavailable'));
    }}}, addEventListener:()=>{}};
    let draws = 0;
    require('node:vm').runInNewContext(source, {document, window, Math:{random:()=>{draws++;return 0.15;}, floor:Math.floor},
      localStorage:{getItem:key=>store.get(key), setItem:(key,value)=>store.set(key,value)}});
    await window.MondocraftTheme.serverStartup('restart');
    assert.equal(document.documentElement.dataset.theme, 'midnight');
    assert.equal(store.get('mondocraft-theme-startup'), 'restart');
    await window.MondocraftTheme.serverStartup('restart');
    assert.equal(draws, 1);
  }
});


test('long-lived polling times out stalled requests and reconnects on foreground events', async () => {
  const html = require('node:fs').readFileSync(require('node:path').join(__dirname, '..', 'index.html'), 'utf8');
  const source = html.slice(html.indexOf('let pollRequest;'), html.indexOf('// the arrival countdown'));
  let timeout, scheduled = [], calls = 0, offline = false;
  const events = {}, pending = [];
  const sandbox = {AbortController, setTimeout:fn=>{timeout=fn;return 1;}, clearTimeout:()=>{},
    cancel:()=>{}, resultsQuery:()=>'', state:{batches:[], refs:[], pendingFill:[]},
    api:(_path,_body,signal)=>{calls++;return new Promise((resolve,reject)=>{
      pending.push({resolve, signal});signal.addEventListener('abort',()=>reject(Error('aborted')));
    });},
    render:()=>{}, commit:()=>{}, renderPages:()=>{}, renderSlots:()=>{}, Core:{settled:()=>false, fillUploads:()=>({refs:[],pendingFill:[],changed:false}),busy:()=>false},
    setLink:up=>{offline=!up;}, later:(_name,_fn,ms)=>scheduled.push(ms),
    window:{addEventListener:(name,fn)=>{events[name]=fn;}}, document:{hidden:false, body:{classList:{contains:()=>offline}},addEventListener:(name,fn)=>{events[name]=fn;}}};
  require('node:vm').runInNewContext(source,sandbox);
  const first = sandbox.poll(); timeout(); await first;
  assert.equal(offline,true);
  assert.equal(scheduled.pop(),2000,'timeout schedules a reconnect');
  const stalled = sandbox.poll();
  events.focus();
  await stalled;
  assert.equal(pending[1].signal.aborted,true,'foreground replaces the stalled request');
  pending[2].resolve([]);
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(scheduled.pop(),4000,'replacement resumes regular polling');
  events.pageshow({persisted:true});
  events.visibilitychange();
  assert.equal(calls,5);
  pending[4].resolve([]);
  await new Promise(resolve=>setImmediate(resolve));
});

test('result tile URLs end in the file name so a drag out of the browser keeps it', () => {
  assert.equal(C.fileURL('/out/a b/Cat #1.png'), '/file/Cat%20%231.png?p=%2Fout%2Fa%20b%2FCat%20%231.png');
  assert.equal(C.fileURL('C:\\out\\x.mp4'), '/file/x.mp4?p=C%3A%5Cout%5Cx.mp4');
});


test('archive diagnostics translate exact messages and preserve detailed staging errors', () => {
  const keys = [
    'Another archive restore or import is running. Try again when it finishes.',
    'Invalid JSON.', 'Incomplete JSON.', 'Invalid JSON value.', 'Invalid JSON number.',
    'Invalid JSON object key.', 'Extra JSON data.'
  ];
  const fs = require('node:fs'), path = require('node:path');
  const dir = path.join(__dirname, '../locales');
  try {
    for (const file of fs.readdirSync(dir).filter(f => f.endsWith('.json') && f !== 'en-GB.json')) {
      const strings = JSON.parse(fs.readFileSync(path.join(dir, file), 'utf8'));
      C.setLanguage(file.slice(0, -5), strings);
      for (const key of keys) {
        assert.ok(strings[key], `${file}: ${key}`);
        assert.equal(C.archiveError(key), strings[key]);
      }
      const key = 'The archive could not be staged: {error}.';
      const detail = 'Disk full: /path/{name}.zip\nOS detail.';
      assert.ok(strings[key], `${file}: ${key}`);
      assert.equal(C.archiveError(`The archive could not be staged: ${detail}.`), strings[key].replace('{error}', detail));
      assert.equal(C.archiveError('OS error: access denied.'), 'OS error: access denied.');
      assert.equal(C.archiveError(undefined), undefined);
    }
    C.setLanguage('en-US');
    for (const key of keys) assert.equal(C.archiveError(key), key);
  } finally { C.setLanguage('en-US'); }
});


test('outbound refusals translate in every language while retaining network destinations', () => {
  const fs = require('node:fs'), path = require('node:path');
  const keys = [
    'API addresses cannot use link-local or ambiguous numeric hosts.',
    'Invalid outbound HTTP address.',
    'Outbound HTTP cannot connect to cloud metadata addresses.',
    'Outbound HTTP cannot connect to link-local, unspecified, multicast or broadcast addresses.',
    'Outbound HTTP destination has no addresses.',
    'Invalid outbound HTTP address family.',
    'Outbound HTTPS redirects cannot downgrade to HTTP.',
    'Authenticated or body-bearing HTTP requests cannot redirect to another origin.'
  ];
  const prefix = 'Network error reaching https://example.invalid:8443/path?q={value}&x=1: ';
  try {
    for (const file of fs.readdirSync(path.join(__dirname, '../locales')).filter(f => f.endsWith('.json'))) {
      const strings = JSON.parse(fs.readFileSync(path.join(__dirname, '../locales', file), 'utf8'));
      C.setLanguage(file.slice(0, -5), strings);
      for (const key of keys) {
        if (file !== 'en-GB.json') assert.ok(strings[key], `${file}: ${key}`);
        const expected = strings[key] || key;
        assert.equal(C.outboundError(key), expected);
        assert.equal(C.apiError(key), expected, 'API response error');
        assert.equal(C.outboundError(prefix + key), prefix + expected);
        assert.equal(C.apiError(prefix + key), prefix + expected);
        const batch = {id: 'b', model: 'm', prompt: 'Neutral fixture', jobs: [{id: 'j', files: [], status: 'failed', error: prefix + key}]};
        assert.ok(C.batchHTML({}, batch, '', null).includes(C.esc(prefix + expected)), 'failed result');
        assert.ok(C.creditsHTML([{provider: 'Fixture', error: prefix + key}], 'Other').includes(C.esc(prefix + expected)), 'balance tooltip');
      }
      assert.equal(C.outboundError(prefix + 'Unknown OS detail.'), prefix + 'Unknown OS detail.');
      assert.equal(C.outboundError('Diagnostic: ' + keys[0]), 'Diagnostic: ' + keys[0]);
      assert.equal(C.outboundError(undefined), undefined);
    }
    C.setLanguage('en-US');
    for (const key of keys) assert.equal(C.outboundError(prefix + key), prefix + key);
  } finally { C.setLanguage('en-US'); }
});


test('HTTPS diagnostics translate in every language and preserve unknown details', () => {
  const fs = require('node:fs'), path = require('node:path');
  const keys = [
    "Download CA certificate",
    "HTTPS setup instructions",
    "Network HTTPS port",
    "Reset certificate",
    "SHA-256:",
    "Set up Windows opens the HTTPS port on private networks. Windows asks you to approve it.",
    "Network access could not start: {error}",
    "Local control must bind to 127.0.0.1.",
    "HTTPS port must be a whole number from 1 to 65535.",
    "HTTPS port must differ from the local app port.",
    "Pairing requires HTTPS.",
    "Invalid TLS identity. Reset certificate on the Mondocraft computer.",
    "Invalid TLS identity layout.",
    "TLS certificate and RSA key do not match.",
    "Invalid TLS signature algorithm.",
    "Invalid TLS certificate issuer.",
    "Invalid TLS certificate constraints.",
    "TLS CA is expired or not yet valid. Reset certificate and import the new CA on clients.",
    "TLS leaf outlives its CA.",
    "TLS server certificate is expired or not yet valid.",
    "TLS identity must use IP addresses.",
    "TLS certificate addresses do not match the listener.",
    "Incomplete TLS identity. Reset certificate on the Mondocraft computer.",
    "Set up Windows requires Windows or WSL."
];
  const wrapper = 'Network access could not start: {error}', prefix = 'Network access could not start: ';
  try {
    for (const file of fs.readdirSync(path.join(__dirname, '../locales')).filter(f => f.endsWith('.json'))) {
      const strings = JSON.parse(fs.readFileSync(path.join(__dirname, '../locales', file), 'utf8'));
      C.setLanguage(file.slice(0, -5), strings);
      for (const key of keys) if (file !== 'en-GB.json') assert.ok(strings[key], `${file}: ${key}`);
      const wrapped = detail => (strings[wrapper] || wrapper).replace('{error}', detail);
      for (const key of keys.slice(7)) {
        const expected = strings[key] || key;
        assert.equal(C.apiError(key), expected, `${file}: API error`);
        assert.equal(C.apiError(prefix + key), wrapped(expected), `${file}: nested API error`);
        assert.equal(C.networkView({on: true, error: prefix + key}).note, wrapped(expected), `${file}: network panel`);
        assert.equal(C.networkView({on: true, error: key}).note, expected);
      }
      const detail = 'Bind failed: /fixture/{name}:9443\nOS detail: <denied> & unavailable';
      assert.equal(C.apiError(prefix + detail), wrapped(detail));
      assert.equal(C.apiError(detail), detail);
      assert.equal(C.networkView({on: true, error: prefix + detail}).note, wrapped(detail));
      assert.equal(C.apiError(undefined), undefined);
      const windows = C.networkView({on: true, windows: {mode: 'native', firewall: false}}).windows;
      assert.equal(windows.text, strings[keys[5]] || keys[5]);
    }
    C.setLanguage('en-US');
    for (const key of keys.slice(7)) assert.equal(C.apiError(prefix + key), prefix + key);
  } finally { C.setLanguage('en-US'); }
});

test('music models and a Kling 4.5 draft stay out of the image and video controls', () => {
  const lyrics = 'Section tags such as [Verse] and [Chorus] on their own lines. Leave empty for an instrumental.';
  const song = img({kind: 'audio', label: 'ACE', no_aspect: true, aspects: ['auto'], default_aspect: 'auto',
    resolutions: [], formats: [], max_refs: 0, seed: true, min_duration: 10, max_duration: 600, default_duration: 120,
    options: [{key: 'lyrics', label: 'Lyrics', type: 'textarea', default: '', help_key: lyrics}]});
  const server = {models: {a: song, image: img(), video: vid()}, max_generations: 8};
  assert.match(C.modelPickerHTML(server), /<optgroup label="Music"><option value="a"/);
  assert.match(C.modelChecksHTML(server), />Music</);
  const v = C.panel(server, form({dur: '9', count: '3'}), [{url: 'https://x/a.png'}], null, {reset: true});
  assert.equal(v.promptPlaceholder, 'Describe the song…');
  assert.equal(v.showDuration, true);
  assert.equal(v.hideRefs, true);
  assert.equal(v.hideAspect, true);
  assert.deepEqual([v.duration.min, v.duration.max, v.duration.value], [10, 600, 10]);
  assert.match(v.optionsHTML, /<textarea id="opt_lyrics"><\/textarea>/);
  assert.match(v.optionsHTML, /Section tags such as \[Verse\]/);
  assert.equal(v.count.label, 'Songs (max 8)');
  assert.match(v.count.hint, /Each song is its own paid request, billed on the requested length\./);
  assert.match(v.count.hint, /seed\+1/);
  const quoted = C.quoteRequest(server, form({dur: '120'}), [{url: 'https://x/a.png'}], 'auto').body;
  assert.equal(quoted.reference_count, 0);
  assert.equal(quoted.duration, 120);
  const generated = C.generateRequest(server, form({dur: '120', prompt: 'a quiet piano'}), [{url: 'https://x/a.png'}], 'auto').body;
  assert.deepEqual(generated.refs, []);
  assert.equal(generated.duration, 120);
  assert.equal(C.defaultsFromForm(song, form({dur: '90'}), 'auto').duration, '90');
  assert.equal(C.promptsHeader('audio', []).button, 'Saved music prompts (0) ▾');
  assert.match(C.promptRows([], '', null, 'audio').html, /saved music prompts/);
  assert.equal(C.newPrompt([{kind: 'audio', text: 'same'}], 'same', 'audio').error,
    'This prompt is already in your saved music prompts.');
  const html = C.batchHTML({a: song}, {id: 'b', model: 'a', kind: 'audio', created: 1, prompt: 'p',
    jobs: [{id: 'j', status: 'done', files: ['/x/song.mp3']}]}, 'now', null);
  assert.match(html, /<audio /);
  assert.match(html, /Play this song/);

  const kling = vid({video_style: 'kling45', modes: ['text', 'frames', 'draft'], default_mode: 'text',
    prompt_optional: true, mode_aspects: true, frames_max: 2, refs_max: 0, max_refs: 2,
    aspects: ['auto', '16:9', '9:16'], aspects_text: ['auto', '16:9', '9:16'], aspects_frames: ['auto'], aspects_draft: ['auto'],
    resolutions: ['480p', '1080p'], default_resolution: '1080p', durations: [3, 4, 5, 10],
    min_duration: 3, max_duration: 45, default_duration: 10,
    options: [{key: 'enable_safety_checker', label: 'Safety checker', type: 'bool', default: true}],
    slots: {frames: {kind: 'frames', field: 'start_image_url', max: 2}, draft: {kind: 'none', field: null, max: 0}},
    catalog_endpoints: {
      text: {required: ['prompt'], fields: {prompt: {}, aspect_ratio: {enum: ['auto', '16:9', '9:16']},
        resolution: {enum: ['480p', '1080p']}, duration: {minimum: 3, maximum: 45}, enable_safety_checker: {}}},
      frames: {required: [], fields: {prompt: {}, start_image_url: {}, end_image_url: {},
        resolution: {enum: ['480p', '1080p']}, duration: {minimum: 3, maximum: 45}, enable_safety_checker: {}}},
      draft: {required: ['draft_id'], fields: {draft_id: {type: 'string'}}}}});
  const ks = {models: {a: kling}, max_generations: 8};
  const text = C.panel(ks, form({rmode: 'text'}), [{url: 'https://x/a.png'}], '16:9', {reset: true});
  assert.equal(text.mode, 'text');
  assert.equal(text.promptOptional, false);
  assert.equal(text.hideRefs, true);
  assert.equal(text.showPrompt, true);
  assert.equal(text.modes.draft, true);
  const draft = C.panel(ks, form({rmode: 'frames', dur: '7'}), [{url: 'https://x/a.png'}], '16:9', {reset: true, draftMode: 'draft'});
  assert.equal(draft.mode, 'draft');
  assert.equal(draft.showPrompt, false);
  assert.equal(draft.promptOptional, true);
  assert.equal(draft.hideAspect, true);
  assert.equal(draft.hideRefs, true);
  assert.equal(draft.showDuration, true);
  assert.match(draft.modeHint, /Paste the draft id from a 480p result/);
  assert.match(draft.apiInputsHTML, /data-api-input="draft_id"/);
  assert.match(draft.apiInputsHTML, />Draft id \*</);
  const frames = C.panel(ks, form(), [], null, {reset: true, draftMode: 'frames'});
  assert.equal(frames.mode, 'frames');
  assert.equal(frames.hideRefs, false);
  assert.equal(frames.modeHint, 'Slot 1 is the first frame; slot 2 is an optional last frame.');
  assert.equal(C.quoteRequest(ks, form({rmode: 'frames'}), [{}], 'auto').error, 'Add a source image in reference slot 1.');
  assert.equal(C.generateRequest(ks, form({rmode: 'draft', prompt: 'x',
    apiInputList: [{name: 'draft_id', type: 'string', value: '  '}]}), [{url: 'https://x/a.png'}], 'auto').error,
    'Paste a draft id.');
  const gen = C.generateRequest(ks, form({rmode: 'draft', prompt: 'x', dur: '5',
    apiInputList: [{name: 'draft_id', type: 'string', value: 'abc'}]}), [{url: 'https://x/a.png'}], '16:9').body;
  assert.equal(gen.prompt, '');
  assert.deepEqual(gen.refs, []);
  assert.equal(gen.duration, 5);
  assert.equal(gen.api_inputs.draft_id, 'abc');
  const tile = C.batchHTML({a: kling}, {id: 'b1', model: 'a', created: 1, prompt: 'p',
    jobs: [{id: 'j', status: 'done', draft_id: 'abc', files: ['/x/clip.mp4']}]}, 'now', null);
  assert.match(tile, /data-finish-draft="abc"/);
  assert.match(tile, /data-batch="b1"/);
  assert.match(tile, /Finish at 1080p/);

  const pix = vid({video_style: 'pixverse7', provider: 'fal', modes: ['text', 'frames', 'refs'], default_mode: 'text',
    explicit_modes: true, prompt_optional: true, mode_aspects: true, frames_max: 1, refs_max: 30, max_refs: 30,
    aspects: ['16:9', '9:16'], aspects_text: ['16:9', '9:16'], aspects_frames: ['auto'], aspects_refs: ['auto', '16:9'],
    resolutions: ['480p', '720p', '1080p', '2k'], default_resolution: '720p',
    min_duration: 3, max_duration: 60, default_duration: 5, seed: true, refs_hint: '',
    options: [{key: 'generate_audio_switch', label: 'Generate audio', type: 'bool', default: true},
              {key: 'enable_safety_checker', label: 'Safety checker', type: 'bool', default: true}],
    slots: {text: {kind: 'none', field: null, max: 0},
            frames: {kind: 'frames', field: 'image_url', max: 1},
            refs: {kind: 'list', field: 'image_references', max: 30}},
    mode_max: {text: 0, frames: 1, refs: 30},
    catalog_endpoints: {
      text: {required: ['prompt'], fields: {prompt: {}, aspect_ratio: {enum: ['16:9', '9:16']}, duration: {minimum: 3, maximum: 60}}},
      frames: {required: ['image_url'], fields: {prompt: {}, image_url: {}, duration: {minimum: 3, maximum: 60}}},
      refs: {required: ['prompt'], fields: {prompt: {}, aspect_ratio: {enum: ['auto', '16:9']},
        videos: {type: 'array', maxItems: 5}, audios: {type: 'array', maxItems: 5}, duration: {minimum: 3, maximum: 60}}}}});
  const ps = {models: {a: pix}};
  const pxText = C.panel(ps, form({rmode: 'text'}), [], '16:9', {reset: true});
  assert.equal(pxText.promptOptional, false);
  assert.equal(pxText.modeHint, '');
  assert.equal(pxText.showSeed, true);
  const pxFrames = C.panel(ps, form(), [], null, {reset: true, draftMode: 'frames'});
  assert.equal(pxFrames.mode, 'frames');
  assert.equal(pxFrames.promptOptional, true);
  assert.equal(pxFrames.modeHint, 'The image is the first frame.');
  assert.match(pxFrames.optionsHTML, /id="opt_generate_audio_switch" checked/);
  assert.match(pxFrames.optionsHTML, /id="opt_enable_safety_checker" checked/);
  const pxRefs = C.panel(ps, form(), [], null, {reset: true, draftMode: 'refs'});
  assert.equal(pxRefs.promptOptional, false);
  assert.equal(pxRefs.modeHint, 'Name images image1, videos video1 and audio clips audio1. Refer to them as @image1, @video1 and @audio1.');
  assert.match(pxRefs.apiInputsHTML, /data-api-input="videos"/);
  assert.match(pxRefs.apiInputsHTML, /data-api-input="audios"/);
  assert.match(pxRefs.apiInputsHTML, /Reference videos/);
  assert.match(pxRefs.apiInputsHTML, /Reference audio clips/);
  const audioOnly = [{name: 'audios', type: 'array', value: '["https://example.com/a.mp3"]'}];
  assert.equal(C.quoteRequest(ps, form({rmode: 'refs', apiInputList: audioOnly}), [], 'auto').error,
    'Add a reference image or video.');
  assert.equal(C.generateRequest(ps, form({rmode: 'refs', apiInputList: audioOnly}), [], 'auto').error,
    'Add a reference image or video.');
  const withVideo = [{name: 'videos', type: 'array', value: '["https://example.com/v.mp4"]'}];
  assert.equal(C.quoteRequest(ps, form({rmode: 'refs', apiInputList: withVideo}), [], 'auto').error, undefined);
  const magi = vid({explicit_modes: true, modes: ['text', 'frames', 'refs'], default_mode: 'text'});
  assert.equal(C.quoteRequest({models: {a: magi}}, form({rmode: 'refs', apiInputList: audioOnly}), [], '16:9').error, undefined);
  assert.equal(C.quoteButton({total_after_discount_usd: 0.3552, output_only: true}).title,
    'This price is the output only. Reference videos add their own seconds at the same rate.');
  assert.equal(C.aspectQuoteButton([
    {quote: {total_after_discount_usd: 0.2, output_only: true}},
    {quote: {total_after_discount_usd: 0.2}},
  ]).title, 'This price is the output only. Reference videos add their own seconds at the same rate.');
  assert.equal(C.quoteButton({total_after_discount_usd: 1, upper_bound: true}).title,
    'Upper bound: source-sized edits are quoted at the highest rate for this quality.');
});
