/* Mondocraft's page logic as pure functions: no DOM, network, storage, timers or clock reads.
   index.html loads this as window.Core and keeps the side effects (DOM, fetch, storage, timers) in its own script.
   Node loads it with require('./ui_core.js') for the tests in tests/test_ui_core.js (run: node --test tests/test_ui_core.js).

   Shared terms:
     server  the app state from /api/state (models, discounts, key, options…), never mutated
     ctx     {mode, n}: the video reference mode (the #rmode value) and how many reference slots are filled
     form    the panel's control values, read by the page (see readForm in index.html)
     refs    the reference slots: {} (empty), {url}, {file}, or {data, name} */
'use strict';
(function (root, factory) {
  const core = factory();
  if (typeof module === 'object' && module.exports) module.exports = core; else root.Core = core;
})(typeof globalThis !== 'undefined' ? globalThis : this, () => {

// ---- general ----
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
/** Freeze a value and everything reachable from it (already-frozen parts are skipped). */
const deepFreeze = x => {
  if (x && typeof x === 'object' && !Object.isFrozen(x)) { Object.freeze(x); for (const v of Object.values(x)) deepFreeze(v); }
  return x;
};
const setAt = (list, i, value) => list.map((x, j) => j === i ? value : x);
// ---- language ----
// The page's text is written in US English. t() looks it up in the chosen language's strings (locales/<code>.json,
// keyed by the English text) and fills its {name} placeholders; text a language leaves out shows in English.
// setLanguage is the one setting this module keeps; number, date and money formats follow its locale.
let lang = {code: 'en-US', locale: 'en-US', strings: {}, plural: new Intl.PluralRules('en-US')};
const fill = (s, vars) => vars ? s.replace(/\{(\w+)\}/g, (m, k) => k in vars ? String(vars[k]) : m) : s;
const t = (text, vars) => { const x = lang.strings[text]; return fill(typeof x === 'string' && x ? x : text, vars); };
/** Translate known outbound refusals, preserving the destination and unknown diagnostics. */
function outboundError(message) {
  const translate = reason => {
    switch (reason) {
      case 'API addresses cannot use link-local or ambiguous numeric hosts.': return t('API addresses cannot use link-local or ambiguous numeric hosts.');
      case 'Invalid outbound HTTP address.': return t('Invalid outbound HTTP address.');
      case 'Outbound HTTP cannot connect to cloud metadata addresses.': return t('Outbound HTTP cannot connect to cloud metadata addresses.');
      case 'Outbound HTTP cannot connect to link-local, unspecified, multicast or broadcast addresses.': return t('Outbound HTTP cannot connect to link-local, unspecified, multicast or broadcast addresses.');
      case 'Outbound HTTP destination has no addresses.': return t('Outbound HTTP destination has no addresses.');
      case 'Invalid outbound HTTP address family.': return t('Invalid outbound HTTP address family.');
      case 'Outbound HTTPS redirects cannot downgrade to HTTP.': return t('Outbound HTTPS redirects cannot downgrade to HTTP.');
      case 'Authenticated or body-bearing HTTP requests cannot redirect to another origin.': return t('Authenticated or body-bearing HTTP requests cannot redirect to another origin.');
      default: return reason;
    }
  };
  if (typeof message !== 'string') return message;
  const network = /^(Network error reaching [\s\S]*: )([^\n]*)$/.exec(message);
  return network ? network[1] + translate(network[2]) : translate(message);
}
/** Translate archive diagnostics while retaining provider/OS detail verbatim. */
function archiveError(message) {
  switch (message) {
    case 'Another archive restore or import is running. Try again when it finishes.':
      return t('Another archive restore or import is running. Try again when it finishes.');
    case 'Invalid JSON.': return t('Invalid JSON.');
    case 'Incomplete JSON.': return t('Incomplete JSON.');
    case 'Invalid JSON value.': return t('Invalid JSON value.');
    case 'Invalid JSON number.': return t('Invalid JSON number.');
    case 'Invalid JSON object key.': return t('Invalid JSON object key.');
    case 'Extra JSON data.': return t('Extra JSON data.');
  }
  const staged = /^The archive could not be staged: ([\s\S]*)\.$/.exec(message);
  return staged ? t('The archive could not be staged: {error}.', {error: staged[1]}) : message;
}
/** Translate HTTPS setup errors, retaining unknown operating-system diagnostics verbatim. */
function networkError(message) {
  const prefix = 'Network access could not start: ';
  if (typeof message === 'string' && message.startsWith(prefix))
    return t('Network access could not start: {error}', {error: networkError(message.slice(prefix.length))});
  switch (message) {
    case "Local control must bind to 127.0.0.1.": return t("Local control must bind to 127.0.0.1.");
    case "HTTPS port must be a whole number from 1 to 65535.": return t("HTTPS port must be a whole number from 1 to 65535.");
    case "HTTPS port must differ from the local app port.": return t("HTTPS port must differ from the local app port.");
    case "Pairing requires HTTPS.": return t("Pairing requires HTTPS.");
    case "Invalid TLS identity. Reset certificate on the Mondocraft computer.": return t("Invalid TLS identity. Reset certificate on the Mondocraft computer.");
    case "Invalid TLS identity layout.": return t("Invalid TLS identity layout.");
    case "TLS certificate and RSA key do not match.": return t("TLS certificate and RSA key do not match.");
    case "Invalid TLS signature algorithm.": return t("Invalid TLS signature algorithm.");
    case "Invalid TLS certificate issuer.": return t("Invalid TLS certificate issuer.");
    case "Invalid TLS certificate constraints.": return t("Invalid TLS certificate constraints.");
    case "TLS CA is expired or not yet valid. Reset certificate and import the new CA on clients.": return t("TLS CA is expired or not yet valid. Reset certificate and import the new CA on clients.");
    case "TLS leaf outlives its CA.": return t("TLS leaf outlives its CA.");
    case "TLS server certificate is expired or not yet valid.": return t("TLS server certificate is expired or not yet valid.");
    case "TLS identity must use IP addresses.": return t("TLS identity must use IP addresses.");
    case "TLS certificate addresses do not match the listener.": return t("TLS certificate addresses do not match the listener.");
    case "Incomplete TLS identity. Reset certificate on the Mondocraft computer.": return t("Incomplete TLS identity. Reset certificate on the Mondocraft computer.");
    case "Set up Windows requires Windows or WSL.": return t("Set up Windows requires Windows or WSL.");
    default: return t(message);
  }
}
/** Localize known API diagnostics without altering unknown provider/OS detail. */
const apiError = message => networkError(outboundError(archiveError(message)));
/** Counted text: a language gives a string, or {one, few, many, other…} chosen by Intl.PluralRules; vars.n is the count. */
const tn = (n, one, other, vars) => {
  const x = lang.strings[other], v = {n, ...vars};
  if (x && typeof x === 'object') return fill(x[lang.plural.select(n)] || x.other || other, v);
  return fill(typeof x === 'string' && x ? x : n === 1 ? one : other, v);
};
const moneyFormats = new Map();  // memo of Intl formatters by currency code
let countFormat = null;
function setLanguage(code, strings = {}, locale = code) {
  lang = {code, locale, strings: strings || {}, plural: new Intl.PluralRules(locale)};
  moneyFormats.clear(); countFormat = null;
}
const locale = () => lang.locale;
const languageCode = () => lang.code;
// English regions that write US English; the rest of the English-speaking world gets English (UK).
const US_ENGLISH = new Set('US AS GU MH MP PR UM VI PH'.split(' '));
const LANGUAGE_ALIASES = {no: 'nb', nn: 'nb', tl: 'fil', iw: 'he', in: 'id', twi: 'ak', tw: 'ak'};
/** The available language closest to the browser's language tags (codes: the available codes), else English (US). */
function matchLanguage(tags, codes) {
  const have = new Set(codes);
  for (const tag of tags || []) {
    let loc; try { loc = new Intl.Locale(tag).maximize(); } catch { continue; }
    const l = LANGUAGE_ALIASES[loc.language] || loc.language, r = loc.region, sc = loc.script;
    const near = l === 'en' ? (US_ENGLISH.has(r) ? 'en-US' : 'en-GB') : l === 'pt' ? (r === 'BR' ? 'pt-BR' : 'pt-PT')
      : l === 'zh' ? (sc === 'Hant' ? 'zh-Hant' : 'zh-Hans') : null;
    const pick = [tag, near, `${l}-${r}`, l, ...codes.filter(c => c.split('-')[0] === l)].find(c => c && have.has(c));
    if (pick) return pick;
  }
  return 'en-US';
}
/** The language code the choice names: the system match for "auto". */
const chosenLanguage = lg => !lg || lg.choice === 'auto' ? (lg && lg.system) || 'en-US' : lg.choice;
const baseLanguage = code => { try { return new Intl.Locale(code).language; } catch { return String(code).split('-')[0]; } };
/** The formatting locale: on Automatic the system's own tag when it is the same language (en-NZ dates for English (UK)). */
const languageLocale = (lg, systemTag) => lg && lg.choice === 'auto' && systemTag && baseLanguage(systemTag) === baseLanguage(chosenLanguage(lg))
  ? systemTag : chosenLanguage(lg);
/** A language's name in the page's language, or '' when Intl has none. */
const nameHere = code => { try { const x = new Intl.DisplayNames([lang.locale], {type: 'language'}).of(code); return x && x !== code ? x : ''; } catch { return ''; } };
/** The <option>s of the Options language menu: Automatic, then each language by its own name (with its name in the
 * page's language when the two languages differ), sorted by the name in the page's language. */
function languageOptionsHTML(lg) {
  const choices = lg.choices || [], here = baseLanguage(lang.code);
  const label = c => { const own = c.name, local = nameHere(c.code) || c.english;
    return baseLanguage(c.code) === here || !local || local === own ? own : `${own} · ${local}`; };
  const key = c => baseLanguage(c.code) === here ? c.name : nameHere(c.code) || c.english;
  const sorted = [...choices].sort((a, b) => key(a).localeCompare(key(b), lang.locale));
  const opt = (v, text) => `<option value="${esc(v)}"${v === (lg.choice || 'auto') ? ' selected' : ''}>${esc(text)}</option>`;
  const system = choices.find(c => c.code === (lg.system || 'en-US'));
  return opt('auto', t('Automatic · from your system ({language})', {language: system ? system.name : 'English (US)'}))
    + sorted.map(c => opt(c.code, label(c))).join('');
}
/** The writing direction of a language code: 'rtl' or 'ltr'. */
const languageDir = (lg, code) => ((lg && lg.choices) || []).find(c => c.code === code)?.dir === 'rtl' ? 'rtl' : 'ltr';
const USD = Object.freeze({code: 'USD', rate: 1});
const EURO_REGIONS = 'AT BE HR CY EE FI FR DE GR IE IT LV LT LU MT NL PT SK SI ES AD MC SM VA ME XK'.split(' ');
const REGION_CURRENCY = Object.freeze({US: 'USD', GB: 'GBP', IM: 'GBP', JE: 'GBP', GG: 'GBP', NZ: 'NZD', CK: 'NZD', AU: 'AUD',
  CA: 'CAD', CN: 'CNY', JP: 'JPY', CH: 'CHF', LI: 'CHF', HK: 'HKD', SG: 'SGD', KR: 'KRW', IN: 'INR', SE: 'SEK', NO: 'NOK',
  DK: 'DKK', PL: 'PLN', MX: 'MXN', BR: 'BRL', ZA: 'ZAR', ...Object.fromEntries(EURO_REGIONS.map(r => [r, 'EUR']))});
/** The currency of the first browser language tag with a known region (en-NZ → NZD, pt-BR → BRL, en → USD), or USD. */
function localeCurrency(tags) {
  for (const tag of tags || []) {
    let region;
    try { region = new Intl.Locale(tag).maximize().region; } catch { continue; }
    if (REGION_CURRENCY[region]) return REGION_CURRENCY[region];
  }
  return 'USD';
}
/** The currency code the choice names: the system currency for "auto". */
const chosenCurrency = cur => !cur || cur.choice === 'auto' ? (cur && cur.system) || 'USD' : cur.choice;
/** The display currency {code, rate, date} from /api/state's currency (plus .system, the page's localeCurrency);
 * US dollars until a rate for the chosen currency is saved. */
function fxOf(server) {
  const cur = server && server.currency, code = chosenCurrency(cur), rate = cur && cur.rates && cur.rates[code];
  return code !== 'USD' && rate ? {code, rate, date: cur.date} : USD;
}
const moneyFormat = code => {
  if (!moneyFormats.has(code)) {
    const d = new Intl.NumberFormat(lang.locale, {style:'currency', currency:code}).resolvedOptions().maximumFractionDigits;
    moneyFormats.set(code, new Intl.NumberFormat(lang.locale, {style:'currency', currency:code, minimumFractionDigits:d, maximumFractionDigits:d+2}));
  }
  return moneyFormats.get(code);
};
/** A count such as a credit balance, in the page's number format with up to two decimals. */
const countText = n => (countFormat ||= new Intl.NumberFormat(lang.locale, {maximumFractionDigits:2})).format(n);
/** A US-dollar amount in the display currency fx, with the currency's usual decimals plus two for small prices;
 * a credits fx (from priceFx) gives the provider's credits instead. */
const money = (usd, fx = USD) => fx.credits
  ? (n => tn(n, '{count} credit', '{count} credits', {count: countText(n)}))(usd * fx.rate)
  : moneyFormat(fx.code).format(usd * fx.rate);
/** How a model's prices show: in its provider's credits when that provider's "Show prices in credits" option is on,
 * otherwise in the display currency. */
function priceFx(server, m) {
  const p = m && server?.advanced?.providers?.[m.provider], rate = p?.values?.usd_per_credit;
  return p?.values?.prices_in_credits && rate > 0 ? {code: 'credits', credits: true, rate: 1 / rate} : fxOf(server);
}
const frameTime = t => `${Math.floor(t/60)}:${String(Math.floor(t%60)).padStart(2,'0')}`;
// one frame's length in seconds from the presentation times of frames shown during playback (0 when there are too few):
// the average of the gaps no longer than 1.5 × the shortest, so frames the player skipped do not count
const frameDuration = times => {
  const gaps = times.slice(1).map((t, i) => t - times[i]).filter(g => g > 0);
  if (!gaps.length) return 0;
  const short = Math.min(...gaps), near = gaps.filter(g => g <= short * 1.5);
  return near.reduce((a, b) => a + b, 0) / near.length;
};
// where to seek to show the frame n steps away: the middle of that frame, within the video.
// start = the shown frame's start time when known (else null, and the current time is used)
const frameStepTime = (start, current, dur, n, duration) => {
  const t = start == null ? current + n * dur : start + n * dur + dur / 2;
  const last = Number.isFinite(duration) ? Math.max(0, duration - dur / 2) : Infinity;
  return Math.min(Math.max(0, t), last);
};
const one = t => { const x = t.replace(/\s+/g,' ').trim(); return x.length > 90 ? x.slice(0,90)+'…' : x; };
const searchExcerpt = (text, query) => {
  if (!query) return one(text);
  const compact = text.replace(/\s+/g,' ').trim(), at = compact.toLocaleLowerCase().indexOf(query);
  if (at < 0) return one(text);
  const start = Math.max(0, at-16), end = Math.min(compact.length, start+90);
  return (start ? '…' : '') + compact.slice(start, end) + (end < compact.length ? '…' : '');
};
/** A result's URL whose path ends in its file name, so a drag out of the browser drops a file with that name. */
const fileURL = f => `/file/${encodeURIComponent(String(f).split(/[\\/]/).pop())}?p=${encodeURIComponent(f)}`;
const isVidFile = f => /\.(mp4|mov|webm)$/i.test(f);
const isAudFile = f => /\.(mp3|wav|flac|m4a|ogg|aac)$/i.test(f);
const isModelFile = f => /\.(glb|gltf|fbx|obj|stl)$/i.test(f);
const is3D = m => m?.kind === '3d';
const isResultImage = f => /\.(png|jpe?g|webp|gif|avif)$/i.test(f);
/** A fave: an output its job lists in faves ({path: the mark the star added to its name, '' for none}), as history.jsonl records it. */
const isFave = (job, f) => Object.hasOwn((job && job.faves) || {}, f);
/** The fave star's tooltip. mark: the fave's own mark when it is one, else the mark Options sets for new faves. */
const faveTip = (fave, mark) => {
  const m = (mark || '').trim();
  if (fave) return m ? t('Fave. Click to remove {mark} from the file name.', {mark: m}) : t('Fave. Click to unmark it.');
  return m ? t('Mark as a fave: adds {mark} to the file name', {mark: m}) : t('Mark as a fave');
};
/** The job that holds output f in batches, or null. */
const resultJob = (batches, f) => {
  for (const b of batches || []) for (const j of b.jobs || []) if ((j.files || []).includes(f)) return j;
  return null;
};
/** The ☆/★ fave star on a result tile (image or video) of job x. faveMark: the mark Options sets for new faves. */
const faveButton = (x, f, faveMark) => {
  const fv = isFave(x, f), tip = esc(faveTip(fv, fv ? x.faves[f] : faveMark));
  return `<button class="act fave${fv ? ' on' : ''}" data-fave="${encodeURIComponent(f)}" aria-label="${tip}" aria-pressed="${fv}" data-tooltip="${tip}">${fv ? '★' : '☆'}</button>`;
};
/** The folder button on a result tile (image or video): opens this computer's folder window on the file, selected. */
const revealButton = f => {
  const tip = esc(t('Show in folder'));
  return `<button class="act reveal" data-reveal="${encodeURIComponent(f)}" aria-label="${tip}" data-tooltip="${tip}"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg></button>`;
};
/** A video reference box's value with result path `old` renamed to `neu` (a fave mark renames the file):
 *  single: the box holds one path or URL; else a JSON list. A list that does not parse is left as it is. */
function renamedVideoBox(value, single, old, neu) {
  if (single) return value.trim() === old ? neu : value;
  let list;
  try { list = value.trim() ? JSON.parse(value) : []; } catch { return value; }
  if (!Array.isArray(list) || !list.includes(old)) return value;
  return JSON.stringify(list.map(v => v === old ? neu : v));
}
const isVideoInputFile = f => f.type.startsWith('video/') || /\.(mp4|mov|webm|m4v|avi|mkv|wmv|mpeg|mpg)$/i.test(f.name);
const isImageFile = f => f.type.startsWith('image/');

// ---- models ----
const SOURCE_MODES = ['edit','extend','motion','avatar'], FOLLOWS_SOURCE = ['edit','extend','motion'];
const isV = m => !!m && m.kind === 'video';
const isAudio = m => !!m && m.kind === 'audio';
const maxRefs = (m, mode) => isV(m)
  ? (m.mode_max && mode in m.mode_max ? m.mode_max[mode] : mode === 'refs' ? m.refs_max : m.frames_max)
  : m.max_refs;
const slotPlan = (m, mode) => m.slots?.[mode] || null;
/** Which catalog endpoint's fields apply: the source mode, text (no images yet), refs, or frames. */
function catalogMode(m, {mode, n}) {
  const e = m.catalog_endpoints; if (!e) return null;
  if (m.default_mode) return e[mode] ? mode : m.default_mode;
  if (SOURCE_MODES.includes(mode) && e[mode]) return mode;
  if (!n && e.text) return 'text';   // image-only models (the NSFW group) show their image endpoint's fields before an image is added
  if (mode === 'refs' && e.refs) return 'refs';
  if (mode === 'ref_edit' && e.ref_edit) return 'ref_edit';
  return n > 1 && e.frames_last ? 'frames_last' : 'frames';
}
const catalogFields = (m, ctx) => m.catalog_endpoints?.[catalogMode(m, ctx)]?.fields || {};
function availableRes(m, ctx) {
  const fields = catalogFields(m, ctx);
  return m.catalog_endpoints ? (fields.resolution?.enum || (fields.size ? m.resolutions : [])) : m.resolutions;
}
function allowedDurations(m, ctx) {
  const prop = catalogFields(m, ctx).duration;
  if (!m.catalog_endpoints || !prop) return m.durations || null;
  return prop.enum || Array.from({length:(prop.maximum||30)-(prop.minimum||1)+1}, (_, i) => (prop.minimum||1)+i);
}
/** The typed duration rounded up, then snapped to the nearest allowed value or clamped to the model's range. */
function clampDur(m, ctx, raw) {
  const d = Math.ceil(+raw || m.default_duration), allowed = allowedDurations(m, ctx);
  return allowed?.length
    ? allowed.reduce((best, x) => Math.abs(x-d) < Math.abs(best-d) ? x : best)
    : Math.max(m.min_duration, Math.min(m.max_duration, d));
}
const providerName = (server, m) => (server.provider_labels || {})[m.provider] || m.provider || '';
const releasedText = d => new Date(d+'T00:00:00').toLocaleDateString(lang.locale, {year:'numeric', month:'long', day:'numeric'});
const modelInfo = (server, m) => providerName(server, m) + (m.released ? ' · ' + t('Released {date}', {date: releasedText(m.released)}) : '');
/** Model keys shown in the top-left picker. */
const pickerVisible = server => server.visible_models || Object.keys(server.models);
// Two providers can serve a model under the same name: the picker then names the provider.
const pickerLabel = (server, k, m, visible) =>
  Object.entries(server.models).some(([o, x]) => o !== k && visible.has(o) && x.label === m.label && x.provider !== m.provider)
    ? `${m.label} (${providerName(server, m)})` : m.label;
function modelPickerHTML(server) {
  const visible = new Set(pickerVisible(server));
  const grp = f => Object.entries(server.models).filter(([k, m]) => visible.has(k) && f(m))
    .map(([k, m]) => `<option value="${k}" data-tooltip="${esc(modelInfo(server, m))}">${esc(pickerLabel(server, k, m, visible))}</option>`).join('');
  const nsfw = server.nsfw_group ? grp(m => m.nsfw) : '';   // the provider names this group (WaveSpeed: Spicy); no name, no group
  return `<optgroup label="${esc(t('Image'))}">${grp(m => !isV(m) && !is3D(m) && !isAudio(m) && !m.nsfw)}</optgroup><optgroup label="${esc(t('Video'))}">${grp(m => isV(m) && !m.nsfw)}</optgroup>`
    + (Object.values(server.models).some(isAudio) ? `<optgroup label="${esc(t('Music'))}">${grp(isAudio)}</optgroup>` : '')
    + (Object.values(server.models).some(is3D) ? `<optgroup label="${esc(t('3D'))}">${grp(is3D)}</optgroup>` : '')
    + (nsfw ? `<optgroup label="${esc(server.nsfw_group)}">${nsfw}</optgroup>` : '');
}
/** The quiet tag beside a model in Options when its provider currently discounts it, such as "10% off"; '' otherwise. */
const discTag = (server, k) => { const d = +((server.discounts || {})[k]) || 0; return d > 0 ? t('{n}% off', {n: d}) : ''; };
function modelChecksHTML(server) {
  const visible = new Set(server.visible_models || []), bag = new Set(server.money_bag || []);
  const group = (name, filter) => {
    const items = Object.entries(server.models).filter(([, m]) => filter(m));
    return items.length ? `<div class="modelgroup"><label class="h">${esc(name)}</label><div class="modelgrid">` + items
      .map(([k, m]) => `<label class="chk" data-provider="${esc(m.provider || '')}" data-tooltip="${esc(modelInfo(server, m))}"><input type="checkbox" data-model-visible="${k}" ${visible.has(k)?'checked':''}>${esc(m.label)}${bag.has(k)?` <span aria-label="${esc(t('cheaper provider'))}">💰</span>`:''}<span class="disctag" data-disc-tag="${k}"${discTag(server, k)?'':' hidden'}>${discTag(server, k)}</span></label>`).join('') + '</div></div>' : '';
  };
  return group(t('Image'), m => !isV(m) && !is3D(m) && !isAudio(m) && !m.nsfw) + group(t('Video'), m => isV(m) && !m.nsfw)
    + group(t('Music'), isAudio) + group(t('3D'), is3D) + (server.nsfw_group ? group(server.nsfw_group, m => m.nsfw) : '');
}
/** The provider filter above the model checkboxes: All providers, then each provider with its model count, by name.
 * Empty when only one provider serves models. */
function providerFilterHTML(server, chosen) {
  const counts = {};
  for (const m of Object.values(server.models)) if (m.provider) counts[m.provider] = (counts[m.provider] || 0) + 1;
  const ids = Object.keys(counts).sort((a, b) => providerName(server, {provider: a}).localeCompare(providerName(server, {provider: b})));
  if (ids.length < 2) return '';
  const opt = (v, text) => `<option value="${esc(v)}"${v === (chosen || '') ? ' selected' : ''}>${esc(text)}</option>`;
  return opt('', t('All providers ({n})', {n: Object.keys(server.models).length})) + ids.map(id => opt(id, `${providerName(server, {provider: id})} (${counts[id]})`)).join('');
}
/** The quiet line under the picker when another provider serves the selected model for less at default settings:
 * {model, text, button, title}, or null. */
function cheaperView(server, model) {
  const c = (server.cheaper || {})[model], m = server.models[model], alt = c && server.models[c.model], fx = fxOf(server);
  if (!m || !alt) return null;
  const video = isV(alt), from = providerName(server, alt);
  // No usable key for the cheaper provider: the button opens its key field; the model loads once the key is saved.
  const needsKey = providerKeyState(server, alt) !== 'ready' ? alt.provider : null;
  const v = {price: money(c.price, priceFx(server, alt)), provider: from, current_provider: providerName(server, m),
    current_price: money(c.current_price, priceFx(server, m)), model: alt.label, amount: money(c.current_price - c.price, fx)};
  return {model: c.model, needsKey,
    text: video ? t('💰 {price} per video from {provider} ({current_provider}: {current_price})', v) : t('💰 {price} per image from {provider} ({current_provider}: {current_price})', v),
    button: needsKey ? t('Add key') : t('Switch'),
    title: needsKey ? t('Paste your {provider} key in Options to load {model} from {provider}. Prices are at default settings.', v)
      : t('Load {model} from {provider} in the picker. Prices are at default settings.', v),
    flag: video ? t('⚑ Cheaper from {provider}: save {amount} per video', v) : t('⚑ Cheaper from {provider}: save {amount} per image', v)};
}
function modelCountText(server, selected) {
  const saved = new Set(server.visible_models || []), changed = selected.length !== saved.size || selected.some(x => !saved.has(x));
  const v = {n: Object.keys(server.models).length, k: selected.length};
  return changed ? t('{n} available · {k} will be in picker after saving', v) : t('{n} available · {k} are in picker', v);
}

// ---- model inputs read from the API catalog ----
/** Parse the "Additional model inputs" boxes ([{name, type, value}]) into {value} or {error}. */
function parseApiInputs(entries) {
  const parse = ({name, type, value}) => {
    if (type === 'media-list') return {value: value.split(/\r?\n/).map(s => s.trim()).filter(Boolean)};
    if (type === 'array' || type === 'object') { try { return {value: JSON.parse(value)}; } catch { return {error: t('{name} needs valid JSON', {name})}; } }
    if (type === 'integer' || type === 'number') return {value: Number(value)};
    if (type === 'boolean') return {value: value === 'true'};
    return {value};
  };
  const parsed = entries.map(e => ({...e, value: e.value.trim()})).filter(e => e.value).map(e => [e.name, parse(e)]);
  const bad = parsed.find(([, r]) => r.error);
  return bad ? {error: bad[1].error} : {value: Object.fromEntries(parsed.map(([name, r]) => [name, r.value]))};
}
/** The extra catalog inputs the panel does not already cover; previous: {name: typed value} to keep. */
function apiInputsHTML(m, ctx, previous) {
  if (is3D(m)) return Object.entries(m.api_fields || {}).map(([name]) => `<div><label class="h">${esc(t('Source 3D model'))}</label><input type="text" data-api-input="${name}" data-type="string" data-model-source value="${esc(previous[name] || '')}" placeholder="https://…"><button type="button" data-pick-model>${esc(t('Choose model file'))}</button></div>`).join('');
  if (m.media_clip_range) {
    const [min, max] = m.media_clip_range;
    return `<div><label class="h" for="merger-videos">${esc(t('Video clips'))}</label>
      <textarea id="merger-videos" data-api-input="videos" data-type="media-list" data-merger-media="video" placeholder="https://…">${esc(previous.videos || '')}</textarea>
      <small class="dim">${esc(t('Add {min} to {max} clips in playing order. Enter one URL per line.', {min, max}))}</small>
      <button type="button" data-pick-merger-media="video">${esc(t('Choose video files'))}</button></div>
      <div><label class="h" for="merger-audio">${esc(t('Background music'))}</label>
      <input id="merger-audio" type="text" data-api-input="audio" data-type="string" data-merger-media="audio" placeholder="https://…" value="${esc(previous.audio || '')}">
      <button type="button" data-pick-merger-media="audio">${esc(t('Choose audio file'))}</button></div>`;
  }
  if (!m.catalog_endpoints) return '';
  const mode = catalogMode(m, ctx), endpoint = m.catalog_endpoints[mode] || m.catalog_endpoints.frames;
  const plan = m.slots?.[mode] || (mode === 'frames_last' ? m.slots?.frames : null);   // fields filled from the image slots
  const handled = new Set(['prompt','resolution','size','negative_prompt','seed', ...m.options.map(o => o.key),
    // edit and motion follow their source video unless these are set below; extend uses the duration box
    ...(FOLLOWS_SOURCE.includes(mode) ? [] : ['aspect_ratio']),
    ...(['edit','motion'].includes(mode) ? [] : ['duration']),
    ...(plan && plan.field ? [plan.field, ...(plan.kind === 'frames' ? ['last_image','keyframes','end_image_url'] : [])] : [])]);
  const labels = {script: t('Script'), language: t('Language'), draft_id: t('Draft id'), presenter_image: t('Presenter image URL'),
    presenter_audio: t('Presenter audio URL'), guest_image: t('Guest image URL'), guest_audio: t('Guest audio URL'),
    background_music: t('Background music URL'), tier_labels: t('Tier labels')};
  return Object.entries(endpoint.fields).filter(([name]) => !handled.has(name)).map(([name, prop]) => {
    const type = prop.type || 'string', required = endpoint.required.includes(name);
    const videoList = name === 'reference_videos' || (m.explicit_modes && name === 'videos');
    const displayName = labels[name] || (m.explicit_modes && name === 'videos' ? t('Reference videos')
      : m.explicit_modes && name === 'audios' ? t('Reference audio clips') : name.replaceAll('_',' '));
    const label = displayName + (required ? ' *' : '');
    const value = previous[name] ?? '';
    const attr = `data-api-input="${esc(name)}" data-type="${esc(type)}"`;
    const control = prop.enum ? `<select ${attr}><option value="">${esc(t('Default'))}</option>${prop.enum.map(v => `<option value="${esc(v)}" ${String(v)===value?'selected':''}>${esc(v)}</option>`).join('')}</select>`
      : type === 'boolean' ? `<select ${attr}><option value="">${esc(t('Default'))}</option><option value="true" ${value==='true'?'selected':''}>${esc(t('Yes'))}</option><option value="false" ${value==='false'?'selected':''}>${esc(t('No'))}</option></select>`
      : type === 'array' || type === 'object' ? `<textarea ${attr} ${videoList?'data-video-refs="1"':''} ${prop.maxItems?`data-max-items="${prop.maxItems}"`:''} placeholder='${name==='tier_labels'?'["S","A","B","C","D"]':type==='array'?'["https://…"]':'{}'}' style="min-height:58px">${esc(value)}</textarea>`
      : name === 'script' ? `<textarea ${attr} maxlength="${prop.maxLength}">${esc(value)}</textarea>`
      : name === 'video' ? `<input ${attr} type="text" data-video-refs="1" data-single="1" placeholder="https://…" value="${esc(value)}">`
      : name === 'audio' ? `<input ${attr} type="text" placeholder="https://…/audio.mp3" value="${esc(value)}">`
      : `<input ${attr} type="${type==='integer'||type==='number'?'number':'text'}" ${type==='number'?'step="any"':''} ${prop.maxLength?`maxlength="${prop.maxLength}"`:''} value="${esc(value)}">`;
    const note = name === 'video' ? (m.local_media ? t('Drop a result video here, or paste a video URL.') : t('Drop a result video here to use its hosted URL, or paste a video URL.'))
      : name === 'audio' ? t('Paste a public audio URL.')
      : name === 'tier_labels' ? t('Enter five tier names in a JSON array, best to worst.')
      : videoList ? t('Drop a result video here to add its hosted URL.')
      : prop.maxItems ? t('Up to {n} items; enter a JSON array.', {n: prop.maxItems}) : '';
    const help = note ? `<small class="dim">${esc(note)}</small>` : '';
    return `<div><label class="h">${esc(label)}</label>${control}${help}</div>`;
  }).join('');
}
/** What a result video dropped on a video box stands for: its hosted URL, else (for a provider that takes local
    files as data, local_media) the file itself, else null. */
const droppedVideo = (m, url, file) => url || (m.local_media ? file : null);
/** Add a hosted video URL to a "video" or "reference_videos" box: {value} to put in the box, or {error}. */
function addVideoUrl(box, url) {
  if (!url) return {error: t('This video’s hosted URL has expired or is unavailable.')};
  if (box.single) return {value: url};
  let values;
  try { values = box.value.trim() ? JSON.parse(box.value) : []; } catch (e) { return {error: e.message}; }
  if (!Array.isArray(values)) return {error: t('Reference videos needs a JSON array of URLs.')};
  if (values.length >= +box.maxItems) return {error: t('This model accepts at most {n} reference videos.', {n: box.maxItems})};
  return {value: JSON.stringify([...values, url])};
}

// ---- reference slots ----
const occupied = r => !!(r && (r.data || r.file || (r.url && r.url.trim())));
const usedCount = refs => refs.filter(occupied).length;
const firstFree = refs => refs.findIndex(r => !occupied(r));
/** The slot a dropped or picked image goes to: the given slot, else the first free one (-1 when full). */
const targetSlot = (refs, slot) => slot == null ? firstFree(refs) : slot;
/** Up to `count` free slot indexes from `start` on, in order. */
const freeSlots = (refs, start, count) =>
  refs.map((r, i) => i).filter(i => i >= start && !occupied(refs[i])).slice(0, count);
/** The slots for a model taking `max` images: with fewer slots, filled ones move up so their images are kept. */
function fitSlots(refs, max) {
  const kept = refs.slice(max).some(occupied) ? [...refs.filter(occupied), ...refs.filter(r => !occupied(r))] : refs;
  return Array.from({length: Math.max(0, max) || 0}, (_, i) => i < kept.length ? kept[i] : {});
}
/** The slots after the image in slot `from` is dragged to slot `to`: it takes that place and the slots between shift over. */
function moveSlot(list, from, to) {
  const next = [...list], [moved] = next.splice(from, 1);
  next.splice(to, 0, moved);
  return next;
}
// ---- @image N reference tags (converted to each model's wording by the server; see ref_tags.py) ----
const REF_TAG = /(?<![\w@])@image ?(\d+)(?!\w)/gi;
/** Prompt text as HTML with each `@image N` tag in a <mark class="reftag">. With `refs` (the slots), a tag
 *  whose slot holds no image also gets the class "missing". */
const tagHTML = (text, refs = null) => {
  const s = String(text ?? ''); let out = '', at = 0;
  for (const m of s.matchAll(REF_TAG)) {
    const missing = refs && !occupied(refs[+m[1] - 1]);
    out += esc(s.slice(at, m.index)) + `<mark class="reftag${missing ? ' missing' : ''}">${esc(m[0])}</mark>`;
    at = m.index + m[0].length;
  }
  return out + esc(s.slice(at));
};
/** The prompt with its `@image N` tags renumbered to follow their images after moveSlot(…, from, to) on `count`
 *  slots, keeping each tag's own spelling. Tags past the last slot stay as written. */
function retagPrompt(text, count, from, to) {
  const order = moveSlot([...Array(count).keys()], from, to);   // new position → old slot
  return String(text ?? '').replace(REF_TAG, (tag, n) => {
    const at = order.indexOf(+n - 1);
    return at < 0 ? tag : tag.slice(0, -n.length) + (at + 1);
  });
}
/** True when images sit in slots the prompt names with `@image N` tags (image references, a video's reference
 *  mode) but the prompt has no tag at all, as after switching to another prompt: the collapsed reference
 *  section then glows so the forgotten images are noticed. Source images and video frames are not tagged. */
const untaggedRefs = (m, mode, text, refs) => {
  if (!m) return false;
  const tagged = isV(m) ? mode === 'refs' : !(m.no_aspect && m.needs_image) && !m.slot_labels;
  return tagged && usedCount(refs) > 0 && !String(text ?? '').match(REF_TAG);
};
/** The highlight layer behind the prompt box: the same text, tags marked; a final line break keeps its line. */
const promptBackdropHTML = (text, refs) => tagHTML(text, refs) + (/\n$/.test(text) || !text ? ' ' : '');
const preview = r => /^https?:/.test((r.url||'').trim()) ? r.url.trim() : (r.data || (r.file ? '/file?p='+encodeURIComponent(r.file) : ''));
function slotLabel(m, mode, i) {
  const n = {n: i+1};
  if (is3D(m) && m.slot_views) {
    const views = {front: t('Front view'), back: t('Back view'), left: t('Left view'), right: t('Right view'),
      top: t('Top view'), bottom: t('Bottom view'), left_front: t('Left front view'), right_front: t('Right front view')};
    return views[m.slot_views[i]] || t('View {n}', n);
  }
  if (is3D(m) && m.priority_refs) return i === 0 ? t('Front view') : t('View {n}', n);
  if (is3D(m) && !m.needs_image) return t('Texture image');
  // Named image slots (Nano Banana 3 Segment: source, then a marked copy); an empty list numbers plain images.
  if (!isV(m) && m.slot_labels) return {source: t('Source image'), marked: t('Marked image')}[m.slot_labels[i]] || t('Image {n}', n);
  if (!isV(m)) return (m.no_aspect && m.needs_image) || (m.image_style === 'ideogram46' && i === 0 && m.max_refs)
    ? t('Source image') : t('Ref {n}', n);
  const plan = slotPlan(m, mode);
  if (mode === 'refs' || plan?.kind === 'list') return t('Image {n}', n);
  if (plan?.kind === 'last') return t('Last frame');
  if (plan && mode !== 'frames') return mode === 'avatar' ? t('Avatar image') : t('Character image');
  if (i === 0) return t('First frame');
  return m.frames_max === 2 ? t('Last frame') : t('Frame {n}', n);
}
const slotPreviewHTML = (m, mode, i, pv) => pv
  ? `<img src="${esc(pv)}" alt="${esc(t('Reference {n} preview', {n: i+1}))}" draggable="false"><button class="x" data-x="${i}">✕</button>`
  : `${esc(slotLabel(m, mode, i))}<br>${esc(t('drop / click / paste'))}`;
const slotsHTML = (m, mode, refs) => refs.map((r, i) => {
  const pv = preview(r);
  const prime = !isV(m) && i < (m.priority_refs || 0);   // the slots the model weighs most
  return `<div class="slot${prime?' prime':''}"><div class="drop${pv?' has':''}" data-i="${i}"${pv?' draggable="true"':''}>${slotPreviewHTML(m, mode, i, pv)}</div><input type="text" data-u="${i}" placeholder="${esc(t('or paste image URL'))}" value="${esc(r.url||'')}"></div>`;
}).join('');
const refCountText = refs => { const n = usedCount(refs); return n ? t('({n} of {total} used)', {n, total: refs.length}) : t('(up to {n})', {n: refs.length}); };
/** Draft (reopened batch) references: URLs stay URLs, anything else is a local file. */
const draftRefs = list => (list || []).map(u => /^https?:/.test(u) ? {url:u} : {file:u});
/** What Generate sends for each filled slot. */
const refsPayload = refs => refs.map((r, i) => ({...r, slot:i})).filter(occupied)
  .map(r => (r.url && r.url.trim()) ? {url:r.url, slot:r.slot} : r.file ? {file:r.file, slot:r.slot} : {data:r.data, name:r.name, slot:r.slot});
/** The local images Generate uploads, by slot, so their hosted URLs can be filled in afterwards. */
const refSnapshot = refs => Object.fromEntries(refs.flatMap((r, i) => (r.data || r.file) && !(r.url && r.url.trim()) ? [[i, r.data || r.file]] : []));
/** Put the hosted URLs of uploaded local images into the slots that still hold them: the slot they were sent
 *  from, else the slot the image was dragged to since. */
function fillUploads(refs, pendingFill, batches) {
  const relevant = batches.filter(b => pendingFill[b.id]);
  const waits = (r, src) => !!src && r && (r.data || r.file) === src && !(r.url && r.url.trim());
  const next = relevant.reduce((acc, b) => (b.uploaded || []).reduce((rs, u) => {
    const src = pendingFill[b.id][u.slot], i = waits(rs[u.slot], src) ? u.slot : rs.findIndex(r => waits(r, src));
    return i < 0 ? rs : setAt(rs, i, {...rs[i], url:u.url});
  }, acc), refs);
  const done = new Set(relevant.filter(b => (b.uploaded || []).length || b.jobs.every(j => ['done','failed'].includes(j.status))).map(b => b.id));
  return {refs: next, pendingFill: Object.fromEntries(Object.entries(pendingFill).filter(([id]) => !done.has(id))), changed: next.some((r, i) => r !== refs[i])};
}

// ---- the settings panel ----
// mode: a reopened draft's own mode, else References wherever the model has it, else Frames
function sourceHint(m, mode) {
  const plan = slotPlan(m, mode), n = plan?.max || 0;
  const video = t('Drop a result video on the video field below, or paste a video URL.'), join = (...x) => x.filter(Boolean).join(' ');
  const imgs = !n ? t('Reference images are not used.') : plan.kind === 'last' ? t('Slot 1 is an optional last frame.') : plan.kind === 'list' ? t('Up to {n} reference images, in slot order.', {n}) : '';
  if (mode === 'avatar') return t('Slot 1 is the face to animate. Paste the audio URL in the audio field below.');
  if (mode === 'motion') return join(video, plan?.kind === 'frames' ? t('Slot 1 is the character that takes on the motion.') : imgs);
  if (mode === 'extend') return join(video, t('The duration is the length added.'), imgs);
  return join(video, imgs);
}
const optionLabel = o => t(o.label_key || o.label, o.label_vars);   // label_key: one translation key for a label that varies
const optionHelp = (m, o) => o.help_key ? t(o.help_key) : is3D(m) && o.help ? t(o.help) : (o.help || '');
function optionChoice(m, key, choice) {
  if (key === 'caption_style' || key === 'board_style') {
    const labels = {bold: t('Bold'), highlight: t('Highlight'), clean: t('Clean'), boxed: t('Boxed'),
      pastel: t('Pastel'), classic: t('Classic'), vivid: t('Vivid'), soft: t('Soft'), mono: t('Monochrome')};
    return labels[choice] || choice;
  }
  return is3D(m) ? t(String(choice)) : choice;
}
const optionsHTML = m => m.options.map(o => ({...o, label: optionLabel(o), help: optionHelp(m, o)})).map(o => o.type === 'bool'
  ? `<div class="chk"><input type="checkbox" id="opt_${o.key}" ${o.default?'checked':''}><label for="opt_${o.key}">${esc(o.label)}</label></div>`
  : o.type === 'text' ? `<div><label class="h" for="opt_${o.key}">${esc(o.label)}</label><input type="text" id="opt_${o.key}" placeholder="${esc(o.placeholder ?? 'https://…')}" value="${esc(o.default||'')}">${o.help?`<small class="dim">${esc(o.help)}</small>`:''}</div>`
  : o.type === 'textarea' ? `<div><label class="h" for="opt_${o.key}">${esc(o.label)}</label><textarea id="opt_${o.key}">${esc(o.default||'')}</textarea>${o.help?`<small class="dim">${esc(o.help)}</small>`:''}</div>`
  : o.type === 'number' ? `<div><label class="h">${esc(o.label)}</label><input type="number" id="opt_${o.key}" value="${o.default}" ${o.minimum!=null?`min="${o.minimum}"`:''} ${o.maximum!=null?`max="${o.maximum}"`:''} step="${o.step||'any'}">${o.help?`<small class="dim">${esc(o.help)}</small>`:''}</div>`
  : `<div><label class="h">${esc(o.label)}</label><select id="opt_${o.key}">${o.choices.map(c => `<option value="${esc(c)}" ${c===o.default?'selected':''}>${esc(optionChoice(m,o.key,c))}</option>`).join('')}</select>${o.help?`<small class="dim">${esc(o.help)}</small>`:''}</div>`).join('');
/** Whether each model option is shown: some only apply with or without reference images, or to the current endpoint. */
function optionShown(m, ctx, key) {
  if (m.options.some(o => o.key === key && o.every_endpoint)) return true;   // accepted by every endpoint
  if (m.catalog_endpoints) return key in catalogFields(m, ctx);
  if ((m.edit_only_options || []).includes(key)) return ctx.n > 0;
  if ((m.t2i_only_options || []).includes(key)) return !ctx.n;
  return true;
}

const webpageLayout = (m, form) => m.image_style === 'kling-long' && form.opts.skill?.value !== 'ecommerce';
const ideogramSourceShape = (m, form) => m.image_style === 'ideogram46' &&
  (form.opts.edit_precision?.value === 'high' || !!form.opts.mask_url?.value.trim());
const modelResolutionChoices = (m, form, ctx) => {
  if (ctx.n && m.edit_omit?.includes('resolution')) return [];
  const resolutions = availableRes(m, ctx);
  return m.image_style === 'ideogram46' && form.opts.quality?.value === 'very_low'
    ? resolutions.filter(r => r !== '4k') : resolutions;
};
function optionVisibility(m, form, ctx) {
  const shown = Object.fromEntries(m.options.map(o => [o.key, optionShown(m, ctx, o.key)]));
  if (m.image_style === 'kling-long') {
    shown.length = !webpageLayout(m, form);
    shown.style_image_url = shown.subject_image_url = !shown.length;
  }
  if (m.image_style === 'ideogram46' && m.provider === 'fal' && m.needs_image) {
    const precise = form.opts.edit_precision?.value === 'high';
    shown.context_window = shown.context_window_box = precise;
    shown.background = !precise;
  }
  if (m.media_clip_range) shown.transition_duration = form.opts.transition?.value !== 'none';
  if ('caption_style' in shown) shown.caption_style = form.opts.captions?.checked ?? m.options.find(o => o.key === 'captions').default;
  return shown;
}
/** A resolution as the menu shows it: the delivered size where the model lists one (FLUX 3 Video). With Auto
 *  the size follows the input's shape, so the 16:9 size is shown with its ratio. */
function resolutionLabel(m, res, aspect) {
  const sizes = m.resolution_sizes; if (!sizes) return res;
  const size = (sizes[aspect] || sizes['16:9'] || {})[res];
  return !size ? res : sizes[aspect] ? size : t('{size} at 16:9', {size});
}
const resolutionOptionsHTML = (m, resolutions, aspect) =>
  resolutions.map(x => `<option value="${esc(x)}">${esc(resolutionLabel(m, x, aspect))}</option>`).join('');
/** The chip icon's size in px for an "W:H" aspect: that shape scaled to fit a 16×12 box; null for "auto". */
function aspectShape(aspect) {
  const m = /^(\d+):(\d+)$/.exec(aspect || '');
  if (!m) return null;
  const w = +m[1], h = +m[2], k = Math.min(16 / w, 12 / h), px = v => Math.round(v * k * 10) / 10;
  return {w: px(w), h: px(h)};
}
function aspectChipsHTML(aspects, chosen, auto) {
  return aspects.map(x => {
    const s = aspectShape(x), icon = s ? `<i class="ar" aria-hidden="true"><i style="width:${s.w}px;height:${s.h}px"></i></i>` : '';
    return `<span class="chip${x===chosen?' on':''}" data-a="${x}">${icon}${x==='auto'?esc(aspects.length===1?auto:t('Auto')):x}</span>`;
  }).join('');
}
/** The aspects in the user's order: those in `order` first, as ordered there, then the rest as the model lists them. */
function orderAspects(aspects, order) {
  const known = (order || []).filter((a, i, all) => aspects.includes(a) && all.indexOf(a) === i);
  return [...known, ...aspects.filter(a => !known.includes(a))];
}
/** The order after the chip at `from` among `shown` is dragged to `to`; aspects of the model's other lists keep their places after. */
function movedAspectOrder(shown, order, from, to) {
  const moved = moveSlot(shown, from, to);
  return [...moved, ...(order || []).filter(a => !moved.includes(a))];
}
function countView(server, m, isVideo, selected, optionCount) {
  const max = m.sequential ? m.max_count : (server.max_generations || 8), shown = m.sequential ? max : Math.max(max, selected);
  const audio = isAudio(m);
  const seedNote = m.seed ? t('With a seed set, each uses seed+1, +2… so they differ.') : '', join = (...x) => x.filter(Boolean).join(' ');
  return {
    options: optionCount !== shown ? shown : null,   // rebuild the menu only when its length changes
    value: String(m.sequential ? Math.min(selected, max) : selected),
    label: m.sequential ? t('Images from one request (max {n})', {n: max}) : audio ? t('Songs (max {n})', {n: max}) : isVideo ? t('Videos (max {n})', {n: max}) : t('Generations (max {n})', {n: max}),
    hint: m.sequential ? t('One API call returns all the images.')
      : audio ? join(t('Each song is its own paid request, billed on the requested length.'), seedNote)
      : isVideo ? join(m.needs_image && t('Needs a first-frame image.'), (m.duration_price_with_base
        ? t('Each video has a base charge plus a rate per requested second.')
        : m.no_prompt ? t('Each video is its own paid request, billed per second of input.') : t('Each video is its own paid request, billed per second of output.')), seedNote)
      : is3D(m) ? t('Each generation returns 3D files.')
      : m.no_aspect && m.needs_image && !m.no_prompt ? t('One request splits the source into a base image and transparent PNG layers. Each output image is billed separately.')
      : join(m.count_per_request > 1 && t('Each generation returns {n} images.', {n: m.count_per_request}), t('Several generations run as parallel API calls.'), seedNote),
  };
}
/** Everything the settings panel shows for the selected model.
    reset: a different model was chosen (options go back to their defaults); draftMode: a reopened draft's video mode;
    aspect: the aspect chosen before. Returns the values to show, with the chosen video mode and aspect. */
function panel(server, form, refs, aspect, {reset = false, draftMode} = {}) {
  const m = server.models[form.model], video = isV(m), audio = isAudio(m);
  const mode0 = reset && video ? (m.modes.includes(draftMode) ? draftMode : m.default_mode || (m.modes.includes('refs') ? 'refs' : 'frames')) : form.rmode;
  const mode = video && !m.modes.includes(mode0) ? m.modes[0] : mode0;
  if (reset) form = {...form, opts: {}};
  const n = usedCount(refs), hasRefs = n > 0, ctx = {mode, n};
  const editing = video && SOURCE_MODES.includes(mode);
  const fixedShape = ideogramSourceShape(m, form) && (m.needs_image || hasRefs);
  const modeAspects = video && (m.explicit_modes || m.mode_aspects || editing || hasRefs) ? m['aspects_'+mode] : null;
  const aspects = fixedShape ? ['auto'] : video ? (modeAspects || m.aspects) : ((hasRefs && m.aspects_edit) || m.aspects);
  const prev = !reset && aspect;
  const chosen = aspects.includes(prev) ? prev : aspects.includes(m.default_aspect) ? m.default_aspect : aspects[0];
  const auto = !video ? t('Auto') : (m.video_style === 'kling45' && mode === 'text') ? t('Auto')
    : editing ? (mode === 'avatar' ? t('Auto (follows the image)') : t('Auto (follows the source video)')) : t('Auto (follows the first frame)');
  const allowed = (audio || video) ? allowedDurations(m, ctx) : null;
  const durMin = allowed?.[0] ?? m.min_duration, durMax = allowed?.[allowed.length-1] ?? m.max_duration;
  const resolutions = modelResolutionChoices(m, form, ctx);
  const klingDraft = m.video_style === 'kling45' && mode === 'draft';
  return {
    model: form.model, mode, aspect: chosen,
    showPrompt: !m.no_prompt && (!is3D(m) || !!m.mesh_schema?.prompt) && !klingDraft,
    promptOptional: m.video_style === 'kling45' ? mode !== 'text'
      : m.video_style === 'pixverse7' ? mode === 'frames' : null,
    promptPlaceholder: is3D(m) ? t('Describe the 3D model…') : audio ? t('Describe the song…') : t('Describe the image…'),
    modes: video ? Object.fromEntries(['frames','refs','ref_edit','edit','extend','motion','avatar','draft',
      ...(m.modes.includes('text') ? ['text'] : [])].map(x => [x, m.modes.includes(x)])) : null,
    showModes: video && m.modes.length > 1,
    modeHint: !video ? null : mode === 'draft'
      ? t("Paste the draft id from a 480p result. The duration is that draft's length, used for the 1080p price.")
      : mode === 'text' ? '' : editing ? sourceHint(m, mode)
      : (m.video_style === 'pixverse7' && mode === 'refs')
        ? t('Name images image1, videos video1 and audio clips audio1. Refer to them as @image1, @video1 and @audio1.')
      : (mode === 'refs' || mode === 'ref_edit') ? m.refs_hint
      : m.frames_max > 2 ? t('Slot 1 is the first frame and the last filled slot is the last frame; any in between are keyframes, in order.')
      : m.frames_max === 2 ? t('Slot 1 is the first frame; slot 2 is an optional last frame.') : t('The image is the first frame.'),
    aspectsHTML: aspectChipsHTML(aspects, chosen, auto),
    hideAspect: !!m.no_aspect || klingDraft,
    showDuration: audio || (video && !['edit','motion','avatar'].includes(mode) && (mode === 'draft' || !m.catalog_endpoints || !!catalogFields(m, ctx).duration)),
    hideRefs: !!m.media_clip_range || webpageLayout(m, form) || (is3D(m) && !m.max_refs) || audio || (m.video_style === 'kling45' && mode !== 'frames'),
    duration: (audio || video) ? {min: durMin, max: durMax, label: video && mode === 'extend' ? t('Added length ({min}–{max} s)', {min: durMin, max: durMax}) : t('Duration ({min}–{max} s)', {min: durMin, max: durMax}),
      value: form.dur === '' ? m.default_duration : clampDur(m, ctx, form.dur)} : null,
    apiInputsHTML: ((m.catalog_endpoints || m.media_clip_range || is3D(m)) && apiInputsHTML(m, ctx, reset ? {} : form.apiInputs)) || null,
    resolutions, resolution: !reset && resolutions.includes(form.res) ? form.res : resolutions.includes(m.default_resolution) ? m.default_resolution : resolutions[0],
    formats: m.formats, format: !reset && m.formats.includes(form.fmt) ? form.fmt : (m.default_format || m.formats[0]),
    showNegative: !!m.negative, showSeed: !!m.seed,
    optionsHTML: reset ? optionsHTML(m) : null,
    optionShown: optionVisibility(m, form, ctx),
    count: countView(server, m, video, reset && video ? 1 : +form.count || 1, form.countOptions),
  };
}

// ---- prices ----
const optionValues = (m, opts) => Object.fromEntries(m.options.map(o => [o.key, o.type === 'bool' ? opts[o.key]?.checked : opts[o.key]?.value]));
const durationFor = (m, form, refs) => (isV(m) || isAudio(m)) ? clampDur(m, {mode: form.rmode, n: usedCount(refs)}, form.dur) : null;
const modelRefs = (m, form, refs) => webpageLayout(m, form) ? [] : refs;
function kling45Error(m, mode, refs, inputs) {
  if (m.video_style !== 'kling45') return null;
  if (mode === 'frames' && !occupied(refs[0])) return t('Add a source image in reference slot 1.');
  if (mode === 'draft' && !String(inputs.draft_id || '').trim()) return t('Paste a draft id.');
  return null;
}
function requestRefs(m, form, refs) {
  if (isAudio(m) || (m.video_style === 'kling45' && form.rmode !== 'frames')) return [];
  return modelRefs(m, form, refs);
}
function mediaInputError(m, inputs) {
  if (!m.media_clip_range) return null;
  const [min, max] = m.media_clip_range, n = inputs.videos?.length || 0;
  return n >= min && n <= max ? null : t('Add {min} to {max} video clips in playing order.', {min, max});
}
function explicitModeError(m, mode, refs, inputs) {
  if (!m.explicit_modes) return null;
  if (mode === 'frames' && !occupied(refs[0])) return t('Add a source image in reference slot 1.');
  // fal PixVerse references need an image or a video. Audio alone is not a reference.
  if (m.video_style === 'pixverse7' && mode === 'refs' && !usedCount(refs) && !inputs.videos?.length)
    return t('Add a reference image or video.');
  if (mode === 'refs' && !usedCount(refs) && !inputs.videos?.length && !inputs.audios?.length)
    return t('Add a reference image, video or audio clip.');
  return null;
}
/** Named-view 3D models: the front view leads; a positional multiview array fills in slot order, no gaps. */
function viewInputError(m, refs) {
  if (!is3D(m) || !m.slot_views) return null;
  if (!occupied(refs[0])) return t('Add the front view in reference slot 1.');
  if (m.min_refs && usedCount(refs) < m.min_refs) return t('Add at least {n} views.', {n: m.min_refs});
  if (m.ordered_views && refs.some((r, i) => !occupied(r) && refs.slice(i + 1).some(occupied)))
    return t('Fill the views in slot order, without gaps.');
  return null;
}
/** The /api/estimate request for a model priced by its provider's price API ({body}), or {error} for bad inputs. */
function quoteRequest(server, form, refs, aspect) {
  const m = server.models[form.model], inputs = parseApiInputs(form.apiInputList);
  if (inputs.error) return {error: inputs.error};
  const mediaError = mediaInputError(m, inputs.value) || explicitModeError(m, form.rmode, refs, inputs.value) || kling45Error(m, form.rmode, refs, inputs.value);
  if (mediaError) return {error: mediaError};
  refs = requestRefs(m, form, refs);
  const viewError = viewInputError(m, refs);
  if (viewError) return {error: viewError};
  if (m.needs_image && !usedCount(refs)) return {error: t('Add a source image in reference slot 1 to see the price.')};
  if (m.api_fields?.model && !inputs.value.model) return {error: t('Choose a source 3D model.')};
  return {body: {model: form.model, aspect, resolution: form.res || null, format: m.formats.length ? form.fmt : null,
    options: optionValues(m, form.opts), reference_count: usedCount(refs), count: +form.count || 1, negative: form.neg,
    duration: durationFor(m, form, refs), ref_mode: isV(m) ? form.rmode : null, api_inputs: inputs.value}};
}
const quoteButton = (quote, fx = USD) => ({text: t('Generate · {price}', {price: money(quote.total_after_discount_usd, fx)}),
  title: quote.output_only ? t('This price is the output only. Reference videos add their own seconds at the same rate.')
    : quote.upper_bound ? t('Upper bound: source-sized edits are quoted at the highest rate for this quality.') : ''});
/** Sum independently priced aspect ratios without rounding each displayed price first. */
function aspectQuoteButton(entries, fx = USD) {
  if (entries.length === 1) return quoteButton(entries[0].quote, fx);
  const total = entries.reduce((n, e) => n + e.quote.total_after_discount_usd, 0);
  return quoteButton({total_after_discount_usd: total,
    upper_bound: entries.some(e => e.quote.upper_bound), output_only: entries.some(e => e.quote.output_only)}, fx);
}
/** The Generate button for a model priced from the local tables, less WaveSpeed's discount. */
function localPrice(server, form, refs, aspectCount = 1) {
  const m = server.models[form.model], p = m.price, plain = {text: t('Generate'), title: ''}, fx = priceFx(server, m);
  if (!p) return plain;
  const disc = +((server.discounts || {})[form.model]) || 0, count = Math.max(1, +form.count || 1) * aspectCount;
  if (p.per_second) {
    const rate = p.per_second[form.res]; if (rate == null) return plain;
    const secs = durationFor(m, form, refs);
    return {text: t('Generate · {price}', {price: money(rate*secs*count*(1-disc/100), fx)}),
      title: ''};
  }
  const n = usedCount(refs), edit = n > 0, byRes = edit ? p.edit : p.t2i;
  const table = p.key ? byRes && byRes[form.opts[p.key]?.value ?? ''] : byRes;
  const base = table && table[form.res];
  if (base == null) return plain;
  const extra = edit && p.extra_ref && n > p.free_refs ? n - p.free_refs : 0, unit = base + extra * (p.extra_ref || 0);
  return {text: t('Generate · {price}', {price: money(unit*(1-disc/100)*count, fx)}), title: ''};
}
/** The /api/generate request ({body}) or {error}. */
function generateRequest(server, form, refs, aspect) {
  const m = server.models[form.model], inputs = parseApiInputs(form.apiInputList);
  if (inputs.error) return {error: inputs.error};
  const mediaError = mediaInputError(m, inputs.value) || explicitModeError(m, form.rmode, refs, inputs.value) || kling45Error(m, form.rmode, refs, inputs.value);
  if (mediaError) return {error: mediaError};
  refs = requestRefs(m, form, refs);
  const viewError = viewInputError(m, refs);
  if (viewError) return {error: viewError};
  if (m.needs_image && !usedCount(refs)) return {error: t('Add a source image in reference slot 1.')};
  if (m.api_fields?.model && !inputs.value.model) return {error: t('Choose a source 3D model.')};
  const takesPrompt = !m.no_prompt && (!is3D(m) || !!m.mesh_schema?.prompt) && !(m.video_style === 'kling45' && form.rmode === 'draft');
  return {body: {model: form.model, prompt: takesPrompt ? form.prompt : '', negative: form.neg, aspect, resolution: form.res,
    format: m.formats.length ? form.fmt : null, options: optionValues(m, form.opts), api_inputs: inputs.value,
    seed: m.seed ? form.seed : null, count: +form.count || 1, save_prompt: takesPrompt && form.savePrompt,
    duration: durationFor(m, form, refs), ref_mode: isV(m) ? form.rmode : null, refs: refsPayload(refs)}};
}

// ---- currency ----
/** A currency's name in the page's language (Intl), else the server's English name. */
const currencyName = c => { if (baseLanguage(lang.code) === 'en') return c.name;
  try { const x = new Intl.DisplayNames([lang.locale], {type: 'currency'}).of(c.code); return x && x !== c.code ? x : c.name; } catch { return c.name; } };
/** The <option>s of the Options currency menu, with the chosen code selected. */
const currencyOptionsHTML = cur => {
  const opt = (v, text) => `<option value="${esc(v)}"${v === cur.choice ? ' selected' : ''}>${esc(text)}</option>`;
  return opt('auto', t('Automatic · from your system ({code})', {code: cur.system || 'USD'})) + cur.choices.map(c => opt(c.code, `${c.code} · ${currencyName(c)}`)).join('');
};
/** The line under the currency menu. */
function currencyNote(server) {
  const code = chosenCurrency(server.currency), fx = fxOf(server);
  return code === 'USD' ? t('Providers charge in US dollars.')
    : fx.code === code ? t('Providers charge in US dollars. Prices and balances show in {code} at the European Central Bank rate of {date}: 1 USD = {rate} {code}.', {code, date: fx.date, rate: +fx.rate.toFixed(4)})
    : t('No {code} exchange rate is saved yet, so prices show in US dollars. Mondocraft reads the rate when it is online.', {code});
}

// ---- balances ----
const creditsHTML = (rows, shownProvider, fx = USD) => rows.filter(r => r.provider !== shownProvider).map(r => r.error
  ? `<small class="dim" data-tooltip="${esc(outboundError(r.error))}">${esc(t('{provider} balance unavailable.', {provider: r.provider}))}</small>`
  : `<small class="dim">${esc(creditBalance(r, fx))}</small>`).join('');
const creditBalance = (r, fx) => tn(r.credits, '{provider} balance: {count} credit ({amount})', '{provider} balance: {count} credits ({amount})',
  {provider: r.provider, count: countText(r.credits), amount: money(r.balance_usd, fx)});
const balanceText = (r, fx = USD) => r.balance_unavailable ? t('{provider} balance unavailable with this key.', {provider: r.provider}) : r.credits != null
  ? creditBalance(r, fx) : t('{provider} balance: {amount}', {provider: r.provider, amount: money(r.balance_usd, fx)});
/** The provider named on the balance line for a model key. */
const balanceProvider = (server, model) => providerName(server, server.models[model] || {}) || server.provider_label || 'Provider';

// ---- options panel ----
const discHTML = server => {
  const visible = new Set(pickerVisible(server));
  return Object.entries(server.models).filter(([k, m]) => visible.has(k) && m.provider === 'wavespeed').map(([k, m]) => {
    const d = (server.discounts || {})[k];
    return `<span>${esc(m.label)}</span><span id="d_${k}" style="text-align:right">${d==null?esc(t('not checked')):(+d)+'%'}</span>`;
  }).join('');
};
/** One line of the price-changes popup: a WaveSpeed discount change, or another provider's price drop. */
function priceChangeHTML(c, fx) {
  if ('from_price' in c) {
    const v = {price: money(+c.to_price, fx), provider: c.provider, was: money(+c.from_price, fx), unit: c.unit};
    const text = c.unit === 'seconds' ? t('{price} per second (price drop from {provider}, was {was})', v)
      : c.unit === 'images' ? t('{price} per image (price drop from {provider}, was {was})', v) : t('{price} per {unit} (price drop from {provider}, was {was})', v);
    return `<li><b>${esc(c.label)}</b>: ${esc(text)}</li>`;
  }
  const v = {n: +c.to, was: +c.from};
  return `<li><b>${esc(c.label)}</b>: ${esc(+c.to > +c.from ? t('{n}% off (new discount, was {was}%)', v) : t('{n}% off (was {was}%)', v))}${c.in_picker === false ? ' · ' + esc(t('not in your picker')) : ''}</li>`;
}
/** The discount check status. checked: the localized check time, or null. */
function discSyncView(sync, checked, fx = USD) {
  const changes = sync.changes || [];
  return {
    msg: sync.checking ? t('Checking WaveSpeed…') : sync.error ? outboundError(sync.error) : checked ? (changes.length ? t('Checked {time}.', {time: checked}) : t('Checked {time}. No discount changes.', {time: checked})) : t('Discounts have not been checked.'),
    bad: !sync.checking && (!!sync.error || !checked), checking: !!sync.checking,
    changesHTML: changes.length ? changes.map(c => priceChangeHTML(c, fx)).join('') : null,
  };
}
const modelUpdatesMsg = st => st.checking ? t('Checking WaveSpeed…') : outboundError(st.error) || (st.initialized ? t('Model list checked.') : t('Model list has not been checked.'));
// New models from each provider's catalog (BFL's from its release notes, linked by url); WaveSpeed's carry no provider field.
const MODEL_PAGES = {wavespeed: 'https://wavespeed.ai/models/', fal: 'https://fal.ai/models/'};
const MODEL_SOURCES = {wavespeed: 'WaveSpeed', fal: 'fal', bfl: 'Black Forest Labs'};
const modelUpdatesHTML = pending => pending.map(m => { const p = m.provider || 'wavespeed';
  return `<li><a href="${esc(m.url || (MODEL_PAGES[p] || MODEL_PAGES.wavespeed) + m.id)}" target="_blank" rel="noopener noreferrer">${esc(m.name)}</a> <span class="dim">${esc([MODEL_SOURCES[p] || p, m.type].filter(Boolean).join(' · '))}</span></li>`; }).join('');
const modelUpdatesCopy = pending => pending.map(m => [MODEL_SOURCES[m.provider || 'wavespeed'] || m.provider, m.id, m.type].filter(Boolean).join(' ')).join('\n');
/** WaveSpeed's key state, and the warning under the header: shown only while no provider has a usable key. */
function keyView(server) {
  const anyReady = server.key === 'ready' || (server.providers || []).some(p => p.key === 'ready');
  return {state: {ready: server.remembered ? t('✓ ready (remembered)') : t('✓ ready'), locked: t('🔒 saved, locked — unlock below'), missing: t('no key saved')}[server.key],
    warn: anyReady ? null : server.key === 'locked' ? t('API key is saved but locked. Open ⚙ Options and enter your passphrase.') : t('No API key yet. Open ⚙ Options and paste one under API keys.')};
}
/** Key state of the provider that serves a model: 'ready', 'locked' or 'missing'. */
const providerKeyState = (server, m) => m.provider === 'wavespeed' ? server.key
  : ((server.providers || []).find(p => p.name === m.provider) || {key: 'ready'}).key;
const providerKeyStatus = key => ({ready: t('✓ ready'), locked: t('🔒 saved with a passphrase: unlock it below, or paste the key again'), missing: t('no key')})[key] || '';
/** Options → API keys: one row per provider module, each with a key field and Save. */
const providerKeysHTML = rows => rows.map(p => `<div class="provider-key">
  <div class="provider-key-head"><b>${esc(p.label)}</b><span class="dim">${esc(providerKeyStatus(p.key))} · ${esc(tn(p.models, '{n} model', '{n} models'))}</span>${p.key_page ? `<a href="${esc(p.key_page)}" target="_blank" rel="noopener noreferrer">${esc(t('Get a key'))}</a>` : ''}</div>
  <div class="provider-key-line"><input type="password" data-provider-key="${esc(p.name)}" placeholder="${esc(t('paste {provider} API key', {provider: p.label}))}" aria-label="${esc(t('{provider} API key', {provider: p.label}))}" autocomplete="off"><button type="button" data-provider-save="${esc(p.name)}">${esc(t('Save'))}</button>${p.key === 'missing' ? '' : `<button type="button" data-provider-remove="${esc(p.name)}">${esc(t('Remove'))}</button>`}</div>
</div>`).join('');
/** The message after saving a key: the balance read with it, and any models added to the picker. */
function providerSavedText(r, fx = USD) {
  const n = r.added_models?.length, added = n ? ' ' + tn(n, '{n} model added to the picker.', '{n} models added to the picker.') : '', v = {provider: r.provider};
  return r.check_error
    ? {text: t('{provider} key saved. The balance check failed: {error}', {...v, error: outboundError(r.check_error)}) + added, bad: true}
    : r.balance_unavailable
    ? {text: t('{provider} key verified. Balance is unavailable with this key.', v) + added, bad: false}
    : {text: t('{provider} key saved.', v) + ` ${balanceText(r, fx)}.` + added, bad: false};
}
const connectionsHTML = entries => entries.length
  ? entries.map(e => `<div class="api-entry"><span><b>${esc(e.name)}</b><small>${esc(e.base_url)}</small></span><button type="button" data-api-remove="${esc(e.id)}">${esc(t('Remove'))}</button></div>`).join('')
  : `<small class="dim">${esc(t('No additional API connections saved.'))}</small>`;
function advancedHTML(advanced) {
  return Object.entries(advanced?.providers || {}).map(([name, provider]) =>
    `<details class="provider-panel" open><summary>${esc(t('{provider} settings', {provider: provider.label}))}</summary><div style="padding:10px 0">${Object.entries(provider.options).map(([key, spec]) => {
      const value = provider.values[key] ?? spec.default, id = `provider_${name}_${key}`;
      const data = `id="${esc(id)}"${spec.help ? ` data-tooltip="${esc(spec.help)}"` : ''} data-provider="${esc(name)}" data-provider-option="${esc(key)}"`;
      const input = spec.type === 'bool'
        ? `<label class="chk"><input type="checkbox" ${data} data-type="bool" ${value?'checked':''}> ${esc(spec.label)}</label>`
        : spec.type === 'number'
        ? `<label for="${esc(id)}">${esc(spec.label)}</label><input type="number" ${data} data-type="number" value="${esc(value)}" ${spec.minimum!=null?`min="${spec.minimum}"`:''} step="any">`
        : `<label for="${esc(id)}">${esc(spec.label)}</label><input type="url" ${data} data-type="url" value="${esc(value)}" spellcheck="false">`;
      return `<div style="margin-bottom:10px">${input}</div>`;
    }).join('')}</div></details>`).join('');
}
/** Advanced options to save, from the provider inputs ([{provider, option, type, value, checked}]). */
const advancedValues = (port, entries, httpsPort = 9443) => ({listen_port: Number(port), lan_https_port: Number(httpsPort), providers: entries.reduce((acc, e) => ({...acc,
  [e.provider]: {...acc[e.provider], [e.option]: e.type === 'bool' ? e.checked : e.type === 'number' ? (e.value === '' ? null : Number(e.value)) : e.value}}), {})});
/** Check the "Add prompt to catalog" box: {text, kind} to add, or {error}. */
function newPrompt(allPrompts, text, kind) {
  if (!text.trim()) return {error: t('Paste a prompt first.')};
  if (allPrompts.some(p => (p.kind || 'image') === kind && p.text.trim() === text.trim()))
    return {error: kind === '3d' ? t('This prompt is already in your saved 3D prompts.') : kind === 'video' ? t('This prompt is already in your saved video prompts.') : kind === 'audio' ? t('This prompt is already in your saved music prompts.') : t('This prompt is already in your saved image prompts.')};
  return {text: text.trim(), kind};
}
/** The "Max generations" box: {value} or {error}. */
const maxGenerations = raw => { const n = Number(raw); return Number.isSafeInteger(n) && n >= 1 ? {value: n} : {error: t('Enter a positive whole number.')}; };

// ---- saved prompts ----
const promptKind = m => m?.kind || 'image';
// the list holds every saved prompt; the menu shows only those for the selected kind of model (image or video)
const promptsOfKind = (all, kind) => all.filter(p => (p.kind || 'image') === kind);
// Image remixes skip prompts used only with reference images (the server marks the rest t2i).
// Remixes of either kind skip prompts that name a reference image: "@image 1", "@ image 2", "@image3".
const namesReferenceImage = text => /@\s*image\s*\d+/i.test(text);
const remixable = prompts => prompts.filter(p => p.t2i !== false && !namesReferenceImage(p.text)
  && p.text.trim().split(/\s+/).length >= 12);
/** The saved prompt a batch was generated from, matched by text and image/video kind. */
function savedPromptFor(models, all, b) {
  const t = (b.prompt || '').trim(), kind = promptKind(models[b.model]);
  return t ? all.find(p => (p.kind || 'image') === kind && p.text.trim() === t) || null : null;
}
/** A deleted prompt kept for Undo. */
const undoEntry = p => p ? {text: p.text, model: p.model, kind: p.kind || 'image'} : null;
// Remix styles in menu order. The server lists the ones it offers (/api/state remix_styles): Splice always, the
// natural language styles and dream styles (Metamorphosis to Fever dream) when spaCy is installed, Kindred when its
// model has word vectors.
const REMIX_STYLES = {
  splice: () => ({label: t('Splice'), title: t('Join two saved prompts where they share wording.')}),
  swap: () => ({label: t('Cast swap'), title: t("Keep one saved prompt and put another prompt's subject in place of its own.")}),
  crossover: () => ({label: t('Crossover'), title: t('Put the subjects of two saved prompts into one scene.')}),
  restage: () => ({label: t('Restage'), title: t("Move one saved prompt's subjects into another prompt's scene and style.")}),
  mutate: () => ({label: t('Mutate'), title: t("Give one saved prompt's subjects the descriptive words of another.")}),
  kindred: () => ({label: t('Kindred'), title: t('Replace one or two things in a saved prompt with related things from your other saved prompts.')}),
  metamorph: () => ({label: t('Metamorphosis'), title: t("Show one saved prompt's subject turning into a thing from another prompt.")}),
  chimera: () => ({label: t('Chimera'), title: t('Fuse a thing from one saved prompt with a thing from another into one hybrid.')}),
  fractal: () => ({label: t('Fractal'), title: t("Build one saved prompt's subject from countless tiny copies of a thing from another prompt.")}),
  portal: () => ({label: t('Portal'), title: t('Tear open a place or thing in one saved prompt to reveal a thing from another prompt.')}),
  kaleidoscope: () => ({label: t('Kaleidoscope'), title: t("Keep a saved prompt's subject and replace up to four of its other ideas, each with an idea from a different saved prompt.")}),
  fever: () => ({label: t('Fever dream'), title: t('Stack two or three remix styles on one saved prompt, drawing on several other prompts.')}),
  surprise: () => ({label: t('Surprise me'), title: t('Use a remix style chosen at random on each click.')}),
};
/** The remix style menu: [] when the server offers Splice only, so the page shows no menu. */
const remixStyles = server => {
  const offered = (server.remix_styles || []).filter(s => REMIX_STYLES[s]);
  return offered.length > 1 ? offered.map(value => ({value, ...REMIX_STYLES[value]()})) : [];
};
/** The style to use: the remembered one while the server still offers it, else Fever dream (Splice when the server offers only Splice). */
const remixStyle = (server, remembered) => {
  const offered = server.remix_styles || [];
  return offered.includes(remembered) ? remembered : offered.includes('fever') ? 'fever' : 'splice';
};
/** The note under the prompt box after a remix: the style when it is not Splice, and whether the box's prompt took part. */
function remixMessage(style, anchored) {
  const named = style && style !== 'splice' && REMIX_STYLES[style], v = named ? {style: REMIX_STYLES[style]().label} : {};
  if (anchored) return named ? t('{style}: remixed from this prompt and a saved prompt. Review and edit before generating.', v)
    : t('Remixed from this prompt and a saved prompt. Review and edit before generating.');
  return named ? t('{style}: remixed from saved prompts. Review and edit before generating.', v)
    : t('Remixed from two saved prompts. Review and edit before generating.');
}
/** The prompt box's text for the server when "Remix from this prompt" is on; the server ignores fewer than 12 words. */
const remixAnchor = (on, text) => on && text.trim() ? text : undefined;
/** True while the prompt box still holds the last remix, unedited, for the same kind of model. */
const remixShown = (remix, kind, text) => !!remix && remix.kind === kind && remix.prompt === text;
function promptsHeader(kind, prompts, style = 'splice') {
  const eligible = remixable(prompts).length, image = kind === 'image', audio = kind === 'audio', v = {n: prompts.length};
  const styled = style !== 'splice' && REMIX_STYLES[style] && REMIX_STYLES[style]().title;
  return {button: kind === '3d' ? t('Saved 3D prompts ({n}) ▾', v) : audio ? t('Saved music prompts ({n}) ▾', v) : image ? t('Saved image prompts ({n}) ▾', v) : t('Saved video prompts ({n}) ▾', v), remixDisabled: eligible < 2,
    remixTitle: eligible < 2 ? (kind === '3d' ? t('Save at least two 3D prompts with 12 words each to remix them.') : audio ? t('Save at least two music prompts with 12 words each to remix them.') : image ? t('Save at least two text-to-image prompts with 12 words each to remix them.') : t('Save at least two video prompts with 12 words each to remix them.'))
      : styled ? styled
      : image ? t('Create a new prompt by joining two saved text-to-image prompts at shared wording. Prompts used only with reference images are skipped.')
      : t('Create a new prompt by joining two saved prompts at shared wording.')};
}
const searchQuery = raw => raw.trim().replace(/\s+/g,' ').toLocaleLowerCase();
function promptRows(prompts, rawQuery, lastDeleted, kind) {
  const query = searchQuery(rawQuery), total = prompts.length;
  const matches = query ? prompts.filter(p => p.text.replace(/\s+/g,' ').toLocaleLowerCase().includes(query)) : prompts;
  const row = p => {
    const successes = p.successes || 0, rejections = p.rejections || 0, outcomes = successes + rejections;
    const rate = outcomes ? `${Math.round(100*successes/outcomes)}% (${successes}/${outcomes})` : '—';
    return `<div class="prow${rejections>0&&successes===0?' reject-only':''}" data-pid="${p.id}" data-tooltip="${esc(p.text.slice(0,600))}"><span dir="auto">${esc(searchExcerpt(p.text, query))}</span><small class="prompt-rate" data-tooltip="${esc(outcomes ? t('Success rate: {rate}', {rate}) : t('No recorded outcomes'))}">${rate}</small><button aria-label="${esc(t('Delete this saved prompt'))}" data-del="${p.id}" data-tooltip="${esc(t('Delete this saved prompt'))}">✕</button></div>`;
  };
  return {
    count: query ? tn(total, 'Showing {k} of {n} prompt', 'Showing {k} of {n} prompts', {k: matches.length}) : tn(total, '{n} prompt', '{n} prompts'),
    html: (lastDeleted ? `<div class="prow undo" data-undo="1"><span>${esc(t('↩ Undo delete: {text}', {text: one(lastDeleted.text)}))}</span></div>` : '')
      + (matches.length ? matches.map(row).join('') : `<div class="pempty">${esc(promptsEmptyText(query, kind))}</div>`),
  };
}
const promptsEmptyText = (query, kind) => query ? t('No matching prompts.') : kind === 'video'
  ? t('No saved video prompts yet. Tick “Save prompt when I generate” and they will be kept here for video models.')
  : kind === '3d' ? t('No saved 3D prompts yet. Tick “Save prompt when I generate” to keep them here.')
  : kind === 'audio' ? t('No saved music prompts yet. Tick “Save prompt when I generate” and they will be kept here for music models.')
  : t('No saved image prompts yet. Tick “Save prompt when I generate” and they will be kept here for image models.');
/** The viewer's search text as a literal pattern (no regular expressions): case is ignored and any run of white space
 *  matches any other, as the search does. Same as prompt_find_pattern in server.py. null for an empty search. */
function promptFindPattern(raw) {
  const words = String(raw || '').split(/\s+/).filter(Boolean);
  return words.length ? new RegExp(words.map(w => w.replace(/[.*+?^${}()|[\]\\\/]/g, '\\$&')).join('\\s+'), 'giu') : null;
}
/** Text as HTML with each match of pattern in a <mark>. */
function markMatches(text, pattern) {
  if (!pattern) return esc(text);
  let out = '', at = 0;
  for (const m of text.matchAll(pattern)) { if (!m[0]) continue; out += esc(text.slice(at, m.index)) + `<mark>${esc(m[0])}</mark>`; at = m.index + m[0].length; }
  return out + esc(text.slice(at));
}
/** The prompts a Replace changes: the ticked ones whose text the replacement alters. */
function promptReplaceIds(prompts, rawQuery, replace, ticked) {
  const pattern = promptFindPattern(rawQuery), want = new Set(ticked);
  if (!pattern) return [];
  return prompts.filter(p => want.has(p.id) && p.text.replace(pattern, () => replace).trim() !== p.text.trim()).map(p => p.id);
}
const replaceButtonText = n => tn(n, 'Replace in {n} prompt', 'Replace in {n} prompts');
/** Options → Saved prompts: every saved prompt of one kind, its whole text as written, each with Edit and Remove.
 *  The prompt being edited (editId) shows a text box holding draft. undo is the last removed prompt (Core.undoEntry).
 *  With a search, each match is marked and each matching prompt gets a Replace checkbox, ticked unless its id is in
 *  `unticked`; `ticked` lists the ticked ones. replaceUndo is the last Replace ({kind, changed}), offered as an Undo row. */
function promptViewerRows(prompts, rawQuery, kind, editId, draft, undo, unticked = [], replaceUndo = null) {
  const query = searchQuery(rawQuery), total = prompts.length, pattern = promptFindPattern(rawQuery), skip = new Set(unticked);
  const matches = query ? prompts.filter(p => p.id === editId || p.text.replace(/\s+/g,' ').toLocaleLowerCase().includes(query)) : prompts;
  const pick = p => query ? `<input type="checkbox" class="pvpick" data-pvpick="${esc(p.id)}"${skip.has(p.id) ? '' : ' checked'} aria-label="${esc(t('Replace in this prompt'))}">` : '';
  const row = p => p.id === editId
    ? `<div class="pvrow editing" data-vid="${esc(p.id)}"><textarea class="pvedit" dir="auto" spellcheck="false" aria-label="${esc(t('Prompt text'))}">${esc(draft ?? p.text)}</textarea>`
      + `<div class="pvacts"><button type="button" class="mini" data-pvsave="${esc(p.id)}">${esc(t('Save'))}</button><button type="button" class="mini" data-pvcancel="1">${esc(t('Cancel'))}</button></div></div>`
    : `<div class="pvrow" data-vid="${esc(p.id)}">${pick(p)}<div class="pvtext" dir="auto">${markMatches(p.text, query ? pattern : null)}</div>`
      + `<div class="pvacts"><button type="button" class="mini" data-pvedit="${esc(p.id)}">${esc(t('Edit'))}</button><button type="button" class="mini pvdel" data-pvdel="${esc(p.id)}">${esc(t('Remove'))}</button></div></div>`;
  const undoReplace = replaceUndo && replaceUndo.kind === kind && replaceUndo.changed.length
    ? `<div class="pvrow undo"><button type="button" class="linkish" data-pvundoreplace="1">${esc(tn(replaceUndo.changed.length, '↩ Undo replace in {n} prompt', '↩ Undo replace in {n} prompts'))}</button></div>` : '';
  return {
    count: query ? tn(total, 'Showing {k} of {n} prompt', 'Showing {k} of {n} prompts', {k: matches.length}) : tn(total, '{n} prompt', '{n} prompts'),
    ticked: query ? matches.filter(p => p.id !== editId && !skip.has(p.id)).map(p => p.id) : [],
    matched: query ? matches.filter(p => p.id !== editId).map(p => p.id) : [],
    html: undoReplace + (undo && undo.kind === kind ? `<div class="pvrow undo"><button type="button" class="linkish" data-pvundo="1" dir="auto">${esc(t('↩ Undo delete: {text}', {text: one(undo.text)}))}</button></div>` : '')
      + (matches.length ? matches.map(row).join('') : `<div class="pempty">${esc(promptsEmptyText(query, kind))}</div>`),
  };
}

// ---- results ----
const finished = j => ['done','failed'].includes(j.status);
const failedIds = batches => batches.flatMap(b => b.jobs.filter(j => j.status === 'failed').map(j => j.id));
/** Jobs that finished since the previous poll. */
const settled = (previous, batches) => {
  const before = new Map(previous.flatMap(x => x.jobs.map(j => [j.id, j.status])));
  return batches.some(x => x.jobs.some(j => finished(j) && before.has(j.id) && !finished({status: before.get(j.id)})));
};
const busy = batches => batches.some(x => x.jobs.some(j => !finished(j)));
/** The results pane: counts and the batches to show (hidden failures with files stay as saved-only).
 *  `batches` may be only the search or filter matches, so the hidden list is never trimmed to them:
 *  a failure hidden by Clear failed stays hidden when it comes back after the search. */
function resultsView(batches, hiddenFailed) {
  const failed = new Set(failedIds(batches)), hiddenSet = new Set(hiddenFailed);
  return {
    failedCount: [...failed].filter(id => !hiddenSet.has(id)).length,
    active: batches.reduce((n, b) => n + b.jobs.filter(j => !finished(j)).length, 0),
    visible: batches.map(b => ({...b, jobs: b.jobs.filter(j => j.status !== 'failed' || !hiddenSet.has(j.id) || j.files.length)
      .map(j => j.status === 'failed' && hiddenSet.has(j.id) ? {...j, status: 'saved-only'} : j)})).filter(b => b.jobs.length),
  };
}
/** The batches whose prompt holds every typed word, in any order and case; an empty search keeps them all. */
/** The saved prompt row the arrow keys move to from row `cur` (-1: none, the search box) among `count` rows; null for any other key.
 *  Up from the first row goes back to none, and the ends hold. */
function promptRowStep(key, cur, count) {
  if (!count || (key !== 'ArrowDown' && key !== 'ArrowUp')) return null;
  if (key === 'ArrowDown') return Math.min(count - 1, cur + 1);
  return cur < 0 ? count - 1 : cur - 1;
}
function searchBatches(batches, query) {
  const words = String(query || '').toLocaleLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return batches;
  return batches.filter(b => { const p = String(b.prompt || '').toLocaleLowerCase(); return words.every(w => p.includes(w)); });
}
// ---- results filters in the title bar: they combine with the prompt-word search ----
/** No filter set: every result shows. `models` and `providers` are lists (any of them matches); an empty list keeps all. */
const NO_FILTERS = Object.freeze({models: [], type: '', providers: [], date: '', from: '', to: '', aspects: [], shape: '', resolutions: [], refs: '', fave: '', prompt: ''});
/** A prompt with its runs of white space made single and its ends trimmed, to compare two prompts (the Same prompt filter). Same as prompt_key in server.py. */
const promptKey = s => String(s || '').trim().split(/\s+/).join(' ');
/** The filters the results show with: the set filters, with a saved prompt row the user hovers or arrows to (`peek`) in place of the Same prompt filter. */
const filtersWithPeek = (f, peek) => peek ? {...f, prompt: peek} : f;
/** 'landscape', 'portrait' or 'square' for a 'W:H' aspect ratio; '' without one (Auto, or no aspect). Same as aspect_shape in server.py. */
function shapeOf(aspect) {
  const m = /^(\d+(?:\.\d+)?):(\d+(?:\.\d+)?)$/.exec(aspect || '');
  if (!m || !+m[2]) return '';
  return +m[1] > +m[2] ? 'landscape' : +m[1] < +m[2] ? 'portrait' : 'square';
}
const batchKind = (models, b) => models[b.model]?.kind || b.kind
  || ((b.jobs || []).some(j => (j.files || []).some(isModelFile)) ? '3d'
  : (b.jobs || []).some(j => (j.files || []).some(isVidFile)) ? 'video'
  : (b.jobs || []).some(j => (j.files || []).some(isAudFile)) ? 'audio' : 'image');
const dayOf = s => { const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s || ''); return m ? new Date(+m[1], m[2] - 1, +m[3]) : null; };
/** The [start, end) of a date filter in seconds, for `now` (a Date); null keeps every date. Weeks start on Monday. */
function dateSpan(f, now) {
  const day = new Date(now.getFullYear(), now.getMonth(), now.getDate()), s = d => d.getTime() / 1000;
  if (f.date === 'today') return [s(day), Infinity];
  if (f.date === 'week') return [s(new Date(day.getFullYear(), day.getMonth(), day.getDate() - (day.getDay() + 6) % 7)), Infinity];
  if (f.date === 'month') return [s(new Date(day.getFullYear(), day.getMonth(), 1)), Infinity];
  if (f.date === 'range') {
    const from = dayOf(f.from), to = dayOf(f.to);
    if (!from && !to) return null;
    return [from ? s(from) : -Infinity, to ? s(new Date(to.getFullYear(), to.getMonth(), to.getDate() + 1)) : Infinity];
  }
  return null;
}
/** How many filters are set (a date range with neither day filled in counts as unset). */
const filtersActive = f => [f.models?.length, f.type, f.providers?.length, f.date && (f.date !== 'range' || f.from || f.to),
  f.aspects?.length, f.shape, f.resolutions?.length, f.refs, f.fave, f.prompt].filter(Boolean).length;
/** A batch with only its fave images (the jobs that hold none are left out). */
const faveJobs = b => ({...b, jobs: (b.jobs || []).map(j => ({...j, files: (j.files || []).filter(f => isFave(j, f))})).filter(j => j.files.length)});
/** The batches every set filter keeps. The Faves filter keeps the batches with a fave, each showing only its faves. */
function filterBatches(batches, f, models, now = new Date()) {
  if (!filtersActive(f)) return batches;
  const span = dateSpan(f, now), ms = new Set(f.models || []), ps = new Set(f.providers || []);
  const as = new Set(f.aspects || []), rs = new Set(f.resolutions || []), pk = f.prompt ? promptKey(f.prompt) : '';
  return batches.filter(b => (!ms.size || ms.has(b.model)) && (!pk || promptKey(b.prompt) === pk)
    && (!f.type || batchKind(models, b) === f.type)
    && (!ps.size || ps.has(models[b.model]?.provider || ''))
    && (!as.size || as.has(b.aspect)) && (!f.shape || shapeOf(b.aspect) === f.shape)
    && (!rs.size || rs.has(b.resolution)) && (!f.refs || (b.refs > 0) === (f.refs === 'with'))
    && (!span || (b.created >= span[0] && b.created < span[1])))
    .map(b => f.fave ? faveJobs(b) : b).filter(b => !f.fave || b.jobs.length);
}
/** The /api/batches query for the search words, filters and results page ('' when none is set), so the server searches
 *  the whole history before it picks the page; the dates go as seconds, worked out in the browser's own time zone.
 *  Page 0, the newest, is left out. */
function batchQuery(f, search, now = new Date(), page = 0) {
  const q = new URLSearchParams(), words = String(search || '').trim(), span = filtersActive(f) ? dateSpan(f, now) : null;
  if (words) q.set('q', words);
  if (filtersActive(f)) {
    for (const m of f.models || []) q.append('model', m);
    for (const p of f.providers || []) q.append('provider', p);
    if (f.type) q.set('type', f.type);
    for (const a of f.aspects || []) q.append('aspect', a);
    if (f.shape) q.set('shape', f.shape);
    for (const r of f.resolutions || []) q.append('resolution', r);
    if (f.refs) q.set('refs', f.refs);
    if (f.fave) q.set('fave', f.fave);
    if (f.prompt) q.set('prompt', promptKey(f.prompt));
  }
  if (span && isFinite(span[0])) q.set('after', String(span[0]));
  if (span && isFinite(span[1])) q.set('before', String(span[1]));
  if (page > 0) q.set('page', String(page));
  const s = q.toString();
  return s ? '?' + s : '';
}
/** Resolutions in size order (1k, 1.5k, 2k, 4k; 360p, 720p, 1080p), any other name after them. */
function resolutionOrder(a, b) {
  const key = r => { const m = /^(\d+(?:\.\d+)?)(k|p)$/i.exec(r); return m ? [m[2].toLowerCase() === 'k' ? 0 : 1, +m[1]] : [2, 0]; };
  const x = key(a), y = key(b);
  return x[0] - y[0] || x[1] - y[1] || a.localeCompare(b);
}
/** The filter lists: the models the history (`historyModels`, from the server) and the results hold (a label two providers share is marked with the provider),
 *  every provider, and the aspect ratios (widest first) and resolutions the history (`server.history_looks`) and the results hold. */
function filterChoices(server, batches, historyModels = []) {
  const models = server.models || {}, seen = new Map();
  for (const k of [...historyModels, ...batches.map(b => b.model)]) if (!seen.has(k)) seen.set(k, models[k]);
  const label = (k, m) => m?.label || k, byLabel = {};
  for (const [k, m] of seen) (byLabel[label(k, m)] ||= new Set()).add(m?.provider || '');
  const ms = [...seen].map(([k, m]) => ({id: k, label: label(k, m) + (byLabel[label(k, m)].size > 1 && m ? ` · ${providerName(server, m)}` : '')}))
    .sort((a, b) => a.label.localeCompare(b.label));
  // every provider module the server found (provider_labels), plus any provider a result names that is no longer there
  const ps = [...new Set([...Object.keys(server.provider_labels || {}), ...[...seen.values()].map(m => m?.provider || '')])].filter(Boolean)
    .map(p => ({id: p, label: providerName(server, {provider: p})})).sort((a, b) => a.label.localeCompare(b.label));
  const looks = server.history_looks || {};
  const aspects = [...new Set([...(looks.aspects || []), ...batches.map(b => b.aspect)])].filter(a => a && shapeOf(a))
    .sort((a, b) => aspectNumber(b) - aspectNumber(a) || a.localeCompare(b));
  const resolutions = [...new Set([...(looks.resolutions || []), ...batches.map(b => b.resolution)])].filter(Boolean).sort(resolutionOrder);
  return {models: ms, providers: ps, aspects, resolutions};
}
/** Which filter panel sections (data-rf-sec keys) hold a set filter. */
const filterSectionsSet = f => ({prompt: !!f.prompt, type: !!f.type, date: !!f.date, aspect: !!(f.shape || (f.aspects || []).length), resolution: !!(f.resolutions || []).length,
  refs: !!f.refs, fave: !!f.fave, model: !!(f.models || []).length, provider: !!(f.providers || []).length});
/** The filter panel under the funnel: a reset button at its top right (data-rf-clear, disabled while no filter is set), then the Same prompt filter (only while one is set), type, date, aspect ratio, resolution, reference images, faves, models and providers.
 * Each section is a <details>, closed by default, that opens and closes from its heading; `opened` lists the keys (data-rf-sec) of the sections the user opened.
 * The heading of a section that holds a set filter is lit (class "set"), so a closed section still shows it. */
function filtersHTML(choices, f, opened = []) {
  const radioIn = (name, cur) => (v, text) => `<label class="chk"><input type="radio" name="rf-${name}" value="${v}" ${cur === v ? 'checked' : ''}>${esc(text)}</label>`;
  const radio = radioIn('type', f.type), shape = radioIn('shape', f.shape || ''), refs = radioIn('refs', f.refs || ''), fave = radioIn('fave', f.fave || '');
  const box = (group, set, x, icon = '') => `<label class="chk"><input type="checkbox" data-rf="${group}" value="${esc(x.id)}" ${set.includes(x.id) ? 'checked' : ''}>${icon}${esc(x.label)}</label>`;
  const arIcon = a => { const s = aspectShape(a); return s ? `<i class="ar" aria-hidden="true"><i style="width:${s.w}px;height:${s.h}px"></i></i>` : ''; };
  const wrap = (group, xs, set, icon) => xs.length ? `<div class="rf-wrap">${xs.map(x => box(group, set, {id: x, label: x}, icon?.(x))).join('')}</div>` : '';
  const dates = [['', t('Any date')], ['today', t('Today')], ['week', t('This week')], ['month', t('This month')], ['range', t('Chosen days')]];
  const set = filterSectionsSet(f);
  const sec = (key, title, body, cls = '') => `<details class="rf-sec${cls}" data-rf-sec="${key}"${opened.includes(key) ? ' open' : ''}><summary${set[key] ? ' class="set"' : ''}>${esc(title)}</summary><div class="rf-body">${body}</div></details>`;
  const list = (key, title, group, xs, set) => xs.length ? sec(key, title, `<div class="rf-list">${xs.map(x => box(group, set, x)).join('')}</div>`) : '';
  const same = f.prompt ? sec('prompt', t('Same prompt'), `<label class="chk"><input type="checkbox" data-rf="prompt" value="${esc(f.prompt)}" checked><span dir="auto">${esc(promptKey(f.prompt))}</span></label>`, ' rf-prompt') : '';
  const reset = `<button type="button" class="rf-reset" data-rf-clear data-tooltip="${esc(t('Clear filters'))}" aria-label="${esc(t('Clear filters'))}"${filtersActive(f) ? '' : ' disabled'}>`
    + '<svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 8a5 5 0 1 0 1.5-3.6"/><path d="M3 2.5v3h3"/></svg></button>';
  return reset + same + sec('type', t('Type'), `<div class="rf-row">${radio('', t('All'))}${radio('image', t('Images'))}${radio('video', t('Videos'))}${radio('audio', t('Music'))}${radio('3d', t('3D'))}</div>`)
    + sec('date', t('Date'), `<select data-rf="date" aria-label="${esc(t('Date'))}">${dates.map(([v, x]) => `<option value="${v}" ${f.date === v ? 'selected' : ''}>${esc(x)}</option>`).join('')}</select>`
      + `<div class="rf-row rf-range"${f.date === 'range' ? '' : ' hidden'}><input type="date" data-rf="from" value="${esc(f.from || '')}" aria-label="${esc(t('From'))}"><span class="dim">–</span><input type="date" data-rf="to" value="${esc(f.to || '')}" aria-label="${esc(t('To'))}"></div>`)
    + sec('aspect', t('Aspect ratio'), `<div class="rf-row">${shape('', t('All'))}${shape('landscape', t('Landscape'))}${shape('portrait', t('Portrait'))}${shape('square', t('Square'))}</div>`
      + wrap('aspects', choices.aspects || [], f.aspects || [], arIcon))
    + ((choices.resolutions || []).length ? sec('resolution', t('Resolution'), wrap('resolutions', choices.resolutions, f.resolutions || [])) : '')
    + sec('refs', t('Reference images'), `<div class="rf-row">${refs('', t('All'))}${refs('with', t('With'))}${refs('without', t('Without'))}</div>`)
    + sec('fave', t('Faves'), `<div class="rf-row">${fave('', t('All'))}${fave('only', t('Faves'))}</div>`)
    + list('model', t('Model'), 'models', choices.models, f.models || []) + list('provider', t('Provider'), 'providers', choices.providers, f.providers || []);
}
/** Ctrl+F (Cmd+F on a Mac), or "/" outside a text box, opens the results search; Ctrl+F inside it is left to the browser. */
function searchHotKey(e, inSearch, inTextBox) {
  if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && (e.key === 'f' || e.key === 'F')) return !inSearch;
  return e.key === '/' && !e.ctrlKey && !e.metaKey && !e.altKey && !inTextBox;
}
/** The arrival countdown on a running tile: `0:42` until the expected time, then counting up as `+0:08`. */
function countdownText(left) {
  const over = left < 0, n = over ? Math.floor(-left) : Math.ceil(left);
  const h = Math.floor(n / 3600), m = Math.floor(n % 3600 / 60), s = String(n % 60).padStart(2, '0');
  return (over ? '+' : '') + (h ? `${h}:${String(m).padStart(2, '0')}:${s}` : `${m}:${s}`);
}
/** The countdown element of a running job with a `due` time (epoch seconds), or '' without one; the page ticks it. */
function countdownHTML(job, now) {
  return job.status === 'running' && job.due != null
    ? `<small class="eta dim" data-due="${job.due}">${countdownText(job.due - now)}</small>` : '';
}
/** A job's status word on its tile. */
const jobStatus = s => ({preparing: t('preparing'), queued: t('queued'), submitting: t('submitting'), running: t('running'), downloading: t('downloading')})[s] || s;
const aspectNumber = aspect => { const m = /^(\d+):(\d+)$/.exec(aspect || ''); return m ? (+m[1] / +m[2]) : 1; };
/** Tiles split into even rows of at most 8: 12 → 6+6, 10 → 5+5, 14 → 7+7, 20 → 7+7+6. */
function tileRows(tiles) {
  const rows = Math.max(1, Math.ceil(tiles.length / 8)), per = Math.ceil(tiles.length / rows) || 1;
  return Array.from({length: rows}, (_, i) => tiles.slice(i * per, (i + 1) * per));
}
/** The output a dragged Export .txt is named after when dropped on a result: that result's file when it is one of the batch's outputs, else null. */
function exportDropFile(batches, batchId, file) {
  const b = (batches || []).find(x => x.id === batchId);
  return b && file && b.jobs.some(j => (j.files || []).includes(file)) ? file : null;
}
/** Compact saved generation settings for the model name's settings popup. Never fill gaps with current defaults. */
function batchSettings(models, b) {
  const m = models[b.model] || {}, d = b.settings || {}, parts = [];
  for (const [key, value] of Object.entries(d.options || {})) {
    if (key === 'enable_content_filter' || (b.model === 'gpt26' && key === 'complexity')
      || (b.model.startsWith('seedream5') && key === 'prompt_optimization_mode') || value == null || value === '') continue;
    const label = t((m.options || []).find(o => o.key === key)?.label || key);
    parts.push(typeof value === 'boolean' ? `${label} ${value ? '✓' : '✕'}`
      : typeof value === 'number' ? `${label} ${value}` : String(value));
  }
  if (b.resolution) parts.push(b.resolution);
  if (b.aspect) parts.push(b.aspect);
  if (d.duration != null && d.duration !== '') parts.push(`${d.duration}s`);
  if (d.seed != null && d.seed !== '' && d.seed !== -1) parts.push(`${t('Seed')} ${d.seed}`);
  return parts.join(' ');
}
/** One batch's header and tiles. when: its localized creation time; saved: the saved prompt it came from, or null;
 * faveMark: the mark Options sets for new faves. */
function batchHTML(models, b, when, saved, faveMark = ' +++', now = Date.now() / 1000) {
  const copyBtn = `<button class="act offline-ok" data-copy="${b.id}" data-tooltip="${esc(t('Copy prompt to clipboard'))}">${esc(t('⎘ Copy'))}</button>`;
  const tiles = b.jobs.flatMap(x => {
    const finish = x.draft_id ? `<button class="act" data-finish-draft="${esc(x.draft_id)}" data-batch="${esc(b.id)}" data-tooltip="${esc(t('Finish at 1080p'))}">${esc(t('Finish at 1080p'))}</button>` : '';
    const files = x.files.map(f => isModelFile(f)
      ? `<div class="tile model"><button class="model-open offline-ok" data-model-result="${encodeURIComponent(f)}" draggable="true" data-tooltip="${esc(t('Open in 3D viewer'))}"><svg width="64" height="64" viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="m32 5 24 14v27L32 60 8 46V19L32 5 32 32 8 19m24 13 24-13M32 32v28"/></svg><span>${esc(f.split(/[\\/]/).pop())}</span></button><div class="acts"><a class="act offline-ok" href="${fileURL(f)}" download>${esc(t('Download'))}</a>${copyBtn}</div></div>`
      : ((batchKind(models, b) === '3d' && !isVidFile(f) && !isResultImage(f) && !isAudFile(f)) || /\.zip$/i.test(f)) ? `<div class="tile"><a class="offline-ok" href="${fileURL(f)}" download>${esc(f.split(/[\\/]/).pop())}</a></div>`
      : isVidFile(f)
      ? `<div class="tile vid"><video src="${fileURL(f)}" data-result="${encodeURIComponent(f)}" draggable="true" controls preload="metadata" playsinline loop data-tooltip="${esc(t('Drag to an image reference slot for this frame, or to reference videos for the hosted video URL'))}" onloadedmetadata="this.parentNode.style.setProperty('--a',this.videoWidth/this.videoHeight)"></video>${revealButton(f)}${faveButton(x, f, faveMark)}<div class="acts">${finish}<button class="act" data-frame="1" data-tooltip="${esc(t('Use the frame you are paused on as a reference image. Scrub to the end to continue the shot from its last frame.'))}">${esc(t('⧉ Frame'))}</button>${copyBtn}</div></div>`
      : (isAudFile(f) || batchKind(models, b) === 'audio')
      ? `<div class="tile aud"><audio src="${fileURL(f)}" controls preload="metadata" data-tooltip="${esc(t('Play this song'))}"></audio>${revealButton(f)}${faveButton(x, f, faveMark)}<div class="acts">${copyBtn}</div></div>`
      : `<div class="tile"><img onload="this.parentNode.style.setProperty('--a',this.naturalWidth/this.naturalHeight)" loading="lazy" decoding="async" src="${fileURL(f)}" data-full="${encodeURIComponent(f)}" data-tooltip="${esc(t('Drag to a reference slot or click to view full size'))}" draggable="true">${revealButton(f)}${faveButton(x, f, faveMark)}<div class="acts"><button class="act" data-useref="${encodeURIComponent(f)}" data-tooltip="${esc(t('Use as reference image'))}">${esc(t('⧉ Ref'))}</button>${copyBtn}</div></div>`);
    if (x.status === 'done' || x.status === 'saved-only') return files;
    if (x.status === 'failed') return [...files, `<div class="tile bad"><div>${esc(outboundError(x.error)||t('failed'))}</div><button data-retry="${x.id}" data-tooltip="${esc(x.resumable?t('Continue the existing WaveSpeed request'):t('Submit a new WaveSpeed request'))}">${esc(x.resumable?t('Resume'):t('Retry'))}</button><div class="acts">${copyBtn}</div></div>`];
    return [`<div class="tile"><div><div class="spin"></div>${esc(jobStatus(x.status))}${countdownHTML(x, now)}</div></div>`];
  }).reverse();
  const accepted = b.accepted_generations || b.jobs.length;
  const count = models[b.model]?.sequential ? tn(accepted, '{n} img', '{n} imgs') : tn(accepted, '{n} gen', '{n} gens');
  return `<div class="batch"><div class="bh"><b${batchSettings(models, b) ? ` class="model-wrap" tabindex="0" aria-describedby="settings-${esc(b.id)}"` : ''}>${esc(models[b.model]?.label||b.model)}${batchSettings(models, b) ? `<span id="settings-${esc(b.id)}" class="prompt-popover" role="tooltip">${esc(batchSettings(models, b))}</span>` : ''}</b><span class="dim">${when}</span><span class="dim">${esc(count)}</span><span class="prompt-wrap"><span class="p" dir="auto" tabindex="0" aria-describedby="prompt-${esc(b.id)}">${tagHTML(b.prompt)}</span><span id="prompt-${esc(b.id)}" class="prompt-popover" dir="auto" role="tooltip">${tagHTML(b.prompt)}</span></span>${b.jobs.some(x=>x.files.length)?`<span class="mini" role="button" tabindex="0" draggable="true" data-export="${b.id}" data-tooltip="${esc(t("Save a .txt with the model, settings and prompt next to this batch's first output. Drop it on one of the batch's results to name it after that result."))}">${esc(t('⤓ Export .txt'))}</span>`:''}${saved?`<button class="mini" data-unsave="${esc(saved.id)}" data-tooltip="${esc(t('Remove this prompt from your saved prompts. Undo is in the saved prompts list.'))}">${esc(t('✕ Remove prompt'))}</button>`:''}<button class="mini" data-draft="${b.id}" data-tooltip="${esc(t("Load this generation's prompt, model, settings and references back into the panel"))}">${esc(t('↺ Reopen settings'))}</button></div><div class="grid-rows" style="--a:${aspectNumber(b.aspect)}">${tileRows(tiles).map(r => `<div class="grid one">${r.join('')}</div>`).join('')}</div></div>`;
}
/** Where the full-prompt popover goes, given the pane, the prompt's box, the popover height and the window height. */
// ---- full-screen result viewer ----
// the result `dir` steps (-1, +1) from index i of count, held at the first and last
function viewerIndex(i, count, dir) { return Math.max(0, Math.min(count - 1, i + dir)); }
// Leaving the viewer: the pane's new scrollTop that puts the last viewed result where the first clicked one sat
// (originTop, viewport y), kept inside the pane's visible band [viewTop, viewTop+viewHeight]; targetTop is its y now.
function viewerReturnScroll(scrollTop, originTop, targetTop, targetHeight, viewTop, viewHeight) {
  const y = Math.max(viewTop, Math.min(originTop, viewTop + viewHeight - targetHeight));
  return Math.max(0, scrollTop + targetTop - y);
}
// + and - zoom by a quarter per press, from fitted to the screen (1) up to 8 times that; from a zoom outside
// that range (100% of a small or very large image) they move by the same quarter without jumping into it
const VIEWER_ZOOM_MAX = 8;
function viewerZoom(zoom, dir) {
  const z = dir > 0 ? zoom * 1.25 : zoom / 1.25;
  return Math.min(Math.max(VIEWER_ZOOM_MAX, zoom), Math.max(Math.min(1, zoom), Math.round(z * 1000) / 1000));
}
// a zoomed image is moved by dragging; it stops where its edge meets the screen's
function viewerPan(pan, size, zoom, view) {
  const clamp = (p, s, v) => { const lim = Math.max(0, (s * zoom - v) / 2); return Math.max(-lim, Math.min(lim, p)); };
  return {x: clamp(pan.x, size.w, view.w), y: clamp(pan.y, size.h, view.h)};
}
// Up and Down arrows pan a zoomed image an eighth of the screen height per press, like scrolling: Up shows the
// part above (the image moves down), Down the part below; viewerApply clamps it where the image's edge meets the screen's
function viewerArrowPan(pan, dir, view) {
  return {x: pan.x, y: pan.y + dir * view.h / 8};
}
// wheel deltas add up until one notch's worth moves one result: {step: -1|0|1, acc}
const WHEEL_NOTCH = 40;
function viewerWheel(acc, deltaY, deltaMode) {
  const sum = acc + deltaY * (deltaMode === 1 ? WHEEL_NOTCH : deltaMode === 2 ? 800 : 1);
  return Math.abs(sum) >= WHEEL_NOTCH ? {step: Math.sign(sum), acc: 0} : {step: 0, acc: sum};
}
// Home and End jump the results pane to its top or bottom; null means the key is not one of them. A pane that
// already fits has no bottom, so End stays at 0.
function homeEndScroll(key, scrollHeight, clientHeight) {
  return key === 'Home' ? 0 : key === 'End' ? Math.max(0, scrollHeight - clientHeight) : null;
}
// PageUp and PageDown turn the results page like the Newer and Older buttons; null leaves the key to native
// scrolling where no page follows in that direction
function pageKeyStep(key, newer, older) {
  return key === 'PageUp' && newer ? -1 : key === 'PageDown' && older ? 1 : null;
}

function promptPopoverPlace(pane, rect, popHeight, innerHeight) {
  const below = Math.min(pane.bottom, innerHeight) - rect.bottom, above = rect.top - Math.max(pane.top, 0);
  const showAbove = below < Math.min(popHeight, innerHeight*.6) && above > below;
  return {width: `${Math.min(600, pane.width-32)}px`, right: `${rect.right-pane.right+16}px`,
    top: showAbove ? 'auto' : '100%', bottom: showAbove ? '100%' : 'auto',
    maxHeight: `${Math.max(0, Math.min(innerHeight*.6, (showAbove ? above : below)-8))}px`};
}
/** The panel's current settings as the model's saved defaults: everything but the prompt and reference images
 *  (the /api/model-defaults values; draftValues reads them back like a reopened batch). */
function defaultsFromForm(m, form, aspect, aspectOrder = []) {
  const video = isV(m);
  return {
    ...(video ? {ref_mode: form.rmode, duration: form.dur} : isAudio(m) ? {duration: form.dur} : {}),
    aspect, ...(aspectOrder.length ? {aspect_order: [...aspectOrder]} : {}), resolution: form.res, format: m.formats.length ? form.fmt : null,
    options: optionValues(m, form.opts), api_inputs: form.apiInputs,
    ...(m.negative ? {negative: form.neg} : {}), ...(m.seed ? {seed: form.seed} : {}),
    count: form.count,
  };
}
/** The panel values a reopened batch or a model's saved defaults put back
 *  ({aspect?, resolution?, format?, options, apiInputs, negative?, seed, count, prompt}). */
function draftValues(m, d, aspects, countOptions) {
  const draftCount = Math.max(1, +d.count || 1);
  return {
    aspect: d.aspect && aspects.includes(d.aspect) ? d.aspect : null,
    aspectOrder: Array.isArray(d.aspect_order) ? d.aspect_order.filter(a => typeof a === 'string') : null,
    resolution: d.resolution && m.resolutions.includes(d.resolution) ? d.resolution : null,
    format: d.format && m.formats.includes(d.format) ? d.format : null,
    options: m.options.flatMap(o => { const v = (d.options || {})[o.key]; return v === undefined ? [] : [{key: o.key, bool: o.type === 'bool', value: o.type === 'bool' ? !!v : v}]; }),
    apiInputs: Object.fromEntries(Object.entries(d.api_inputs || {}).map(([k, v]) =>
      [k, m.media_clip_range && k === 'videos' && Array.isArray(v) ? v.join('\n') : typeof v === 'object' ? JSON.stringify(v) : String(v)])),
    negative: typeof d.negative === 'string' ? d.negative : null,
    seed: d.seed === null || d.seed === undefined || d.seed === -1 ? '' : d.seed,
    extraCount: !m.sequential && draftCount > countOptions ? String(draftCount) : null,
    count: String(m.sequential ? Math.min(draftCount, m.max_count) : draftCount),
    prompt: d.prompt,
  };
}

/** Options → Network access, from GET /api/network: what to show, in order.
    windows: the setup step WSL still needs ({text, button}) or null; ready: the address and code can be used. */
function networkView(net) {
  if (!net || !net.on) return {on: false, windows: null, ready: false, note: '', devices: []};
  const w = net.windows;
  let windows = null;
  if (w && w.mode === 'native' && !w.firewall)
    windows = {text: t('Set up Windows opens the HTTPS port on private networks. Windows asks you to approve it.'), button: true};
  else if (w && w.mode === 'mirrored' && !w.firewall)
    windows = {text: t('Windows has to let other devices reach WSL. Set up Windows adds a firewall rule for this port. Windows asks you to approve it.'), button: true};
  else if (w && w.stale)
    windows = {text: t('WSL has a new address since it restarted. Set up Windows points the port forward at the new address. Windows asks you to approve it.'), button: true};
  else if (w && !(w.forward && w.firewall))
    windows = {text: t('Windows has to pass connections from other devices on to WSL. Set up Windows adds a port forward and a firewall rule for this port. Windows asks you to approve it.'), button: true};
  const note = net.error ? networkError(net.error)
    : w && w.public ? t('Windows treats this network as public, and the firewall rule covers private networks. Set this network to private in Windows Settings → Network & internet.')
    : !windows && !net.url ? t('This computer is not connected to a network.') : '';
  return {on: true, windows, ready: !!net.url, note,
    devices: (net.devices || []).map(d => ({id: d.id, name: d.name,
      paired: t('paired {date}', {date: new Date(d.paired * 1000).toLocaleDateString(lang.locale, {year: 'numeric', month: 'short', day: 'numeric'})})}))};
}
function devicesHTML(devices) {
  return devices.map(d => `<div class="landevice"><span>${esc(d.name)} <small class="dim">${esc(d.paired)}</small></span><button type="button" data-remove-device="${esc(d.id)}">${esc(t('Remove'))}</button></div>`).join('');
}

// ---- developer mode ----
/** Elements that show prompt text: notes and debug info never carry their text. */
const DEV_PRIVATE = '#promptwrap,#prompthl,#prompt,#neg,#plist,#prows,#pvlist,#pvsearch,#addprompttext,#apiinputs,.prompt-wrap,.prompt-popover,.rf-prompt';
/** A CSS path from the nearest ancestor with an id down to the element. chain: [{tag, id, nth, of}] from the element up. */
function devCssPath(chain) {
  const parts = [];
  for (const c of chain) {
    if (c.id) { parts.unshift('#' + c.id); break; }
    parts.unshift(c.tag.toLowerCase() + (c.of > 1 ? `:nth-of-type(${c.nth})` : ''));
  }
  return parts.join(' > ');
}
/** The page state a note or the debug info names: model, video mode and the open dialog or menu. */
function devPage(server, form, open) {
  const m = server.models[form.model];
  return {model: form.model + (m ? ` (${m.label}, ${providerName(server, m)})` : ''),
    mode: m && isV(m) && m.modes ? form.rmode : '', open, language: languageCode()};
}
/** Debug info to paste to an agent: version, browser, settings and recent page errors. Never prompt text.
    info: {version, userAgent, viewport, offline, local, open, currency, refs, aspects, errors}. */
function debugInfoText(server, form, info) {
  const m = server.models[form.model] || {};
  const filled = (info.refs || []).filter(r => r && (r.url || r.file || r.data));
  const keys = (server.providers || []).map(p => `${p.label} ${p.key}`).join(', ');
  const opts = Object.entries(form.opts || {}).map(([k, o]) => `${k}=${o.checked !== undefined && o.value === 'on' ? o.checked : o.value}`);
  const lines = [
    `Mondocraft ${info.version || '(version unknown)'}`,
    `Browser: ${info.userAgent}`,
    `Viewport: ${info.viewport}; language ${languageCode()}; currency ${info.currency}`,
    `Server: ${info.offline ? 'not answering' : 'answering'}; this ${info.local ? 'computer' : 'device is paired over the network'}`,
    `API keys: ${keys || 'none'}`,
    `Model: ${devPage(server, form, '').model}${m.kind ? ' [' + m.kind + ']' : ''}`,
    ...(isV(m) && m.modes ? [`Mode: ${form.rmode}`] : []),
    `Aspect ratios: ${(info.aspects || []).join(', ') || '(none)'}; resolution ${form.res || '-'}; format ${form.fmt || '-'}` + ((isV(m) || isAudio(m)) ? `; duration ${form.dur || '-'}` : ''),
    `Generations: ${form.count}; seed ${form.seed || 'random'}; reference slots filled ${filled.length} of ${(info.refs || []).length}`,
    ...(opts.length ? [`Options: ${opts.join(', ')}`] : []),
    ...((form.apiInputList || []).length ? [`Additional inputs: ${form.apiInputList.map(e => e.name + (e.value ? ' (set)' : '')).join(', ')}`] : []),
    `Open: ${info.open || 'main panel'}`,
    ...((info.errors || []).length ? ['Recent page errors:', ...info.errors.map(e => '  ' + e)] : ['Recent page errors: none']),
  ];
  return lines.join('\n');
}

/** Transfer selection spans the entire catalog, including choices hidden by the search. Text stays as written.
 *  `all` is the list's select-all checkbox for the shown rows: 'all', 'some' (indeterminate) or 'none'. */
function transferPromptRows(prompts, rawQuery, selected = []) {
  const query = searchQuery(rawQuery), picked = new Set(selected);
  const matches = prompts.filter(p => !query || p.text.replace(/\s+/g, ' ').toLocaleLowerCase().includes(query));
  const shownPicked = matches.filter(p => picked.has(p.key)).length;
  return { keys: matches.map(p => p.key),
    all: !matches.length || !shownPicked ? 'none' : shownPicked === matches.length ? 'all' : 'some',
    count: tn(prompts.length, '{selected} selected · {n} prompt', '{selected} selected · {n} prompts', {selected: selected.length}),
    html: matches.map(p => `<label class="pvrow"><input type="checkbox" class="pvpick" data-transfer-key="${esc(p.key)}"${picked.has(p.key) ? ' checked' : ''} aria-label="${esc(t('Select this prompt'))}"><span class="pvtext" dir="auto">${esc(p.text)}</span><small class="dim">${esc(t(p.kind === 'video' ? 'Video prompts' : p.kind === '3d' ? '3D prompts' : p.kind === 'audio' ? 'Music prompts' : 'Image prompts'))}</small></label>`).join('')
      || `<div class="pvrow dim">${esc(t(prompts.length ? 'No matching prompts.' : 'No saved prompts.'))}</div>` };
}

/** The transfer dialog's two action buttons say what one click does: "Copy 3 prompts", "Move 3 prompts". */
function transferActionText(n) {
  return n ? { copy: tn(n, 'Copy {n} prompt', 'Copy {n} prompts'), move: tn(n, 'Move {n} prompt', 'Move {n} prompts') }
    : { copy: t('Copy'), move: t('Move') };
}

/** Options → Workspace: what the controls show for /api/state's workspaces ({active, list, download_dir}).
 *  The main workspace's own name "Main" is translated; a name the user gave is shown as written. The main
 *  workspace uses the program folder and the Download folder, so it has no folder fields and cannot be removed. */
function workspaceView(ws) {
  const list = (ws && ws.list) || [];
  const cur = list.find(x => x.id === ws.active) || list[0];
  if (!cur) return null;
  const name = x => x.main && x.name === 'Main' ? t('Main') : x.name;
  return { options: list.map(x => ({ id: x.id, name: name(x), selected: x.id === cur.id })), id: cur.id, name: name(cur),
    main: !!cur.main, folder: cur.main ? '' : cur.folder, saveDir: cur.save_dir || '', saveDefault: ws.download_dir || '',
    theme: cur.theme || '' };
}

// The colour theme to apply when the page shows workspace `ws.active` and this browser last showed `lastId`: the
// workspace's own theme after a switch, else '' (keep the browser's choice). A first visit (no lastId) keeps it too.
function workspaceThemeOnSwitch(ws, lastId) {
  const list = (ws && ws.list) || [];
  const cur = list.find(x => x.id === ws.active);
  return cur && lastId && lastId !== cur.id ? cur.theme || '' : '';
}

return deepFreeze({
  esc, deepFreeze, setAt, t, tn, archiveError, outboundError, networkError, apiError, setLanguage, locale, languageCode, matchLanguage, chosenLanguage, languageLocale, languageOptionsHTML, languageDir,
  USD, localeCurrency, chosenCurrency, fxOf, priceFx, money, countText, currencyOptionsHTML, currencyNote, frameTime, frameDuration, frameStepTime, one, searchExcerpt, fileURL, isVidFile, isAudFile, isModelFile, is3D, isAudio, isVideoInputFile, isImageFile,
  SOURCE_MODES, FOLLOWS_SOURCE, isV, maxRefs, slotPlan, catalogMode, catalogFields, availableRes, allowedDurations, clampDur,
  providerName, releasedText, modelInfo, pickerVisible, pickerLabel, modelPickerHTML, modelChecksHTML, discTag, providerFilterHTML, modelCountText, cheaperView,
  parseApiInputs, apiInputsHTML, droppedVideo, addVideoUrl,
  tagHTML, promptBackdropHTML, untaggedRefs,
  occupied, usedCount, firstFree, targetSlot, freeSlots, fitSlots, moveSlot, orderAspects, movedAspectOrder, retagPrompt, preview, slotLabel, slotPreviewHTML, slotsHTML, refCountText,
  draftRefs, refsPayload, refSnapshot, fillUploads,
  sourceHint, optionsHTML, optionShown, resolutionLabel, resolutionOptionsHTML, aspectShape, aspectChipsHTML, countView, panel,
  optionValues, quoteRequest, quoteButton, aspectQuoteButton, localPrice, generateRequest,
  creditsHTML, balanceText, balanceProvider,
  discHTML, discSyncView, modelUpdatesMsg, modelUpdatesHTML, modelUpdatesCopy, keyView, providerKeyState, providerKeysHTML, providerSavedText, connectionsHTML, advancedHTML, advancedValues, networkView, devicesHTML,
  newPrompt, maxGenerations, workspaceView, workspaceThemeOnSwitch,
  promptKind, promptsOfKind, remixable, remixStyles, remixStyle, remixMessage, remixAnchor, remixShown, savedPromptFor, undoEntry, promptsHeader, searchQuery, promptRows, promptViewerRows, transferPromptRows, transferActionText, promptFindPattern, markMatches, promptReplaceIds, replaceButtonText, promptRowStep,
  finished, failedIds, settled, busy, resultsView, searchBatches, NO_FILTERS, promptKey, filtersWithPeek, filtersActive, filterBatches, batchQuery, filterChoices, shapeOf, resolutionOrder, filterSectionsSet, filtersHTML, searchHotKey, jobStatus, countdownText, countdownHTML, aspectNumber, tileRows, exportDropFile, isFave, faveTip, resultJob, faveButton, revealButton, renamedVideoBox, batchSettings, batchHTML, promptPopoverPlace, defaultsFromForm, draftValues,
  viewerIndex, viewerReturnScroll, viewerZoom, viewerPan, viewerArrowPan, viewerWheel, homeEndScroll, pageKeyStep,
  DEV_PRIVATE, devCssPath, devPage, debugInfoText,
});
});
