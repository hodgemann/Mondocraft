#!/usr/bin/env node
/* Drive the Mondocraft page in headless Chrome to check UI behavior without submitting any generation.

Usage (from the project root):
    node tools/ui_check.js                 # model/mode checks
    node tools/ui_check.js --https        # real synthetic TLS/pairing/recovery (isolated copy only)
    node tools/ui_check.js --offline       # also stop and restart the server to check the offline dimming
    node tools/ui_check.js --only-viewer   # just the result viewer and full-screen Enter checks
    node tools/ui_check.js --only-transfer # just the workspace prompt transfer dialog
    node tools/ui_check.js --only-workspace-import # workspace import, including both folder pickers
    node tools/ui_check.js --only-models   # model controls, Options and release popups
    node tools/ui_check.js --only-themes   # colour themes, heading contrast and dimensions
    node tools/ui_check.js --only-3d       # just the small 3D regression check
                                           # which searches the results for "puppy" so the shot shows the search in use
    node tools/ui_check.js --3d-extended   # optional detailed editor checks, excluded from normal runs
    node tools/ui_check.js --shot DIR      # also save screenshots to DIR
    node tools/ui_check.js --dump FILE     # also write DOM snapshots of every model and video mode (with 0–2 reference
                                           # images), the results, saved prompts and Options to FILE as JSON; diff two
                                           # runs to check that a refactor left the page unchanged
    PORT=8799 node tools/ui_check.js       # port for the throwaway server (default 8799)

It starts its own server.py on PORT (your normal instance is left alone) and stops it at the end. It reads this
folder's config, and the server answers with the neutral Test workspace's prompts and history (workspaces/test)
instead of your own, so no check touches or depends on your data. It only reads the page: no Generate clicks, so
nothing is billed.
Needs a Playwright Chrome build in ~/.cache/ms-playwright and the playwright-core package (found in the npx
cache, or set PLAYWRIGHT_CORE=/path/to/playwright-core and CHROME=/path/to/chrome).
Prints JSON per model/mode and exits 1 on page errors or failed checks.

The pass/fail rules are pure functions (the *Failures functions); the browser, server and files are handled in main().
*/
// --only-api-urls checks Options custom API validation and mock saves alone.
'use strict';
const fs = require('fs');
const path = require('path');
const os = require('os');
const { spawn } = require('child_process');

const ROOT = path.resolve(__dirname, '..');

// [model, video mode or null]: each is selected in the page and its controls reported.
const CASES = [
  ['minimax-h3-image-highspeed', null], ['magi-2', 'text'], ['magi-2', 'frames'], ['magi-2', 'refs'],
  ...['ranking', 'podcast', 'interview', 'talking'].map(variant => ['copycat-' + variant, 'text']),
  ['ideogram46', null], ['fal-ideogram46', null], ['fal-ideogram46-edit', null], ['fal-kling4-long', null],
  ['mai-image27', null], ['mai-image27-flash', null], ['bria-rmbg3', null], ['video-merger', 'edit'],
  ['kling-image4-edit', null], ['kling-image4-set', null],
  ['seedream55', null], ['seedream55-layers', null], ['gpt2', null], ['gpt25', null], ['z-image-turbo', null],
  ['nano-banana3', null], ['nano-banana-pro-multi', null],
  ['venice-nano-banana-3', null], ['venice-gpt-image-2', null], ['venice-lustify-v8', null],
  ['venice-firered-image-edit', null], ['venice-kling-v4', 'text'], ['venice-kling-v4', 'frames'],
  ['seedance25', 'frames'], ['seedance25', 'refs'], ['seedance25', 'edit'], ['seedance25', 'extend'],
  ['seedance25', 'motion'], ['seedance25', 'avatar'], ['kling4', 'frames'], ['kling4', 'extend'],
  ['kling45', 'text'], ['kling45', 'frames'],
  ['fal-pixverse-v7', 'text'], ['fal-pixverse-v7', 'frames'], ['fal-pixverse-v7', 'refs'],
  ['kling3', 'motion'], ['wan3', 'refs'], ['vidu-q4', 'frames'], ['vidu-q4', 'refs'], ['vidu-q4', 'ref_edit'],
  ['seedance25-spicy', 'frames'], ['happywan-prime-spicy', 'frames'],
  ['bfl-flux31', null], ['bfl-flux3', null], ['bfl-flux2-pro', null], ['bfl-flux2-klein', null], ['bfl-kontext-pro', null],
  ['flux31', null], ['fal-flux31-fast', null],
  ...['', '-video', '-upsample', '-svg', '-segment', '-layers', '-perception'].map(x => ['fal-nano-banana3' + x, null]),
  ['bfl-flux3-video', 'frames'], ['bfl-flux3-video', 'extend'],
  ['bfl-flux31-video', 'frames'], ['bfl-flux31-video', 'refs'],
  ['flux31-video', 'frames'], ['flux31-video', 'refs'], ['flux31-video', 'edit'],
  ['fal-flux31-video', 'frames'], ['fal-flux31-video', 'refs'],
  ['muse-video2', 'frames'], ['muse-video2', 'refs'], ['muse-video2', 'edit'], ['muse-video2', 'extend'],
  ['seedance26', 'frames'], ['seedance26', 'refs'], ['seedance26', 'edit'], ['seedance26', 'extend'],
  ['seedance26', 'motion'], ['seedance26', 'avatar'],
  ['fal-seedance26', 'text'], ['fal-seedance26', 'frames'], ['fal-seedance26', 'refs'],
  ...['upscale', 'hdr', 'reframe', 'alpha-gen'].map(x => ['fal-ltx25-' + x, 'edit']),
  ['minimax-h3-image', null], ['fal-h3-image', null], ['fal-h3-image-highspeed', null],
  ['fal-seedream55', null], ['fal-seedream55-edit', null], ['fal-seedream55-layers', null],
  ['meshy-t2.5-text-to-3d', null], ['meshy-t2.5-image-to-3d', null],
  ['meshy-t2-text-to-3d', null], ['meshy-t2-image-to-3d', null],
  ['meshy-v7.5-text-to-3d', null], ['meshy-v7.5-image-to-3d', null], ['meshy-v7.5-multi-image-to-3d', null],
  ['meshy-relief', null], ['meshy-n1-retexture', null],
  ['tripo3d-v2.5-image-to-3d', null], ['tripo3d-v2.5-multiview-to-3d', null],
  ['tripo3d-h3.5-image-to-3d', null], ['tripo3d-h3.5-multiview-to-3d', null], ['tripo3d-h3.5-text-to-3d', null],
  ['bytedance-seed3d-3.0-image-to-3d', null], ['wavespeed-ai-idol-image-to-3d', null],
  ['wavespeed-ai-hunyuan-3d-v3.6-text-to-3d', null], ['wavespeed-ai-hunyuan-3d-v3.6-image-to-3d', null],
  ['fal-hunyuan3d-36', null], ['fal-seedream5-pro-us', null], ['fal-seedream5-pro-us-edit', null],
];

// ---- configuration and pure checks ----
const optionValue = (args, flag) => args.includes(flag) ? args[args.indexOf(flag) + 1] : null;
const parseArgs = (args, env) => {
  const port = +(env.PORT || 8799);
  return { https: args.includes('--https'), port, url: `http://127.0.0.1:${port}/`, offline: args.includes('--offline'), onlyModels: args.includes('--only-models'), onlyViewer: args.includes('--only-viewer'), onlyTransfer: args.includes('--only-transfer'), only3d: args.includes('--only-3d'), extended3d: args.includes('--3d-extended'),
    onlyWorkspaceImport: args.includes('--only-workspace-import'), onlyThemes: args.includes('--only-themes'), onlyApiUrls: args.includes('--only-api-urls'), shotDir: optionValue(args, '--shot'), dumpFile: optionValue(args, '--dump') };
};
const caseFailures = report => Object.entries(report).flatMap(([key, r]) =>
  typeof r === 'string' ? [`${key}: ${r}`] : r.modes && r.mode && !r.modes.includes(r.mode) ? [`${key}: mode not offered`] : []);
const ltxFailures = report => Object.entries(report).filter(([key]) => key.startsWith('fal-ltx25-')).flatMap(([key, r]) => {
  if (typeof r === 'string') return [];
  const reframe = key.includes('reframe'), resolution = reframe || key.includes('upscale');
  return [
    ...(r.prompt || r.duration || r.max_images || r.aspect || r.format ? [key + ': unexpected generation controls'] : []),
    ...(r.resolution !== resolution ? [key + ': resolution visibility'] : []),
    ...(r.api_inputs.join() !== (reframe ? 'video,aspect_ratio,placement' : 'video') ? [key + ': source inputs'] : []),
    ...(!r.options.includes('enable_safety_checker') ? [key + ': safety checker missing'] : []),
  ];
});
const seedream55Failures = report => ['fal-seedream55', 'fal-seedream55-edit', 'fal-seedream55-layers'].flatMap(key => {
  const r = report[key]; if (!r || typeof r === 'string') return [];
  const layers = key.endsWith('layers'), edit = key.endsWith('edit');
  return [
    ...(r.max_images !== (layers ? 1 : edit ? 10 : 0) ? [key + ': reference slots'] : []),
    ...(!r.prompt || r.aspect === layers || !r.resolution || !r.format || r.duration || r.modes ? [key + ': input controls'] : []),
    ...(!sameSet(r.options, ['watermark', 'enable_safety_checker', ...(layers ? ['max_images', 'enable_text_recognition'] : ['background'])]) ? [key + ': settings'] : []),
  ];
});
const MESHY_V75_TEXT = ['add_low_poly', 'animation_action_id', 'auto_size', 'enable_animation', 'enable_pbr',
  'enable_rigging', 'geometry_resolution', 'low_poly_detail', 'mode', 'pose_mode', 'rigging_height_meters',
  'should_remesh', 'target_polycount', 'texture_prompt', 'texture_resolution', 'topology'];
const MESHY_V75_IMAGE = ['add_low_poly', 'animation_action_id', 'auto_size', 'enable_animation', 'enable_pbr',
  'enable_rigging', 'geometry_resolution', 'image_enhancement', 'low_poly_detail', 'pose_mode',
  'rigging_height_meters', 'should_remesh', 'should_texture', 'target_polycount', 'texture_image',
  'texture_prompt', 'texture_resolution', 'topology'];
const meshyFailures = report => Object.entries(report).filter(([k]) => k.startsWith('meshy-')).flatMap(([key, r]) => {
  if (typeof r === 'string') return [];
  const n1 = key === 'meshy-n1-retexture';
  const multi = key === 'meshy-v7.5-multi-image-to-3d';
  const v75 = key === 'meshy-v7.5-text-to-3d' ? MESHY_V75_TEXT
    : key === 'meshy-v7.5-image-to-3d' || multi ? MESHY_V75_IMAGE : null;
  return [
    ...(r.duration || r.modes || r.options.includes('enable_content_filter') ? [key + ': image/video controls on a 3D model'] : []),
    ...(r.max_images !== (n1 || multi ? 4 : 1) ? [key + ': wrong reference count'] : []),
    ...(r.api_inputs.join() !== (n1 ? 'model' : '') ? [key + ': wrong source inputs'] : []),
    ...(!r.hint.includes('3D files') ? [key + ': wrong generation hint'] : []),
    ...(r.prompt !== key.endsWith('text-to-3d') || r.aspect || r.resolution || r.format ? [key + ': prompt/aspect/resolution/format visibility'] : []),
    ...(v75 && !sameSet(r.options, v75) ? [key + ': settings ' + r.options.join()] : []),
    ...(multi && JSON.stringify(r.slot_labels) !== JSON.stringify(['Front view', 'View 2', 'View 3'])
      ? [key + ': view slot labels ' + JSON.stringify(r.slot_labels)] : []),
  ];
});
// The WaveSpeed/fal 3D additions: every API option is offered, the view slots carry their named labels, and the
// text-to-3d model is the only one with a prompt. slots checks the first three named-view labels where present.
const TRIPO_OPTS = ['auto_size', 'delight', 'enable_image_autofix', 'export_uv', 'face_limit', 'generate_parts',
  'model_seed', 'orientation', 'pbr', 'quad', 'smart_low_poly', 'texture', 'texture_alignment', 'texture_quality',
  'texture_seed', 'texture_version'];
// Tripo H3.5 has no texture_version, quad or smart_low_poly fields and adds geometry_quality; its
// text-to-3d endpoint drops the image-only fields and adds image_seed and a negative prompt.
const H35_OPTS = ['auto_size', 'delight', 'enable_image_autofix', 'export_uv', 'face_limit', 'generate_parts',
  'geometry_quality', 'model_seed', 'orientation', 'pbr', 'texture', 'texture_alignment', 'texture_quality',
  'texture_seed'];
const NEW_3D = {
  'tripo3d-v2.5-image-to-3d': {refs: 1, prompt: false, options: TRIPO_OPTS},
  'tripo3d-v2.5-multiview-to-3d': {refs: 4, prompt: false, slots: ['Front view', 'Left view', 'Back view'], options: TRIPO_OPTS},
  'tripo3d-h3.5-image-to-3d': {refs: 1, prompt: false, options: H35_OPTS},
  'tripo3d-h3.5-multiview-to-3d': {refs: 4, prompt: false, slots: ['Front view', 'Left view', 'Back view'], options: H35_OPTS},
  'tripo3d-h3.5-text-to-3d': {refs: 0, prompt: true, options: ['auto_size', 'delight', 'export_uv', 'face_limit',
    'generate_parts', 'geometry_quality', 'image_seed', 'model_seed', 'pbr', 'texture', 'texture_quality',
    'texture_seed']},
  'bytedance-seed3d-3.0-image-to-3d': {refs: 6, prompt: false, slots: ['Front view', 'Back view', 'Left view'], options: ['file_format', 'geometry_quality', 'texture_resolution']},
  'wavespeed-ai-idol-image-to-3d': {refs: 1, prompt: false, options: ['num_gaussians', 'remove_background']},
  'wavespeed-ai-hunyuan-3d-v3.6-text-to-3d': {refs: 0, prompt: true, options: ['enable_pbr', 'face_count', 'face_strict_mode', 'generate_type', 'seamless_texture', 'style', 'texture_resolution']},
  'wavespeed-ai-hunyuan-3d-v3.6-image-to-3d': {refs: 8, prompt: false, slots: ['Front view', 'Back view', 'Left view'], options: ['ao_strength', 'bake_lighting', 'enable_pbr', 'face_count', 'face_strict_mode', 'generate_type', 'seamless_texture', 'texture_resolution']},
  'fal-hunyuan3d-36': {refs: 8, prompt: false, slots: ['Front view', 'Back view', 'Left view'], options: ['generate_type', 'face_count', 'face_strict_mode', 'enable_pbr', 'texture_resolution', 'texture_format', 'seamless_texture', 'bake_lighting', 'ao_strength']},
};
const new3dFailures = report => Object.entries(NEW_3D).flatMap(([key, e]) => {
  const r = report[key]; if (!r || typeof r === 'string') return [];
  return [
    ...(r.duration || r.modes || r.options.includes('enable_content_filter') ? [key + ': image/video controls on a 3D model'] : []),
    ...(r.max_images !== e.refs ? [key + ': reference slots'] : []),
    ...(r.api_inputs.join() !== '' ? [key + ': source inputs'] : []),
    ...(!r.hint.includes('3D files') ? [key + ': generation hint'] : []),
    ...(r.prompt !== e.prompt || r.aspect || r.resolution || r.format ? [key + ': prompt/aspect/resolution/format visibility'] : []),
    ...(!sameSet(r.options, e.options) ? [key + ': settings'] : []),
    ...(e.slots && JSON.stringify(r.slot_labels) !== JSON.stringify(e.slots) ? [key + ': view slot labels'] : []),
  ];
});
const seedreamUsFailures = report => ['fal-seedream5-pro-us', 'fal-seedream5-pro-us-edit'].flatMap(key => {
  const r = report[key]; if (!r || typeof r === 'string') return [];
  const edit = key.endsWith('edit');
  return [
    ...(r.max_images !== (edit ? 10 : 0) ? [key + ': reference slots'] : []),
    ...(!r.prompt || !r.aspect || !r.resolution || !r.format || r.duration || r.modes ? [key + ': input controls'] : []),
    ...(!sameSet(r.options, ['watermark', 'enable_safety_checker', 'enhance_prompt_mode', ...(edit ? ['background'] : [])]) ? [key + ': settings'] : []),
  ];
});
// The NSFW group carries the provider's name (WaveSpeed: Spicy) and disappears for a catalog without such models.
const groupFailures = g => [
  ...(g.name !== 'Spicy' || !g.withGroup.options.includes('Spicy') ? ['Spicy group missing from Options'] : []),
  ...([...g.without.picker, ...g.without.options].includes('Spicy') ? ['Spicy group shown without NSFW models'] : []),
];
// Options picker: 💰 marks the cheaper provider of a shared model; hovering names the provider and release date.
const sameSet = (a, b) => JSON.stringify([...a].sort()) === JSON.stringify([...b].sort());
const pickerFailures = p => [
  ...(!sameSet(p.bags, p.expected) || !p.bags.length ? ['money bags do not match the server'] : []),
  ...(!/^Black Forest Labs · Released November 25, 2025$/.test(p.bflTitle) ? ['FLUX 2 Pro hover text: ' + p.bflTitle] : []),
  ...(p.wsTitle !== 'WaveSpeed · Released April 21, 2026' ? ['GPT Image 2 hover text: ' + p.wsTitle] : []),
  ...Object.entries({
    'meshy-t2-text-to-3d': 'July 13, 2026', 'meshy-t2-image-to-3d': 'July 13, 2026',
    'meshy-t2.5-text-to-3d': 'October 15, 2026', 'meshy-t2.5-image-to-3d': 'October 15, 2026',
    'meshy-n1-retexture': 'October 30, 2026',
    'meshy-v7.5-text-to-3d': 'December 4, 2026', 'meshy-v7.5-image-to-3d': 'December 4, 2026',
    'meshy-v7.5-multi-image-to-3d': 'December 4, 2026',
    'seedream55': 'November 9, 2026',
    'seedream55-layers': 'November 9, 2026',
    'tripo3d-v2.5-image-to-3d': 'January 23, 2025', 'tripo3d-v2.5-multiview-to-3d': 'January 23, 2025',
    'tripo3d-h3.5-image-to-3d': 'November 25, 2026', 'tripo3d-h3.5-multiview-to-3d': 'November 25, 2026',
    'tripo3d-h3.5-text-to-3d': 'November 25, 2026',
    'wavespeed-ai-idol-image-to-3d': 'November 16, 2026',
    'wavespeed-ai-hunyuan-3d-v3.6-text-to-3d': 'November 27, 2026',
    'wavespeed-ai-hunyuan-3d-v3.6-image-to-3d': 'November 27, 2026',
    'flux31': 'December 3, 2026', 'flux31-video': 'December 9, 2026', 'nano-banana3': 'December 8, 2026',
    'pixverse-v7': 'December 15, 2026', 'ace-music-flash': 'December 11, 2026',
    'kling45': 'December 14, 2026', 'muse-video2': 'December 16, 2026', 'seedance26': 'December 18, 2026',
  }).flatMap(([key, date]) => p.releaseTitles[key] === 'WaveSpeed · Released ' + date
    ? [] : [key + ' hover text: ' + p.releaseTitles[key]]),
  // Seed3D 3.0 has no confirmed launch date, so its hover names the provider only, never an invented date.
  ...(p.releaseTitles['bytedance-seed3d-3.0-image-to-3d'] === 'WaveSpeed' ? [] :
    ['Seed3D hover text: ' + p.releaseTitles['bytedance-seed3d-3.0-image-to-3d']]),
  ...['upscale', 'hdr', 'reframe', 'alpha-gen'].flatMap(x =>
    p.releaseTitles['fal-ltx25-' + x] === 'fal · Released August 11, 2026' ? [] : ['LTX release tooltip: ' + x]),
  ...['fal-seedream55', 'fal-seedream55-edit', 'fal-seedream55-layers'].flatMap(key =>
    p.releaseTitles[key] === 'fal · Released November 9, 2026' ? [] : [key + ': release tooltip']),
  ...(p.releaseTitles['fal-hunyuan3d-36'] === 'fal · Released November 27, 2026' ? [] :
    ['fal Hunyuan 3D release tooltip: ' + p.releaseTitles['fal-hunyuan3d-36']]),
  ...['fal-seedream5-pro-us', 'fal-seedream5-pro-us-edit'].flatMap(key =>
    p.releaseTitles[key] === 'fal · Released July 8, 2026' ? [] : [key + ': release tooltip']),
  ...(p.releaseTitles['bfl-flux31'] === 'Black Forest Labs · Released December 3, 2026' ? [] :
    ['FLUX 3.1 release tooltip: ' + p.releaseTitles['bfl-flux31']]),
  ...(p.releaseTitles['fal-flux31-fast'] === 'fal · Released December 3, 2026' ? [] :
    ['fal FLUX 3.1 Fast release tooltip: ' + p.releaseTitles['fal-flux31-fast']]),
  ...(p.releaseTitles['fal-flux31-video'] === 'fal · Released December 9, 2026' ? [] :
    ['fal FLUX 3.1 Video release tooltip: ' + p.releaseTitles['fal-flux31-video']]),
  ...(p.releaseTitles['fal-kling45'] === 'fal · Released December 14, 2026' ? [] :
    ['fal Kling 4.5 release tooltip: ' + p.releaseTitles['fal-kling45']]),
  ...(p.releaseTitles['fal-pixverse-v7'] === 'fal · Released December 15, 2026' ? [] :
    ['fal PixVerse V7 release tooltip: ' + p.releaseTitles['fal-pixverse-v7']]),
  ...(p.releaseTitles['fal-seedance26'] === 'fal · Released December 18, 2026' ? [] :
    ['fal Seedance 2.6 release tooltip: ' + p.releaseTitles['fal-seedance26']]),
  ...Object.entries(p.releaseTitles).filter(([key]) => key.startsWith('fal-nano-banana3')).flatMap(([key, title]) =>
    title === 'fal · Released December 8, 2026' ? [] : [key + ' release tooltip: ' + title]),
  // Provider filter: Black Forest Labs shows only BFL rows, Include all checks only those, and the hidden rows keep their state.
  ...(!p.filter.options.includes('bfl') ? ['provider filter has no Black Forest Labs option'] : []),
  ...(!p.filter.shown.length || p.filter.shown.some(x => x !== 'bfl') ? ['provider filter shows other providers: ' + p.filter.shown] : []),
  ...(!p.filter.includeAllKeptOthers ? ['Include all changed models hidden by the provider filter'] : []),
  ...(p.filter.shownAfterReset !== p.filter.total ? ['All providers does not show every model'] : []),
  // Autosave: a cancelled Include all changes nothing; a confirmed one saves the checked list; Clear all unchecks
  // every model and saves nothing until a box is checked, which saves that one model.
  ...(!p.autosave.cancelKept ? ['cancelled Include all changed or saved the menu'] : []),
  ...(!p.autosave.includeAllSaved ? ['confirmed Include all did not save the checked models'] : []),
  ...(!p.autosave.clearAll.unchecked || p.autosave.clearAll.saved !== 1 || p.autosave.clearAll.msg !== 'Check at least one model to save the menu.'
    ? ['Clear all: ' + JSON.stringify(p.autosave.clearAll)] : []),
  ...(!p.autosave.boxSaved ? ['checking a box did not save the menu'] : []),
  ...(!p.autosave.menuKept ? ['autosave check changed the saved menu'] : []),
];
// A BFL model is priced from BFL's list (no WaveSpeed quote): FLUX 2 Pro at 1MP is $0.03; FLUX 3 Video at its
// defaults (5 s at hd) is 5 × $0.15.
const priceFailures = ({image, video}) => [
  ...(image === 'Generate · $0.03' ? [] : ['FLUX 2 Pro price: ' + image]),
  ...(video === 'Generate · $0.75' ? [] : ['FLUX 3 Video price: ' + video]),
];
const multiAspectFailures = r => [
  ...(!r.initial || r.initial.length !== 1 ? ['Several aspect ratios did not start with one selected'] : []),
  ...(r.singlePrice !== 'Generate · $0.20' ? ['single aspect price: ' + r.singlePrice] : []),
  ...(r.multiPrice !== 'Generate · $0.60' || r.multi.length !== 2 ? ['multi aspect price/selection: ' + JSON.stringify(r.multi)] : []),
  ...(r.singleTitle ? ['single aspect Generate button has a tooltip: ' + r.singleTitle] : []),
  ...(r.multiTitle ? ['multi aspect Generate button has a tooltip: ' + r.multiTitle] : []),
  ...(r.afterRemove !== 'Generate · $0.40' || r.remaining.length !== 1 ? ['aspect deselection: ' + JSON.stringify(r.remaining)] : []),
  ...(r.afterLastClick.length !== 1 ? ['last aspect could be deselected'] : []),
  ...(!r.remembered || r.restored.length !== 1 ? ['multi aspect selection was not remembered per model'] : []),
  ...(r.noAspectVisible ? ['checkbox shown for a model with no aspect ratio'] : []),
];
// FLUX 3 Video: Frames takes up to 10 frames and needs no extra inputs; Extend takes the source video, 5–15 s.
const bflVideoFailures = report => {
  const frames = report['bfl-flux3-video:frames'], extend = report['bfl-flux3-video:extend'];
  if (typeof frames !== 'object' || typeof extend !== 'object') return [];   // already reported by caseFailures (a missing model or mode)
  return [
    ...(frames.max_images !== 10 || frames.api_inputs.length || frames.duration !== 'Duration (5–20 s)' ? ['FLUX 3 Video frames: ' + JSON.stringify(frames)] : []),
    ...(extend.max_images !== 0 || extend.api_inputs.join() !== 'video' || extend.duration !== 'Added length (5–15 s)' ? ['FLUX 3 Video extend: ' + JSON.stringify(extend)] : []),
  ];
};
// FLUX 3.1 Video: Frames animates one start frame and needs no extra inputs; References takes up to 8 images plus
// the clip to edit and an audio track. Both modes keep the aspect picker and the 5–20 s duration box.
const bflFlux31VideoFailures = report => {
  const frames = report['bfl-flux31-video:frames'], refs = report['bfl-flux31-video:refs'];
  if (typeof frames !== 'object' || typeof refs !== 'object') return [];   // already reported by caseFailures (a missing model or mode)
  return [
    ...(frames.max_images !== 1 || frames.slot_labels[0] !== 'First frame' || frames.api_inputs.length
      || !frames.aspect || frames.duration !== 'Duration (5–20 s)' ? ['FLUX 3.1 Video frames: ' + JSON.stringify(frames)] : []),
    ...(refs.max_images !== 8 || JSON.stringify(refs.slot_labels) !== JSON.stringify(['Image 1', 'Image 2', 'Image 3'])
      || refs.api_inputs.join() !== 'video,audio' || !refs.aspect || refs.duration !== 'Duration (5–20 s)'
      ? ['FLUX 3.1 Video references: ' + JSON.stringify(refs)] : []),
    ...(!sameSet(frames.options, ['variant', 'safety_tolerance']) ? ['FLUX 3.1 Video settings: ' + JSON.stringify(frames.options)] : []),
  ];
};
// FLUX 3.1 Video on WaveSpeed and fal (the two reseller entries of BFL's 2026-12-09 release). WaveSpeed: Frames
// animates one image, References takes up to 8 images plus reference video/audio boxes, Edit takes the source
// clip plus up to 7 reference images and keeps the source's length; the quality/fast Mode option is on all three.
// fal: the quality-mode endpoints only, one opening frame in Frames and up to 8 Omni Reference images in
// References, with the safety tolerance option; no extra source inputs.
const flux31VideoFailures = report => {
  const keys = ['flux31-video:frames', 'flux31-video:refs', 'flux31-video:edit',
                'fal-flux31-video:frames', 'fal-flux31-video:refs'];
  const found = keys.map(key => report[key]);
  if (found.some(r => typeof r !== 'object')) return [];   // already reported by caseFailures (a missing model or mode)
  const [frames, refs, edit, fFrames, fRefs] = found;
  const slots3 = JSON.stringify(['Image 1', 'Image 2', 'Image 3']);
  const wsOptions = ['mode', 'enable_content_filter'];
  return [
    ...(frames.max_images !== 1 || frames.slot_labels[0] !== 'First frame' || frames.api_inputs.length
      || frames.duration !== 'Duration (5–20 s)' || !sameSet(frames.options, wsOptions)
      ? ['FLUX 3.1 Video (WaveSpeed) frames: ' + JSON.stringify(frames)] : []),
    // With no reference image the panel shows the text endpoint, so the reference video/audio boxes are not there
    // yet; reportFlux31VideoRefs below fills a slot to confirm videos and audios appear.
    ...(refs.max_images !== 8 || JSON.stringify(refs.slot_labels) !== slots3 || refs.api_inputs.length
      || refs.duration !== 'Duration (5–20 s)' || !sameSet(refs.options, wsOptions)
      ? ['FLUX 3.1 Video (WaveSpeed) references: ' + JSON.stringify(refs)] : []),
    ...(edit.max_images !== 7 || JSON.stringify(edit.slot_labels) !== slots3 || edit.api_inputs.join() !== 'video'
      || edit.duration || !edit.aspect || !sameSet(edit.options, wsOptions)
      ? ['FLUX 3.1 Video (WaveSpeed) edit: ' + JSON.stringify(edit)] : []),
    ...(fFrames.max_images !== 1 || fFrames.slot_labels[0] !== 'First frame' || fFrames.api_inputs.length
      || fFrames.duration !== 'Duration (5–20 s)' || !sameSet(fFrames.options, ['safety_tolerance'])
      ? ['FLUX 3.1 Video (fal) frames: ' + JSON.stringify(fFrames)] : []),
    ...(fRefs.max_images !== 8 || JSON.stringify(fRefs.slot_labels) !== slots3 || fRefs.api_inputs.length
      || fRefs.duration !== 'Duration (5–20 s)' || !sameSet(fRefs.options, ['safety_tolerance'])
      ? ['FLUX 3.1 Video (fal) references: ' + JSON.stringify(fRefs)] : []),
  ];
};
// Vidu Q4 (1.143.0): Frames fills first/last frame (two images switch to start-end-to-video, checked in the
// Python tests), References takes up to 15 images, and the ref_edit mode takes up to 9. With no image in the
// slots the panel shows the text endpoint's fields (the established n=0 behaviour), so the three cases share
// those controls; reportViduQ4RefEdit below fills a slot to confirm the videos box appears.
const viduQ4Failures = report => {
  const keys = ['vidu-q4:frames', 'vidu-q4:refs', 'vidu-q4:ref_edit'];
  const found = keys.map(key => report[key]);
  if (found.some(r => typeof r !== 'object')) return [];   // already reported by caseFailures (a missing model or mode)
  const [frames, refs, refEdit] = found;
  const slots3 = JSON.stringify(['Image 1', 'Image 2', 'Image 3']);
  const shared = r => r.api_inputs.length || r.duration !== 'Duration (4–15 s)' || !r.aspect
    || !sameSet(r.options, ['generate_audio', 'enable_prompt_expansion', 'enable_content_filter']);
  return [
    ...(frames.max_images !== 2 || frames.slot_labels[0] !== 'First frame' || frames.slot_labels[1] !== 'Last frame' || shared(frames)
      ? ['Vidu Q4 frames: ' + JSON.stringify(frames)] : []),
    ...(refs.max_images !== 15 || JSON.stringify(refs.slot_labels) !== slots3 || shared(refs)
      ? ['Vidu Q4 references: ' + JSON.stringify(refs)] : []),
    ...(refEdit.max_images !== 9 || JSON.stringify(refEdit.slot_labels) !== slots3 || shared(refEdit)
      ? ['Vidu Q4 ref_edit: ' + JSON.stringify(refEdit)] : []),
  ];
};
// Kling 4.5 Preview on WaveSpeed: text takes no images and offers the six aspect ratios; frames takes a first
// frame and an optional last frame and follows that frame. Both require a prompt, run 3–45 s and show the
// content filter. 1080p is the default resolution.
const kling45Failures = report => {
  const text = report['kling45:text'], frames = report['kling45:frames'];
  if (typeof text !== 'object' || typeof frames !== 'object') return [];
  const shared = r => !r.prompt || !r.aspect || !r.resolution || r.api_inputs.length
    || r.duration !== 'Duration (3–45 s)' || !sameSet(r.options, ['enable_content_filter'])
    || r.modes.join() !== 'text,frames';
  return [
    ...(text.max_images !== 0 || text.hint || shared(text) ? ['Kling 4.5 text: ' + JSON.stringify(text)] : []),
    ...(frames.max_images !== 2 || frames.slot_labels[0] !== 'First frame' || frames.slot_labels[1] !== 'Last frame'
      || frames.hint !== 'Slot 1 is the first frame; slot 2 is an optional last frame.' || shared(frames)
      ? ['Kling 4.5 frames: ' + JSON.stringify(frames)] : []),
  ];
};
// Muse Video 2 on WaveSpeed: Frames animates one first frame, References, Edit and Extend take up to 20 images, and
// Edit and Extend add the source video. Output is always 720p, so there is no resolution control; Edit follows the
// source's length, the other modes run 4–30 s (on Extend, the length added). With no image, Frames and References show the text endpoint's fields;
// reportMuseVideo2Refs below fills a slot to confirm the reference audio box appears.
const museVideo2Failures = report => {
  const keys = ['frames', 'refs', 'edit', 'extend'].map(mode => 'muse-video2:' + mode);
  const found = keys.map(key => report[key]);
  if (found.some(r => typeof r !== 'object')) return [];   // already reported by caseFailures (a missing model or mode)
  return found.flatMap((r, i) => {
    const frames = i === 0, edit = i === 2, source = i >= 2;
    const ok = r.max_images === (frames ? 1 : 20)
      && (frames ? r.slot_labels[0] === 'First frame' : r.slot_labels.join() === 'Image 1,Image 2,Image 3')
      && r.api_inputs.slice().sort().join() === (source ? 'reference_audios,video' : '')
      && (edit ? !r.duration : r.duration === (source ? 'Added length (4–30 s)' : 'Duration (4–30 s)'))
      && r.prompt && r.prompt_label === 'Prompt' && r.aspect && !r.resolution && !r.seed
      && sameSet(r.options, ['enable_content_filter']);
    return ok ? [] : ['Muse Video 2 ' + keys[i] + ': ' + JSON.stringify(r)];
  });
};
// PixVerse V7 on fal: text and references require a prompt; one start frame can omit it. References name
// images, videos and audio, and need an image or a video. Audio generation is on because it is free.
const pixverse7Failures = report => {
  const text = report['fal-pixverse-v7:text'], frames = report['fal-pixverse-v7:frames'], refs = report['fal-pixverse-v7:refs'];
  if ([text, frames, refs].some(r => typeof r !== 'object')) return [];
  const shared = r => !r.prompt || !r.aspect || !r.resolution || !r.seed
    || r.duration !== 'Duration (3–60 s)' || r.modes.join() !== 'text,frames,refs'
    || !sameSet(r.options, ['generate_audio_switch', 'enable_safety_checker'])
    || !r.option_checked.generate_audio_switch || !r.option_checked.enable_safety_checker;
  const hint = 'Name images image1, videos video1 and audio clips audio1. Refer to them as @image1, @video1 and @audio1.';
  return [
    ...(text.max_images !== 0 || text.hint || text.api_inputs.length || text.prompt_label !== 'Prompt' || shared(text)
      ? ['PixVerse V7 text: ' + JSON.stringify(text)] : []),
    ...(frames.max_images !== 1 || frames.slot_labels[0] !== 'First frame' || frames.api_inputs.length
      || frames.hint !== 'The image is the first frame.' || frames.prompt_label !== 'Prompt (optional)' || shared(frames)
      ? ['PixVerse V7 frames: ' + JSON.stringify(frames)] : []),
    ...(refs.max_images !== 30 || JSON.stringify(refs.slot_labels) !== JSON.stringify(['Image 1', 'Image 2', 'Image 3'])
      || refs.api_inputs.join() !== 'videos,audios' || refs.hint !== hint || refs.prompt_label !== 'Prompt' || shared(refs)
      ? ['PixVerse V7 references: ' + JSON.stringify(refs)] : []),
  ];
};
// FLUX 3.1 Image: up to 10 references, the quality/fast mode, web research and safety tolerance options, and the
// usual image controls (prompt, aspect, resolution, format); no video duration, modes or extra source inputs.
const bflFlux31Failures = report => {
  const r = report['bfl-flux31'];
  if (typeof r !== 'object') return [];   // already reported by caseFailures (a missing model)
  return [
    ...(r.max_images !== 10 ? ['FLUX 3.1 reference slots: ' + r.max_images] : []),
    ...(!sameSet(r.options, ['variant', 'grounding', 'safety_tolerance']) ? ['FLUX 3.1 settings: ' + JSON.stringify(r.options)] : []),
    ...(!r.prompt || !r.aspect || !r.resolution || !r.format || r.duration || r.modes || r.api_inputs.length
      ? ['FLUX 3.1 input controls: ' + JSON.stringify(r)] : []),
  ];
};
// FLUX 3.1 on WaveSpeed (quality/fast Mode, the provider content filter) and FLUX 3.1 Image Fast on fal (fast
// mode already, prompt expansion and safety tolerance): up to 10 references and the usual image controls; no
// video duration, modes or extra source inputs.
const flux31Failures = report => {
  const one = (key, name, options) => {
    const r = report[key];
    if (typeof r !== 'object') return [];   // already reported by caseFailures (a missing model)
    return [
      ...(r.max_images !== 10 ? [name + ' reference slots: ' + r.max_images] : []),
      ...(!sameSet(r.options, options) ? [name + ' settings: ' + JSON.stringify(r.options)] : []),
      ...(!r.prompt || !r.aspect || !r.resolution || !r.format || r.duration || r.modes || r.api_inputs.length
        ? [name + ' input controls: ' + JSON.stringify(r)] : []),
    ];
  };
  return [...one('flux31', 'FLUX 3.1', ['mode', 'enable_content_filter']),
          ...one('fal-flux31-fast', 'FLUX 3.1 Fast', ['enable_prompt_expansion', 'safety_tolerance'])];
};
// Nano Banana 3 on fal (schemas read 2026-12-08): generate/edit takes 14 references, of which the first 10 glow;
// the tools take a source image (Segment adds a marked copy, Upsample up to 14), no prompt for Upsample, and
// no file format where the endpoint has none.
const nb3Failures = report => {
  const want = {
    'fal-nano-banana3': [14, true, true, true, ['thinking_level', 'background', 'enable_web_search', 'enable_image_search', 'limit_generations', 'safety_tolerance', 'system_prompt', 'video_url', 'pdf_url']],
    'fal-nano-banana3-video': [14, true, true, true, ['video_url', 'thinking_level', 'enable_web_search', 'limit_generations', 'safety_tolerance', 'system_prompt']],
    'fal-nano-banana3-upsample': [14, false, false, true, ['safety_tolerance']],
    'fal-nano-banana3-svg': [14, true, true, false, ['thinking_level', 'safety_tolerance', 'system_prompt']],
    'fal-nano-banana3-segment': [2, true, true, false, ['objects', 'placement', 'thinking_level', 'safety_tolerance']],
    'fal-nano-banana3-layers': [1, true, true, false, ['num_layers', 'layers', 'thinking_level', 'safety_tolerance']],
    'fal-nano-banana3-perception': [1, true, true, false, ['task', 'target', 'thinking_level', 'safety_tolerance']],
  };
  return Object.entries(want).flatMap(([key, [refs, prompt, aspect, format, options]]) => {
    const r = report[key];
    if (typeof r !== 'object') return [];
    return [
      ...(r.max_images !== refs ? [key + ' reference slots: ' + r.max_images] : []),
      ...(!!r.prompt !== prompt || !!r.aspect !== aspect || !!r.format !== format || !r.resolution || r.duration || r.modes
        ? [key + ' input controls: ' + JSON.stringify(r)] : []),
      ...(!sameSet(r.options, options) ? [key + ' settings: ' + JSON.stringify(r.options)] : []),
    ];
  });
};
// Nano Banana 3 on WaveSpeed (pages read 2026-12-08): text and edit share one model, 14 references, PNG,
// background and both searches, plus WaveSpeed's content filter. No video controls.
const wsNb3Failures = report => {
  const r = report['nano-banana3'];
  if (typeof r !== 'object') return [];
  return [
    ...(r.max_images !== 14 ? ['Nano Banana 3 reference slots: ' + r.max_images] : []),
    ...(!sameSet(r.options, ['background', 'enable_web_search', 'enable_image_search', 'enable_content_filter'])
      ? ['Nano Banana 3 settings: ' + JSON.stringify(r.options)] : []),
    ...(!r.prompt || !r.aspect || !r.resolution || !r.format || r.duration || r.modes || r.api_inputs.length
      ? ['Nano Banana 3 input controls: ' + JSON.stringify(r)] : []),
  ];
};
// down/up: [offline class, Generate filter, offline-ok dimmed, thumbnail action-row background, version dimmed, Options filter, Options open]
const offlineFailures = (down, up) => [
  ...(!down[0] || down[1] === 'none' ? ['page did not dim when the server stopped'] : []),
  ...(down[2] ? ['a control that works offline was dimmed'] : []),
  ...(down[3] !== 'none' ? ['a dark bar covers the thumbnail between Ref and Copy'] : []),
  ...(down[4] ? ['the Mondocraft name and version were dimmed'] : []),
  ...(down[5] !== down[1] || !down[6] ? ['open Options did not match the page dimming'] : []),
  ...(up[5] !== 'none' || !up[6] ? ['Options did not recover while staying open'] : []),
  ...(up[0] || up[1] !== 'none' ? ['page stayed dimmed after the server restarted'] : []),
];
/** Snapshot keys whose text changes between runs (times, live balances) are masked so two dumps can be diffed. */
const maskVolatile = text => text
  .replace(/Checked [^."]*[AP]M\./g, 'Checked <time>.')
  .replace(/(balance[^<"]*?): [^<"]*/g, '$1: <balance>');

// ---- environment ----
function findPlaywrightCore(env) {
  if (env.PLAYWRIGHT_CORE) return env.PLAYWRIGHT_CORE;
  try { return require.resolve('playwright-core'); } catch {}
  const npx = path.join(os.homedir(), '.npm', '_npx');
  const found = (fs.existsSync(npx) ? fs.readdirSync(npx) : [])
    .map(dir => path.join(npx, dir, 'node_modules', 'playwright-core')).find(p => fs.existsSync(p));
  if (!found) throw new Error('playwright-core not found: set PLAYWRIGHT_CORE.');
  return found;
}
function findChrome(env) {
  if (env.CHROME) return env.CHROME;
  const cache = path.join(os.homedir(), '.cache', 'ms-playwright');
  const found = (fs.existsSync(cache) ? fs.readdirSync(cache) : [])
    .filter(d => /^chromium-\d+$/.test(d)).sort((a, b) => +b.split('-')[1] - +a.split('-')[1])
    .map(d => path.join(cache, d, 'chrome-linux64', 'chrome')).find(p => fs.existsSync(p));
  if (!found) throw new Error('No Chrome build in ~/.cache/ms-playwright: set CHROME.');
  return found;
}
/** Start a throwaway server; it is also stopped when this script exits. */
function startServer(port) {
  // The project's .venv Python when there is one, as start.sh uses: it has spaCy for the remix styles.
  const python = require('./python_runtime').findPython(ROOT);
  // MONDOCRAFT_NO_CHECK: the throwaway server shares the app's files, so it must not run the hourly provider checks.
  // MONDOCRAFT_DATA_FOLDER: the neutral Test workspace's folder stands in for the main workspace's prompts.json,
  // remix_rejections.json, prompt_rejections.json and history.jsonl, so a check never reads or writes the user's own
  // data, never stats its output files, and /api/state stays small whatever the user's history holds. The results
  // checks fake their own batches, so an empty neutral history is what they expect.
  const data = path.join(ROOT, 'workspaces', 'test');
  if (!fs.existsSync(path.join(data, 'prompts.json')))
    throw new Error(`No neutral catalog at ${path.join(data, 'prompts.json')}: the check needs the Test workspace`
      + ' (Options → Workspace), and its prompts.json is the sample catalog.');
  const child = spawn(python.file, [...python.args, 'server.py', '--port', String(port)],
    { cwd: ROOT, stdio: 'ignore',
      env: { ...process.env, MONDOCRAFT_NO_CHECK: '1', MONDOCRAFT_DATA_FOLDER: data } });
  process.on('exit', () => child.kill());
  return child;
}
/** The throwaway server reads the app's own model_updates.json, so the real app's undismissed "New models" dialog
 *  would cover the page. The page's own fetch answers that one GET with nothing pending; the file is never touched (main
 *  prints what is pending). An init script, not page.route: a route on the page delayed every request past the price checks.
 *  The "Price changes" dialog arrives inside the page's own state payload rather than one endpoint, so it is closed in the
 *  page instead. Neither check writes config.json or model_updates.json: the user's own "Got it" button still posts the
 *  dismissal, and the pending lists stay in the app. */
const quietAnnouncements = target => target.addInitScript(() => {
  const real = window.fetch;
  window.fetch = (url, opts) => String(url).endsWith('/api/model-updates') && !(opts && opts.method === 'POST')
    ? Promise.resolve(new Response(JSON.stringify({ checking: false, error: '', initialized: true, pending: [] }),
      { headers: { 'Content-Type': 'application/json' } }))
    : real(url, opts);
  const hidePriceChanges = () => {
    const box = document.getElementById('discchanges');
    if (!box) return;
    if (box.style.display !== 'none') box.style.display = 'none';
    new MutationObserver(() => { if (box.style.display !== 'none') box.style.display = 'none'; })
      .observe(box, { attributes: true, attributeFilter: ['style'] });
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', hidePriceChanges);
  else hidePriceChanges();
});
const isUp = url => fetch(url + 'api/batches').then(r => r.ok, () => false);
const pause = ms => new Promise(r => setTimeout(r, ms));
async function waitUp(url, up, tries = 60) {
  if (tries <= 0) throw new Error(`Server at ${url} did not ${up ? 'start' : 'stop'}.`);
  if (await isUp(url) === up) return;
  await pause(500);
  return waitUp(url, up, tries - 1);
}

// ---- in the page (these run in the browser and use its globals: state, Core) ----
function selectInPage([model, mode]) {
  const sel = document.getElementById('model');
  // Hidden (unticked) models are added to the menu for the check only.
  if (![...sel.options].some(o => o.value === model)) sel.insertAdjacentHTML('beforeend', `<option value="${model}">${model}</option>`);
  sel.value = model; sel.dispatchEvent(new Event('change', { bubbles: true }));
  if (mode) { const r = document.getElementById('rmode'); r.value = mode; r.dispatchEvent(new Event('change', { bubbles: true })); }
}
function reportCases(cases) {
  const shown = el => getComputedStyle(el).display !== 'none', $ = id => document.getElementById(id);
  return Object.fromEntries(cases.map(([model, mode]) => {
    if (!state.server.models[model]) return [model, 'missing model'];
    selectInPage([model, mode]);
    const m = state.server.models[model], video = Core.isV(m), r = $('rmode').value;
    return [model + (mode ? ':' + mode : ''), {
      mode: video ? r : null,
      modes: video ? [...$('rmode').options].filter(o => !o.hidden).map(o => o.value) : null,
      hint: video ? $('rmodehint').textContent : $('hint').textContent,
      duration: shown($('durbox')) ? $('durlabel').textContent : null,
      api_inputs: [...document.querySelectorAll('[data-api-input]')].map(e => e.dataset.apiInput),
      options: [...document.querySelectorAll('#opts [id^=opt_]')].filter(e => shown(e.parentElement)).map(e => e.id.slice(4)),
      slot_labels: [0, 1, 2].map(i => Core.slotLabel(m, r, i)), max_images: Core.maxRefs(m, r),
      prompt: shown($('promptbox')), prompt_label: $('promptlabel').textContent,
      aspect: shown($('aspectbox')), resolution: shown($('resbox')), format: shown($('fmtbox')),
      seed: shown($('seedbox')),
      option_checked: Object.fromEntries([...document.querySelectorAll('#opts input[type=checkbox]')].map(e => [e.id.slice(4), e.checked])),
    }];
  }));
}
// [optgroup labels in the picker, group headings in Options], with and without the NSFW models
function reportGroups() {
  const labels = server => {
    const t = document.createElement('template');
    t.innerHTML = `<select>${Core.modelPickerHTML(server)}</select><div>${Core.modelChecksHTML(server)}</div>`;
    return { picker: [...t.content.querySelectorAll('optgroup')].map(g => g.label),
      options: [...t.content.querySelectorAll('div > label.h')].map(l => l.textContent) };
  };
  const without = { ...state.server, nsfw_group: null,
    models: Object.fromEntries(Object.entries(state.server.models).filter(([, m]) => !m.nsfw)) };
  return { name: state.server.nsfw_group, withGroup: labels(state.server), without: labels(without) };
}
async function reportPicker() {
  const row = k => document.querySelector(`[data-model-visible="${k}"]`).closest('label');
  const f = document.getElementById('modelprovider'), rows = () => [...document.querySelectorAll('#modelchecks label.chk')];
  const shownRows = () => rows().filter(l => !l.closest('[hidden]'));
  const others = () => rows().filter(l => l.dataset.provider !== 'bfl').map(l => l.querySelector('input').checked).join();
  // Autosave runs against a stub, so this folder's config keeps its model menu: the stub records each saved list and
  // answers with the saved menu unchanged. Include all and Clear all ask through confirm(), answered here.
  const realFetch = window.fetch, realConfirm = window.confirm, saved = [], kept = state.server.visible_models;
  let answer = false;
  window.confirm = () => answer;
  window.fetch = (p, o) => p === '/api/options' && o && JSON.parse(o.body).visible_models
    ? (saved.push(JSON.parse(o.body).visible_models), Promise.resolve(new Response(JSON.stringify({visible_models: kept}))))
    : realFetch(p, o);
  const settle = () => modelSave.then(() => new Promise(r => setTimeout(r, 0)));
  try {
    f.value = 'bfl'; f.dispatchEvent(new Event('change'));
    const before = others(), shown = shownRows().map(l => l.dataset.provider), checks = () => checkedModels().join();
    const start = checks();
    document.getElementById('selectallmodels').click(); await settle();
    const cancelKept = checks() === start && !saved.length;
    answer = true;
    document.getElementById('selectallmodels').click(); await settle();
    const includeAllKeptOthers = others() === before;
    const includeAllSaved = saved.length === 1 && saved[0].join() === checks()
      && shownRows().every(l => l.querySelector('input').checked);
    document.getElementById('clearallmodels').click(); await settle();
    const clearAll = { unchecked: !checkedModels().length, saved: saved.length, msg: document.getElementById('modelsmsg').textContent };
    const box = rows()[0].querySelector('input');
    box.checked = true; box.dispatchEvent(new Event('change', { bubbles: true })); await settle();
    const boxSaved = saved.length === 2 && saved[1].join() === box.dataset.modelVisible;
    renderModelChecks();   // undo the clicks
    f.value = ''; f.dispatchEvent(new Event('change'));
    const filter = { options: [...f.options].map(o => o.value), shown, includeAllKeptOthers, shownAfterReset: shownRows().length, total: rows().length };
    return { bags: [...document.querySelectorAll('#modelchecks label.chk')].filter(l => l.textContent.includes('💰'))
               .map(l => l.querySelector('input').dataset.modelVisible),
             releaseTitles: Object.fromEntries(Object.keys(state.server.models)
               .filter(k => k.startsWith('meshy-') || k.startsWith('seedream55') || k.startsWith('fal-ltx25-') || k.startsWith('fal-seedream55')
                 || k.startsWith('tripo3d-') || k.startsWith('bytedance-seed3d-') || k.startsWith('wavespeed-ai-idol-')
                 || k.startsWith('wavespeed-ai-hunyuan-3d-') || k === 'fal-hunyuan3d-36' || k.startsWith('fal-seedream5-pro-us')
                 || k === 'bfl-flux31' || k === 'flux31' || k === 'fal-flux31-fast' || k === 'nano-banana3'
                 || k === 'flux31-video' || k === 'fal-flux31-video'
                 || k === 'pixverse-v7' || k === 'ace-music-flash' || k === 'kling45' || k === 'fal-kling45'
                 || k === 'fal-pixverse-v7' || k === 'muse-video2' || k === 'seedance26' || k === 'fal-seedance26'
                 || k.startsWith('fal-nano-banana3')).map(k => [k, row(k).dataset.tooltip])),
             expected: state.server.money_bag, bflTitle: row('bfl-flux2-pro').dataset.tooltip, wsTitle: row('gpt2').dataset.tooltip, filter,
             autosave: { cancelKept, includeAllSaved, clearAll, boxSaved, menuKept: state.server.visible_models.join() === kept.join() } };
  } finally { window.fetch = realFetch; window.confirm = realConfirm; }
}
function reportOffline() {
  const filtered = el => !!el && (getComputedStyle(el).filter !== 'none' || filtered(el.parentElement));
  return [document.body.classList.contains('offline'), getComputedStyle(document.getElementById('go')).filter,
    [...document.querySelectorAll('.offline-ok')].some(filtered),
    getComputedStyle(document.querySelector('#out .acts')).backgroundImage,
    filtered(document.getElementById('version')),
    getComputedStyle(document.querySelector('#modal .box')).filter,
    getComputedStyle(document.getElementById('modal')).display === 'flex'];
}
// --dump: the panel's HTML and control values (live balance and price texts left out)
function snapshotPanel() {
  const ctl = [...document.querySelectorAll('#left input, #left select, #left textarea, #left button')].map(e =>
    [e.id || e.dataset.apiInput || e.dataset.u || e.tagName, e.value, e.checked, e.disabled, e.hidden]);
  const left = document.getElementById('left').cloneNode(true);
  for (const id of ['go', 'balance', 'balance-refresh', 'credit-balances']) {
    const el = left.querySelector('#' + id); el.textContent = ''; el.removeAttribute('data-tooltip'); el.removeAttribute('disabled');
  }
  return { html: left.innerHTML, ctl };
}
function fillSlotUrl(i) {
  const box = document.querySelector(`[data-u="${i}"]`); if (!box) return false;
  box.value = `https://example.com/r${i}.png`;
  box.dispatchEvent(new Event('input', { bubbles: true })); box.dispatchEvent(new Event('change', { bubbles: true }));
  return true;
}
// @image tags in the prompt box: marked on the layer behind it; a tag whose slot is empty is marked missing.
function reportTags() {
  clearSlots(); selectInPage(['gpt2', null]); fillSlotUrl(0);
  const t = document.getElementById('prompt'), before = t.value;
  t.value = 'a cat like @image1 on the sofa from @image 2'; t.dispatchEvent(new Event('input', { bubbles: true }));
  const marks = [...document.querySelectorAll('#prompthl mark')].map(m => m.textContent + (m.classList.contains('missing') ? ' (missing)' : ''));
  fillSlotUrl(1);
  const filled = [...document.querySelectorAll('#prompthl mark.missing')].length;
  const box = t.getBoundingClientRect(), hl = document.getElementById('prompthl').getBoundingClientRect();
  // Collapsed reference section: a red glow while images are attached but the prompt has no @image tag
  // (none for video frame modes, which are not tagged; none while the section is open).
  const rb = document.getElementById('refbox'), wasClosed = rb.classList.contains('closed');
  const glow = () => getComputedStyle(document.getElementById('reftoggle')).boxShadow !== 'none';
  const setPrompt = v => { t.value = v; t.dispatchEvent(new Event('input', { bubbles: true })); };
  rb.classList.add('closed');
  const glowTagged = glow(); setPrompt('a cat on the sofa'); const glowUntagged = glow();
  rb.classList.remove('closed'); const glowOpen = glow(); rb.classList.add('closed');
  clearSlots(); const glowEmpty = glow();
  selectInPage(['seedance25', 'frames']); fillSlotUrl(0); rb.classList.add('closed'); const glowFrames = glow();
  clearSlots(); selectInPage(['gpt2', null]); rb.classList.toggle('closed', wasClosed);
  const untagged = { tagged: glowTagged, untagged: glowUntagged, open: glowOpen, empty: glowEmpty, frames: glowFrames };
  const report = { marks, missingAfterFill: filled, sameBox: box.left === hl.left && box.top === hl.top && box.height === hl.height, untagged };
  t.value = before; t.dispatchEvent(new Event('input', { bubbles: true })); clearSlots();
  return report;
}
const tagFailures = r => [
  ...(JSON.stringify(r.marks) !== JSON.stringify(['@image1', '@image 2 (missing)']) ? ['prompt tags: ' + JSON.stringify(r.marks)] : []),
  ...(r.missingAfterFill ? ['prompt tag still missing after its slot was filled'] : []),
  ...(!r.sameBox ? ['tag layer does not line up with the prompt box'] : []),
  ...(JSON.stringify(r.untagged) !== JSON.stringify({ tagged: false, untagged: true, open: false, empty: false, frames: false })
    ? ['untagged-references glow: ' + JSON.stringify(r.untagged)] : []),
];
// The trash can at the far right of the reference header, collapsed and open: dimmed while every slot is empty,
// one click empties all slots and leaves the section as open or closed as it was.
function reportRefClear() {
  clearSlots(); selectInPage(['gpt2', null]);
  const rb = document.getElementById('refbox'), head = document.getElementById('reftoggle'), btn = document.getElementById('refclear');
  const wasClosed = rb.classList.contains('closed');
  const atRight = () => { const h = head.getBoundingClientRect(), b = btn.getBoundingClientRect();
    return b.width > 0 && h.right - b.right <= 10 && b.top >= h.top - 1 && b.bottom <= h.bottom + 1; };
  const out = { emptyDisabled: btn.disabled };
  for (const closed of [true, false]) {
    rb.classList.toggle('closed', closed); fillSlotUrl(0); fillSlotUrl(1);
    const key = closed ? 'closed' : 'open';
    out[key] = { right: atRight(), enabled: !btn.disabled };
    btn.click();
    out[key].cleared = !document.querySelector('#slots [data-x]') && Core.usedCount(state.refs) === 0;
    out[key].stayed = rb.classList.contains('closed') === closed;
    out[key].disabledAfter = btn.disabled;
  }
  // Opening and closing the section by its header keeps the images (the header once forwarded its clicks
  // to the trash can, as a <label> does to the first button inside it).
  rb.classList.add('closed'); fillSlotUrl(0); fillSlotUrl(1);
  head.click(); const keptOpen = Core.usedCount(state.refs);
  head.click(); const keptClosed = Core.usedCount(state.refs);
  out.toggleKeeps = { open: keptOpen, closed: keptClosed };
  clearSlots(); rb.classList.toggle('closed', wasClosed); lsSet('refsopen', wasClosed ? '' : '1');
  return out;
}
const refClearFailures = r => {
  const good = { right: true, enabled: true, cleared: true, stayed: true, disabledAfter: true };
  return JSON.stringify(r) === JSON.stringify({ emptyDisabled: true, closed: good, open: good, toggleKeeps: { open: 2, closed: 2 } }) ? [] : ['reference trash can: ' + JSON.stringify(r)];
};
// The balance line and the credit rows below it name each provider once, also while a balance is being checked.
function balanceProviders() {
  return [document.getElementById('balance').textContent,
    ...[...document.querySelectorAll('#credit-balances small')].map(x => x.textContent)].map(t => t.replace(/ balance.*/, ''));
}
const balanceRowFailures = r => Object.entries(r).flatMap(([when, providers]) =>
  new Set(providers).size === providers.length ? [] : [`${when}: provider shown twice in the balance lines: ${providers.join(', ')}`]);
// The cheaper-provider line under the picker and the flag above Generate: shown for each model the server names,
// hidden for the others, and Switch loads the cheaper model even when it isn't ticked for the picker.
function reportCheaper() {
  const $ = id => document.getElementById(id), view = () => ({ line: !$('cheaper').hidden, flag: !$('cheaperflag').hidden,
    text: $('cheapertext').textContent, flagText: $('cheaperflag').textContent });
  const out = { expected: state.server.cheaper || {}, models: {} };
  for (const k of Object.keys(out.expected)) {
    selectInPage([k, null]); const before = view(), needsKey = $('cheaperswitch').dataset.needsKey;
    $('cheaperswitch').click();
    out.models[k] = { ...before, needsKey, after: $('model').value, afterLine: !$('cheaper').hidden,
      optionsOpen: getComputedStyle($('modal')).display !== 'none', pending: state.keyThenSwitch };
  }
  selectInPage(['gpt2', null]); out.gpt2 = view();
  return out;
}
const cheaperFailures = r => [
  ...(!Object.keys(r.expected).length ? ['no cheaper versions to check'] : []),
  ...Object.entries(r.models).flatMap(([k, v]) => [
    ...(!v.line || !v.flag || !v.text.includes('💰') || !v.flagText.startsWith('⚑') ? [`${k}: cheaper line or flag missing`] : []),
    ...(v.needsKey
      ? (!v.optionsOpen || v.pending?.provider !== v.needsKey || v.pending?.model !== r.expected[k].model
        || v.after !== k ? [`${k}: missing key did not open Options with the pending cheaper model`] : [])
      : (v.after !== r.expected[k].model ? [`${k}: Switch loaded ${v.after}, not ${r.expected[k].model}`] : [])),
    ...(!v.needsKey && v.afterLine ? [`${k}: cheaper line still shown after switching`] : []),
  ]),
  ...(r.gpt2.line || r.gpt2.flag ? ['gpt2: cheaper line shown without a cheaper version'] : []),
];
// Dragging a filled slot onto another slot's thumbnail or URL box moves its image there, and the prompt's
// @image tags follow their images. Real mouse drags, so the page's own drag and drop handlers run.
async function reportSlotDrag(page) {
  await page.locator('#modal').waitFor({ state: 'hidden' });
  await page.evaluate(() => { clearSlots(); selectInPage(['gpt2', null]); document.getElementById('refbox').classList.remove('closed');
    [0, 1, 2].forEach(fillSlotUrl);
    const t = document.getElementById('prompt'); t.dataset.before = t.value;
    t.value = '@image1 next to @image 3'; t.dispatchEvent(new Event('input', { bubbles: true })); });
  const view = () => page.evaluate(() => ({ urls: [0, 1, 2].map(i => document.querySelector(`[data-u="${i}"]`).value.replace(/.*\//, '')),
    prompt: document.getElementById('prompt').value, moving: document.querySelectorAll('#slots .moving, #slots .over').length }));
  await page.dragAndDrop('#slots .drop[data-i="0"]', '#slots .drop[data-i="2"]');
  const toThumb = await view();
  await page.dragAndDrop('#slots .drop[data-i="2"]', '#slots [data-u="0"]');
  const toUrlBox = await view();
  await page.evaluate(() => { const t = document.getElementById('prompt'); t.value = t.dataset.before; t.dispatchEvent(new Event('input', { bubbles: true })); clearSlots(); });
  return { toThumb, toUrlBox };
}
const slotDragFailures = r => [
  ...(JSON.stringify(r.toThumb) !== JSON.stringify({ urls: ['r1.png', 'r2.png', 'r0.png'], prompt: '@image3 next to @image 2', moving: 0 }) ? ['slot drag onto a thumbnail: ' + JSON.stringify(r.toThumb)] : []),
  ...(JSON.stringify(r.toUrlBox) !== JSON.stringify({ urls: ['r0.png', 'r1.png', 'r2.png'], prompt: '@image1 next to @image 3', moving: 0 }) ? ['slot drag onto a URL box: ' + JSON.stringify(r.toUrlBox)] : []),
];
// Dragging an aspect chip onto another puts it in that place; the selection stays, and the order comes back
// when the model is chosen again. Saved defaults with a chip order win over an unsaved drag on reselect.
// The model's real saved defaults (this folder's config) are set aside in the page while this runs, then put
// back; config.json is not touched. Real mouse drags; the saved drag order is removed afterwards.
async function reportAspectDrag(page) {
  await page.locator('#modal').waitFor({ state: 'hidden' });
  const order = () => page.evaluate(() => ({ order: [...document.querySelectorAll('#aspects .chip')].map(c => c.dataset.a),
    on: [...document.querySelectorAll('#aspects .chip.on')].map(c => c.dataset.a),
    marks: document.querySelectorAll('#aspects .moving, #aspects .over').length }));
  const reselect = () => page.evaluate(() => { selectInPage(['bfl-flux3-video', null]); selectInPage(['gpt2', null]); });
  // defaults: undefined removes gpt2's saved defaults, an object replaces them.
  const setDefaults = defaults => page.evaluate(defaults => {
    const all = { ...(state.server.model_defaults || {}) };
    if (defaults === undefined) delete all.gpt2; else all.gpt2 = defaults;
    commit({ server: { ...state.server, model_defaults: all } });
  }, defaults);
  const real = await page.evaluate(() => (state.server.model_defaults || {}).gpt2 ?? null);
  await setDefaults(undefined);
  await page.evaluate(() => localStorage.removeItem('aspectorder:gpt2'));
  await reselect();
  const before = await order();
  await page.dragAndDrop('#aspects .chip:nth-child(3)', '#aspects .chip:nth-child(1)');
  const dragged = await order();
  await reselect();
  const reselected = await order();
  // With saved defaults holding the reversed order, an unsaved drag is replaced by that order on reselect.
  const savedOrder = [...before.order].reverse();
  await setDefaults({ aspect_order: savedOrder });
  await reselect();
  await page.dragAndDrop('#aspects .chip:nth-child(3)', '#aspects .chip:nth-child(1)');
  await reselect();
  const withDefaults = { saved: savedOrder, order: (await order()).order };
  await setDefaults(real === null ? undefined : real);
  await page.evaluate(() => localStorage.removeItem('aspectorder:gpt2'));
  await reselect();
  return { before, dragged, reselected, withDefaults };
}
const aspectDragFailures = r => {
  const b = r.before.order, want = [b[2], b[0], b[1], ...b.slice(3)];
  return [
    ...(JSON.stringify(r.dragged.order) !== JSON.stringify(want) ? ['aspect chip drag order: ' + JSON.stringify(r.dragged.order)] : []),
    ...(JSON.stringify(r.dragged.on) !== JSON.stringify(r.before.on) || r.dragged.marks ? ['aspect chip drag changed the selection or left marks: ' + JSON.stringify(r.dragged)] : []),
    ...(JSON.stringify(r.reselected.order) !== JSON.stringify(want) ? ['aspect order not kept for the model: ' + JSON.stringify(r.reselected.order)] : []),
    ...(JSON.stringify(r.withDefaults.order) !== JSON.stringify(r.withDefaults.saved) ? ['saved defaults\' aspect order did not win over an unsaved drag: ' + JSON.stringify(r.withDefaults.order)] : []),
  ];
};
function clearSlots() { for (let x = document.querySelector('#slots [data-x]'); x; x = document.querySelector('#slots [data-x]')) x.click(); }

// ---- runs ----
async function dumpPage(page) {
  const models = await page.evaluate(() => Object.entries(state.server.models).map(([k, m]) => [k, Core.isV(m) ? m.modes : [null]]));
  const panels = [];
  for (const [model, modes] of models) for (const mode of modes) {
    await page.evaluate(clearSlots); await page.evaluate(selectInPage, [model, mode]);
    const key = `${model}:${mode}`;
    panels.push([key, await page.evaluate(snapshotPanel)]);
    if (await page.evaluate(fillSlotUrl, 0)) {
      panels.push([key + ':1ref', await page.evaluate(snapshotPanel)]);
      if (await page.evaluate(fillSlotUrl, 1)) panels.push([key + ':2ref', await page.evaluate(snapshotPanel)]);
    }
  }
  await page.evaluate(clearSlots);
  const results = await page.evaluate(() => document.getElementById('out').innerHTML.replace(/ data-key="[^"]*"/g, ''));
  await page.evaluate(() => document.getElementById('pbtn').click());
  const prompts = await page.evaluate(() => document.getElementById('plist').outerHTML);
  await page.evaluate(() => { document.getElementById('pbtn').click(); document.getElementById('gear').click(); });
  const options = await page.evaluate(() => document.getElementById('modal').outerHTML);
  await page.evaluate(() => document.getElementById('close').click());
  return JSON.parse(maskVolatile(JSON.stringify({ panels: Object.fromEntries(panels), results, prompts, options }, null, 1)));
}
async function offlineRun(page, cfg, server) {
  // Use a neutral result tile so the offline check never depends on or captures the user's history.
  const putTile = () => page.evaluate(() => { document.getElementById('out').innerHTML = `<div class="grid"><div class="tile" style="width:220px;height:220px"><img alt="" src="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='220' height='220'%3E%3Crect width='220' height='220' fill='%232ea9bf'/%3E%3C/svg%3E"><div class="acts"><button class="act">⧉ Ref</button><button class="act offline-ok">⎘ Copy</button></div></div></div>`; });
  const state = () => page.evaluate(reportOffline);
  await putTile();
  await page.evaluate(() => openOptions());
  server.kill(); await waitUp(cfg.url, false);
  await page.waitForTimeout(7000);   // the page polls every 1.2–5 s
  const down = await state();
  console.log('server stopped -> offline class, Generate filter, offline-ok dimmed, thumbnail action-row background:', down);
  if (cfg.shotDir) await page.screenshot({ path: path.join(cfg.shotDir, 'offline.png') });
  const next = startServer(cfg.port); await waitUp(cfg.url, true);
  await page.waitForTimeout(4000);   // offline retries every 2 s
  await putTile();
  const up = await state();
  console.log('server restarted -> offline class, Generate filter, offline-ok dimmed, thumbnail action-row background:', up);
  return { failures: offlineFailures(down, up), server: next };
}
// the version label: its text, and whether it is the last thing in the creation panel, at its left edge
/** The remix style menu, one Cast swap click and one click per dream style (local text editing; nothing is generated or saved). */
async function reportRemix(page) {
  const menu = await page.evaluate(() => { const m = document.getElementById('remixstyle');
    return { hidden: m.hidden, styles: [...m.options].map(o => o.value), untitled: [...m.options].filter(o => !o.dataset.tooltip).map(o => o.value),
      offered: state.server.remix_styles }; });
  if (menu.hidden || !menu.styles.includes('swap')) return { menu };
  const before = await page.evaluate(() => { selectInPage(['gpt2', null]); const p = document.getElementById('prompt').value;
    const m = document.getElementById('remixstyle'); m.value = 'swap'; m.dispatchEvent(new Event('change', { bubbles: true }));
    return { prompt: p, title: document.getElementById('remixprompt').dataset.tooltip }; });
  await page.waitForFunction(() => !document.getElementById('remixprompt').disabled, null, { timeout: 120000 });
  await page.evaluate(() => document.getElementById('remixprompt').click());
  await page.waitForFunction(() => document.getElementById('remixmsg').textContent, null, { timeout: 30000 }).catch(() => {});
  const after = await page.evaluate(() => ({ prompt: document.getElementById('prompt').value,
    message: document.getElementById('remixmsg').textContent, remembered: localStorage.getItem('remixstyle') }));
  await page.evaluate(p => { const t = document.getElementById('prompt'); t.value = p; t.dispatchEvent(new Event('input', { bubbles: true }));
    localStorage.removeItem('remixstyle'); }, before.prompt);   // leave the prompt box and menu as they were
  // One click in each dream style.
  const dream = [];
  for (const style of ['metamorph', 'chimera', 'fractal', 'portal', 'kaleidoscope', 'fever'].filter(s => menu.styles.includes(s))) {
    const was = await page.evaluate(s => { const m = document.getElementById('remixstyle'); m.value = s; m.dispatchEvent(new Event('change', { bubbles: true }));
      document.getElementById('remixmsg').textContent = ''; return document.getElementById('prompt').value; }, style);
    await page.evaluate(() => document.getElementById('remixprompt').click());
    await page.waitForFunction(() => document.getElementById('remixmsg').textContent, null, { timeout: 30000 }).catch(() => {});
    dream.push(await page.evaluate(([s, w]) => ({ style: s, label: document.querySelector(`#remixstyle option[value="${s}"]`).textContent,
      changed: document.getElementById('prompt').value !== w, message: document.getElementById('remixmsg').textContent }), [style, was]));
  }
  await page.evaluate(p => { const t = document.getElementById('prompt'); t.value = p; t.dispatchEvent(new Event('input', { bubbles: true }));
    localStorage.removeItem('remixstyle'); }, before.prompt);
  // Remix from this prompt: a saved prompt in the box, then a remix of that remix.
  const chain = [];
  await page.evaluate(() => { const box = document.getElementById('remixanchor'); box.checked = true; box.dispatchEvent(new Event('change', { bubbles: true }));
    const m = document.getElementById('remixstyle'); m.value = 'swap'; m.dispatchEvent(new Event('change', { bubbles: true }));
    const p = Core.remixable(Core.promptsOfKind(state.allPrompts, 'image'))[0]; const t = document.getElementById('prompt');
    t.value = p.text; t.dispatchEvent(new Event('input', { bubbles: true })); });
  for (let i = 0; i < 2; i++) {
    const was = await page.evaluate(() => { document.getElementById('remixmsg').textContent = ''; return document.getElementById('prompt').value; });
    await page.evaluate(() => document.getElementById('remixprompt').click());
    await page.waitForFunction(() => document.getElementById('remixmsg').textContent, null, { timeout: 30000 }).catch(() => {});
    chain.push(await page.evaluate(w => { const r = { changed: document.getElementById('prompt').value !== w,
      message: document.getElementById('remixmsg').textContent };
      setPrompts(state.allPrompts);   // as a finished generation reloads the saved prompts
      r.kept = !document.getElementById('rejectremix').hidden && document.getElementById('remixmsg').textContent === r.message;
      return r; }, was));
  }
  await page.evaluate(p => { const box = document.getElementById('remixanchor'); box.checked = false; box.dispatchEvent(new Event('change', { bubbles: true }));
    const t = document.getElementById('prompt'); t.value = p; t.dispatchEvent(new Event('input', { bubbles: true })); localStorage.removeItem('remixanchor');
    localStorage.removeItem('remixstyle'); }, before.prompt);
  return { menu, title: before.title, changed: after.prompt !== before.prompt, message: after.message, remembered: after.remembered, dream, chain };
}
/** Reject remix with Remix from this prompt ticked: both remix calls are mocked, so no rejection is saved. The next remix
 *  must start from the prompt the rejected remix was made from, and the box holds that prompt while it runs. */
async function reportRejectRemix(page) {
  const SOURCE = 'A plain wooden chair stands alone in an empty room with white walls and soft light';
  const sent = [], rejected = [];
  await page.route('**/api/prompts/remix', route => { const body = JSON.parse(route.request().postData()); sent.push(body.anchor);
    route.fulfill({ contentType: 'application/json', body: JSON.stringify({ prompt: `Remix number ${sent.length}`, style: 'splice', anchored: !!body.anchor }) }); });
  await page.route('**/api/prompts/remix/reject', route => { rejected.push(JSON.parse(route.request().postData()).prompt);
    route.fulfill({ contentType: 'application/json', body: '{}' }); });
  const before = await page.evaluate(src => { const box = document.getElementById('remixanchor'), was = { box: box.checked, prompt: document.getElementById('prompt').value };
    box.checked = true; const t = document.getElementById('prompt'); t.value = src; t.dispatchEvent(new Event('input', { bubbles: true }));
    document.getElementById('remixprompt').click(); return was; }, SOURCE);
  await page.waitForFunction(() => document.getElementById('prompt').value === 'Remix number 1', null, { timeout: 5000 }).catch(() => {});
  await page.evaluate(() => document.getElementById('rejectremix').click());
  await page.waitForFunction(() => document.getElementById('prompt').value === 'Remix number 2', null, { timeout: 5000 }).catch(() => {});
  const after = await page.evaluate(() => document.getElementById('prompt').value);
  await page.unroute('**/api/prompts/remix'); await page.unroute('**/api/prompts/remix/reject');
  await page.evaluate(w => { document.getElementById('remixanchor').checked = w.box; const t = document.getElementById('prompt');
    t.value = w.prompt; t.dispatchEvent(new Event('input', { bubbles: true })); document.getElementById('remixmsg').textContent = ''; }, before);
  return { source: SOURCE, sent, rejected, after };
}
/** Remix during warm-up: a slowed warm-up is mocked (the status call answers "warming" three times) and the remix call
 *  waits until it ends. The button must read Warming up…, then Remixing…, then Remix prompt again, at one height. */
async function reportRemixWarmup(page) {
  let asks = 0, done;
  const warmed = new Promise(r => { done = r; });
  await page.route('**/api/prompts/remix/warming', route => { asks += 1; const warming = asks <= 3;
    if (!warming) done(); route.fulfill({ contentType: 'application/json', body: JSON.stringify({ warming }) }); });
  await page.route('**/api/prompts/remix', async route => { await warmed; await new Promise(r => setTimeout(r, 400));
    route.fulfill({ contentType: 'application/json', body: JSON.stringify({ prompt: 'Warm remix', style: 'splice', anchored: false }) }); });
  const before = await page.evaluate(() => { const b = document.getElementById('remixprompt'), was = document.getElementById('prompt').value;
    window.__remixLabels = []; window.__remixHeights = new Set([b.getBoundingClientRect().height]);
    window.__remixObs = new MutationObserver(() => { const l = window.__remixLabels; if (l.at(-1) !== b.textContent) l.push(b.textContent);
      window.__remixHeights.add(b.getBoundingClientRect().height); });
    window.__remixObs.observe(b, { childList: true, characterData: true, subtree: true });
    b.disabled = false; b.click(); return was; });
  await page.waitForFunction(() => document.getElementById('prompt').value === 'Warm remix', null, { timeout: 10000 }).catch(() => {});
  await page.waitForFunction(() => document.getElementById('remixprompt').textContent === 'Remix prompt', null, { timeout: 3000 }).catch(() => {});
  const r = await page.evaluate(() => { window.__remixObs.disconnect();
    return { labels: window.__remixLabels, heights: [...window.__remixHeights] }; });
  await page.unroute('**/api/prompts/remix/warming'); await page.unroute('**/api/prompts/remix');
  await page.evaluate(w => { const t = document.getElementById('prompt'); t.value = w; t.dispatchEvent(new Event('input', { bubbles: true }));
    document.getElementById('remixmsg').textContent = ''; document.getElementById('rejectremix').hidden = true; }, before);
  return r;
}
/** Warm-up at page load: a slowed warm-up is mocked (the status call answers "warming" three times). A fresh page's Remix
 *  button must read Warming up… without a click, stay disabled and dimmed, then be ready again, at one height. */
async function reportRemixLoadWarmup(browser, cfg) {
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  try {
    await quietAnnouncements(page);
    let asks = 0;
    await page.route('**/api/prompts/remix/warming', async route => { asks += 1; await new Promise(r => setTimeout(r, 300));
      route.fulfill({ contentType: 'application/json', body: JSON.stringify({ warming: asks <= 3 }) }); });
    await page.goto(cfg.url);
    const read = () => page.evaluate(() => { const b = document.getElementById('remixprompt');
      return { label: b.textContent, height: b.getBoundingClientRect().height, width: b.getBoundingClientRect().width,
        disabled: b.disabled, opacity: +getComputedStyle(b).opacity,
        ready: b.disabled === (Core.remixable(promptsNow()).length < 2) }; });
    await page.waitForFunction(() => document.getElementById('remixprompt').textContent === 'Warming up…', null, { timeout: 10000 }).catch(() => {});
    // Changing styles re-renders the saved prompt controls and must keep the button disabled.
    await page.evaluate(() => document.getElementById('remixstyle').dispatchEvent(new Event('change', { bubbles: true })));
    const during = await read();
    await page.waitForFunction(() => document.getElementById('remixprompt').textContent === 'Remix prompt', null, { timeout: 10000 }).catch(() => {});
    const after = await read();
    return { during, after, asks };
  } finally { await page.close(); }
}
const remixLoadWarmupFailures = r => [
  ...(r.during.label === 'Warming up…' ? [] : [`remix load warm-up: button read "${r.during.label}" while warming`]),
  ...(r.during.disabled && r.during.opacity === 0.5 ? [] : ['remix load warm-up: button not disabled and ghosted while warming']),
  ...(r.after.ready ? [] : ['remix load warm-up: button did not regain its ready state']),
  ...(r.after.label === 'Remix prompt' ? [] : [`remix load warm-up: button read "${r.after.label}" after the warm-up`]),
  ...(r.during.height === r.after.height ? [] : [`remix load warm-up: height ${r.during.height} while warming, ${r.after.height} after`]),
];
const remixWarmupFailures = r => {
  const seq = r.labels.filter((l, i) => l !== r.labels[i - 1]);
  const want = ['Remixing…', 'Warming up…', 'Remixing…', 'Remix prompt'];
  const core = seq[0] === 'Remixing…' ? seq : ['Remixing…', ...seq];
  return [
    ...(JSON.stringify(core) === JSON.stringify(want) ? [] : [`remix warm-up: labels ${JSON.stringify(r.labels)}`]),
    ...(r.heights.length === 1 ? [] : [`remix warm-up: button height changed ${JSON.stringify(r.heights)}`]),
  ];
};
const rejectRemixFailures = r => [
  ...(r.rejected.length === 1 && r.rejected[0] === 'Remix number 1' ? [] : [`reject remix: rejected ${JSON.stringify(r.rejected)}`]),
  ...(r.sent.length === 2 && r.sent[1] === r.source ? [] : [`reject remix: second remix built from ${JSON.stringify(r.sent[1])}, not the original prompt`]),
  ...(r.after === 'Remix number 2' ? [] : [`reject remix: box holds "${r.after}" after the new remix`]),
];
// With spaCy the menu lists Splice first and Surprise me last, and a Cast swap click fills the prompt box.
const remixFailures = r => r.menu.hidden ? (r.menu.offered.length > 1 ? ['remix: style menu hidden though the server offers styles'] : []) : [
  ...(r.chain.length === 2 ? [] : ['remix: chain did not run']),
  ...(r.menu.styles[0] === 'splice' && r.menu.styles.at(-1) === 'surprise' ? [] : ['remix: menu order']),
  ...(r.title && /subject/.test(r.title) ? [] : ['remix: Cast swap title']),
  ...(r.changed && /^Cast swap: /.test(r.message) ? [] : [`remix: Cast swap gave "${r.message}"`]),
  ...(r.remembered === 'swap' ? [] : ['remix: style not remembered']),
  ...(r.menu.untitled.length ? [`remix: no hover description for ${r.menu.untitled}`] : []),
  ...(r.dream.length === 6 ? [] : [`remix: ${r.dream.length} of 6 dream styles in the menu`]),
  ...r.dream.flatMap(d => d.changed && d.message.startsWith(`${d.label}: `) ? [] : [`remix: ${d.label} gave "${d.message}"`]),
  ...r.chain.flatMap((c, i) => c.kept ? [] : [`remix step ${i + 1}: Reject hidden after the saved prompts reloaded`]),
  ...r.chain.flatMap((c, i) => c.changed && /from this prompt and a saved prompt/.test(c.message) ? [] : [`remix from this prompt, step ${i + 1}: "${c.message}"`]),
];
async function reportVersion(page) {
  const report = await page.evaluate(() => {
    const label = document.getElementById('version'), left = document.getElementById('left');
    const box = label.getBoundingClientRect(), panel = left.getBoundingClientRect();
    // Only developer mode's buttons (Copy debug info, Hide prompts) may follow it.
    const after = [...left.children].slice([...left.children].indexOf(label) + 1);
    const link = label.querySelector('a'), style = getComputedStyle(label);
    const inherited = link && getComputedStyle(link).color === style.color && getComputedStyle(link).font === style.font;
    // Compare the link with the original plain-text label at exactly the same page state.
    const geometry = el => { const r = el.getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; };
    const linked = geometry(label);
    if (link) label.replaceChildren(document.createTextNode(link.textContent));
    const plain = geometry(label);
    if (link) label.replaceChildren(link);
    return { text: label.textContent, last: after.every(el => el.id === 'devrow'), leftEdge: Math.round(box.left - panel.left),
      href: link?.href, target: link?.target, rel: link?.rel, inherited, sameSize: JSON.stringify(linked) === JSON.stringify(plain) };
  });
  const url = 'https://github.com/hodgemann/Mondocraft', originalUrl = page.url();
  const route = request => request.fulfill({status:404, contentType:'text/html', body:'Repository not public yet'});
  await page.context().route(url, route);
  let popup;
  try {
    [popup] = await Promise.all([page.waitForEvent('popup'), page.locator('#version a').click()]);
    await popup.waitForLoadState();
    report.opened = popup.url() === url;
    report.noOpener = await popup.evaluate(() => window.opener === null);
    report.appKept = page.url() === originalUrl;
  } finally {
    if (popup) await popup.close();
    await page.context().unroute(url, route);
  }
  return report;
}
// Frame picker: a dropped video is uploaded once, and "Use this frame" puts ffmpeg's PNG of the shown frame in a slot.
// The video is a 160x120, 10 fps test pattern made here with ffmpeg; nothing is generated.
async function reportFramePicker(page) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'mc-frame-')), video = path.join(dir, 'clip.webm');
  const made = require('child_process').spawnSync('ffmpeg', ['-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=160x120:rate=10',
    '-t', '2', '-c:v', 'libvpx-vp9', video]);
  if (made.status !== 0) return { skipped: 'ffmpeg could not make the test video' };
  const asked = [];
  const watch = r => { const u = new URL(r.url()); if (u.pathname.startsWith('/api/frame')) asked.push(u.pathname + (u.searchParams.has('t') ? ' t=' + u.searchParams.get('t') : '')); };
  page.on('request', watch);
  const bytes = [...fs.readFileSync(video)];
  await page.evaluate(b => { clearSlots(); selectInPage(['gpt2', null]);
    openFramePicker(new File([new Uint8Array(b)], 'clip.webm', { type: 'video/webm' }), 0); }, bytes);
  await page.waitForFunction(() => !document.getElementById('framepickeruse').disabled, null, { timeout: 10000 });
  await page.evaluate(() => { const v = document.getElementById('framepickervideo'); v.currentTime = 0.55; });
  await page.waitForFunction(() => !document.getElementById('framepickeruse').disabled, null, { timeout: 10000 });
  await page.click('#framepickeruse');
  await page.waitForFunction(() => state.refs[0] && state.refs[0].data, null, { timeout: 10000 }).catch(() => {});
  const result = await page.evaluate(async () => {
    const r = state.refs[0] || {}, size = r.data ? await new Promise(ok => { const i = new Image();
      i.onload = () => ok([i.naturalWidth, i.naturalHeight]); i.onerror = () => ok(null); i.src = r.data; }) : null;
    return { name: r.name || null, png: (r.data || '').startsWith('data:image/png'), size,
             closed: document.getElementById('framepicker').style.display === 'none' };
  });
  page.off('request', watch);
  await page.evaluate(clearSlots);
  fs.rmSync(dir, { recursive: true, force: true });
  return { ...result, asked };
}
const framePickerFailures = r => r.skipped ? [] : [
  ...(r.name !== 'frame-0.55s.png' || !r.png || JSON.stringify(r.size) !== '[160,120]' || !r.closed ? ['frame picker: ' + JSON.stringify(r)] : []),
  ...(JSON.stringify(r.asked) !== JSON.stringify(['/api/frame-source', '/api/frame t=0.55']) ? ['frame picker requests: ' + JSON.stringify(r.asked)] : []),
];
// Options organization: native keyboard folding, unchanged controls, top-right folder and automatic key reveal.
// Options sections start collapsed; a check that uses a control inside one opens that section first.
const expandSections = (p, ...ids) => p.evaluate(ids => ids.forEach(id => { document.getElementById(id).open = true; }), ids);

async function reportOptionsSections(page, shotDir) {
  await page.evaluate(() => { document.getElementById('gear').click(); document.querySelector('#modal .box').scrollTop = 0; });
  const failures = await page.evaluate(() => {
    const $ = id => document.getElementById(id), failures = [], right = document.querySelector('.settings-panel');
    const folder = $('dir').getBoundingClientRect(), models = document.querySelector('.models-panel').getBoundingClientRect();
    if (!right.firstElementChild.contains($('dir')) || folder.x <= models.x || folder.y > models.y + 70)
      failures.push('Options: Download folder is not at the top right');
    if (!$('options-prompts').contains($('addprompttext')) || !$('options-prompts').contains($('openpromptviewer')))
      failures.push('Options: prompt addition and editing are not grouped together');
    return failures;
  });
  // Explanations use the shared popup surface, without occupying the Options layout.
  const help = page.locator('.models-panel > summary');
  const helpText = await help.getAttribute('data-tooltip');
  await help.hover();
  await page.waitForTimeout(750);
  if (!await page.locator('.mc-tooltip').isVisible() || await page.locator('.mc-tooltip').textContent() !== helpText)
    failures.push('Options: model help did not open on hover');
  await page.keyboard.press('Escape');
  await page.evaluate(() => openOptions());
  await page.keyboard.press('Tab');
  await help.focus();
  await page.waitForTimeout(100);
  if (!await page.locator('.mc-tooltip').isVisible()) failures.push('Options: model help did not open on keyboard focus');
  await page.keyboard.press('Escape');
  await page.evaluate(() => openOptions());
  const helpState = await page.evaluate(() => ({
    inline: [...document.querySelectorAll('#modal small.dim')].filter(el => el.textContent.length > 100 && !el.id).length,
    currency: !!document.getElementById('currency').dataset.tooltip,
    advanced: [...document.querySelectorAll('#provideradvanced input')].every(el => !!el.dataset.tooltip),
  }));
  if (helpState.inline || !helpState.currency || !helpState.advanced) failures.push('Options: explanations were not moved to popup hints');
  const collapsedIds = ['options-providers', 'options-prompts', 'options-files', 'options-preferences', 'network', 'advanced', 'devsection'];
  // Earlier checks may reveal a section (a model that needs a key opens API providers), so look at a fresh tab.
  const fresh = await page.context().browser().newPage({ viewport: page.viewportSize() }); await quietAnnouncements(fresh);
  await fresh.goto(page.url()); await fresh.waitForFunction(() => document.getElementById('gear')?.onclick);
  await fresh.click('#gear');
  const openByDefault = await fresh.evaluate(ids => ids.filter(id => document.getElementById(id).open), collapsedIds);
  await fresh.close();
  if (openByDefault.length) failures.push(`Options: sections open by default: ${openByDefault.join(', ')}`);
  await page.evaluate(() => { document.getElementById('options-prompts').open = false; });
  const section = page.locator('#options-prompts'), summary = section.locator(':scope > summary');
  await summary.focus(); await page.keyboard.press('Enter');
  if (await section.getAttribute('open') === null || !await page.locator('#addprompttext').isVisible()) failures.push('Options: keyboard expand failed');
  const before = await page.locator('#addprompttext').boundingBox();
  const text = await page.locator('#addprompttext').inputValue();
  await summary.focus(); await page.keyboard.press('Enter');
  if (await section.getAttribute('open') !== null || await page.locator('#addprompttext').isVisible()) failures.push('Options: keyboard collapse failed');
  await page.evaluate(() => { document.getElementById('close').click(); document.getElementById('gear').click(); });
  if (await section.getAttribute('open') !== null) failures.push('Options: reopening reset collapsed section');
  await summary.focus(); await page.keyboard.press('Enter');
  const after = await page.locator('#addprompttext').boundingBox();
  if (!before || !after || before.width !== after.width || before.height !== after.height || text !== await page.locator('#addprompttext').inputValue())
    failures.push('Options: folding changed the prompt field dimensions or contents');
  const revealed = await page.evaluate(() => {
    const section = document.getElementById('options-providers'); section.open = false;
    const field = document.querySelector('[data-provider-key]');
    if (!field) { section.open = true; return false; }
    openProviderKey(field.dataset.providerKey);
    return section.open && document.activeElement === field;
  });
  if (!revealed) failures.push('Options: provider key shortcut did not reveal its collapsed section');
  await page.evaluate(() => { document.querySelectorAll('#modal details.options-section').forEach(el => el.open = true); document.querySelector('#modal .box').scrollTop = 0; });
  if (shotDir) { fs.mkdirSync(shotDir, { recursive: true }); await page.screenshot({ path: path.join(shotDir, 'options-organized.png') }); }
  await page.evaluate(() => document.getElementById('close').click());
  return failures;
}

// Exercise real save-time URL validation through the Options controls, using
// synthetic credentials and an unrecognized localhost endpoint (no provider calls).
async function reportApiUrls(page) {
  const failures = await page.evaluate(async () => {
    const $ = id => document.getElementById(id), failures = [];
    const original = (await api('/api/state')).advanced;
    let added;
    try {
      openOptions();
      $('options-providers').open = true;
      $('api_name').value = 'URL guard fixture';
      $('api_key').value = 'placeholder-key';
      $('api_url').value = 'https://[::ffff:169.254.169.254]';
      await $('api_add').onclick();
      if (!$('api_msg').textContent.includes('link-local')) failures.push('API URL: connection refusal was not displayed');
      if ((await api('/api/state')).api_connections.some(x => x.name === 'URL guard fixture'))
        failures.push('API URL: refused connection was saved');
      $('api_url').value = 'http://localhost:9/fixture/';
      await $('api_add').onclick();
      added = (await api('/api/state')).api_connections.find(x => x.name === 'URL guard fixture');
      if (added?.base_url !== 'http://localhost:9/fixture' || $('api_url').value || $('api_key').value)
        failures.push('API URL: mock connection did not save and clear its fields');
      const field = () => document.querySelector('[data-provider="wavespeed"][data-provider-option="base_url"]');
      $('advanced').open = true;
      field().value = 'https://169.254.169.254';
      await $('saveadvanced').onclick();
      if (!$('advancedmsg').textContent.includes('link-local')) failures.push('API URL: advanced refusal was not displayed');
      if ((await api('/api/state')).advanced.providers.wavespeed.values.base_url !== original.providers.wavespeed.values.base_url)
        failures.push('API URL: refused advanced address changed settings');
      field().value = 'http://localhost:9/fixture/';
      await $('saveadvanced').onclick();
      if ((await api('/api/state')).advanced.providers.wavespeed.values.base_url !== 'http://localhost:9/fixture')
        failures.push('API URL: advanced mock address did not save');
    } finally {
      if (added) await api('/api/connections/delete', {id: added.id});
      const providers = Object.fromEntries(Object.entries(original.providers).map(([name, spec]) => [name, spec.values]));
      await api('/api/options', {advanced: {listen_port: original.listen_port, providers}});
      setServer(await api('/api/state'));
      renderAdvanced(); renderConnections();
      $('api_name').value = ''; $('api_url').value = ''; $('api_key').value = '';
      $('api_msg').textContent = ''; $('advancedmsg').textContent = '';
      $('close').click();
    }
    return failures;
  });
  const strings = JSON.parse(fs.readFileSync(path.join(ROOT, 'locales/de.json'), 'utf8'));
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
  let message;
  const routeError = route => route.fulfill({status: 400, contentType: 'application/json', body: JSON.stringify({error: message})});
  await page.route('**/api/options', routeError);
  try {
    await page.evaluate(strings => { Core.setLanguage('de', strings); openOptions(); }, strings);
    for (const key of keys) {
      for (const prefix of ['', 'Network error reaching https://example.invalid:8443/path?q=1: ']) {
        message = prefix + key;
        const actual = await page.evaluate(async () => {
          await document.getElementById('saveadvanced').onclick();
          return document.getElementById('advancedmsg').textContent;
        });
        if (actual !== prefix + strings[key]) failures.push(`API URL: untranslated refusal ${message}: ${actual}`);
      }
    }
  } finally {
    await page.unroute('**/api/options', routeError);
    await page.evaluate(() => { Core.setLanguage('en-US'); document.getElementById('advancedmsg').textContent = ''; document.getElementById('close').click(); });
  }
  return failures;
}

// Options → Download folder → Browse: the page asks the server for the system's folder dialog with the field's folder,
// fills the field with the answer and saves it. The answer is faked here, so no dialog opens and config.json is left alone.
function browseFailures(b) {
  const f = [];
  if (b.asked !== b.dir) f.push(`Browse: asked for a dialog on ${b.asked}, not the download folder ${b.dir}`);
  if (!b.title) f.push('Browse: no dialog title sent');
  if (b.used !== '/picked/folder') f.push(`Browse: the field reads ${b.used}, not the picked folder`);
  if (!b.saved) f.push('Browse: the picked folder was not saved');
  if (b.cancelKept !== b.dir) f.push(`Browse: Cancel changed the field to ${b.cancelKept}`);
  if (!b.enabledAfter) f.push('Browse: the button stayed disabled');
  return f;
}
async function reportBrowse(page) {
  let asked = null, answer = '/picked/folder';
  await page.route('**/api/browse-folder', route => { asked = JSON.parse(route.request().postData());
    route.fulfill({ contentType: 'application/json', body: JSON.stringify({ path: answer }) }); });
  const dir = await page.evaluate(() => { document.getElementById('gear').click(); const d = document.getElementById('dir');
    window.__browseSave = d.onchange; window.__browseSaved = 0; d.onchange = async () => { window.__browseSaved++; }; return d.value; });
  const click = async () => { await page.click('#browsedir'); await page.waitForTimeout(300);
    return page.evaluate(() => ({ value: document.getElementById('dir').value, saved: window.__browseSaved, enabled: !document.getElementById('browsedir').disabled })); };
  answer = null; const cancelled = await click();
  answer = '/picked/folder'; const picked = await click();
  await page.evaluate(v => { const d = document.getElementById('dir'); d.value = v; d.onchange = window.__browseSave; document.getElementById('close').click(); }, dir);
  await page.unroute('**/api/browse-folder');
  return { dir, asked: asked && asked.path, title: asked && asked.title, cancelKept: cancelled.value, used: picked.value,
           saved: cancelled.saved === 0 && picked.saved === 1, enabledAfter: picked.enabled };
}
// Options → Workspace: the list, the name field, the folder fields (hidden for the main workspace), and that a rename
// and a Browse for the save location post to the server. The workspaces and replies are faked, so config.json is left alone.
function workspaceFailures(w) {
  const f = [];
  if (w.options.join() !== 'Main,Test set') f.push(`Workspace: the list reads ${w.options.join()}`);
  if (w.selected !== 'w1') f.push('Workspace: the active workspace is not selected');
  if (w.name !== 'Test set') f.push(`Workspace: the name field reads ${w.name}`);
  if (!w.extraShown || !w.removeShown) f.push('Workspace: folder fields or Remove hidden for a second workspace');
  if (w.mainExtraShown || w.mainRemoveShown) f.push('Workspace: folder fields or Remove shown for the main workspace');
  if (w.placeholder !== '/home/u/downloads') f.push('Workspace: the save location does not show the Download folder when blank');
  if (!w.renamed || w.renamed.id !== 'w1' || w.renamed.name !== 'Renamed') f.push(`Workspace: rename posted ${JSON.stringify(w.renamed)}`);
  if (!w.browsed || !w.browsed.title) f.push('Workspace: Browse asked for no dialog title');
  if (!w.saved || w.saved.save_dir !== '/picked/out') f.push(`Workspace: Browse saved ${JSON.stringify(w.saved)}`);
  if (w.browseHeight !== w.dirBrowseHeight) f.push(`Workspace: Browse is ${w.browseHeight}px high, the Download folder's ${w.dirBrowseHeight}px`);
  if (w.theme !== 'sage') f.push(`Workspace: the colour theme reads ${w.theme}`);
  if (w.themeOptions !== w.allThemes + 1) f.push(`Workspace: the colour theme offers ${w.themeOptions} choices for ${w.allThemes} themes`);
  if (w.themeHeight !== w.themeSelectHeight) f.push(`Workspace: the colour theme is ${w.themeHeight}px high, the Name field's ${w.themeSelectHeight}px`);
  if (!w.themed || w.themed.id !== 'w1' || w.themed.theme !== 'oxblood') f.push(`Workspace: the colour theme posted ${JSON.stringify(w.themed)}`);
  if (w.appliedTheme !== 'oxblood') f.push(`Workspace: choosing a colour theme applied ${w.appliedTheme}`);
  return f;
}
async function reportWorkspaces(page) {
  const list = [{ id: 'main', name: 'Main', folder: '/app', save_dir: '', main: true },
    { id: 'w1', name: 'Test set', folder: '/app/workspaces/test', save_dir: '', theme: 'sage', main: false }];
  const fake = { active: 'w1', download_dir: '/home/u/downloads', list };
  let renamed = null, saved = null, browsed = null, themed = null;
  await page.route('**/api/workspaces/update', route => { const b = JSON.parse(route.request().postData());
    if ('name' in b) renamed = b; if ('save_dir' in b) saved = b; if ('theme' in b) themed = b;
    route.fulfill({ contentType: 'application/json', body: JSON.stringify(fake) }); });
  await page.route('**/api/browse-folder', route => { browsed = JSON.parse(route.request().postData());
    route.fulfill({ contentType: 'application/json', body: JSON.stringify({ path: '/picked/out' }) }); });
  const old = await page.evaluate(fake => { const old = state.server.workspaces; document.getElementById('gear').click();
    setServer({ workspaces: fake }); renderWorkspaces(); return old; }, fake);
  const shown = await page.evaluate(() => { const $ = id => document.getElementById(id), vis = el => el.offsetParent !== null;
    return { options: [...$('workspace').options].map(o => o.textContent), selected: $('workspace').value, name: $('workspacename').value,
      extraShown: vis($('workspaceextra')), removeShown: vis($('removeworkspace')), placeholder: $('workspacesave').placeholder,
      browseHeight: $('browseworkspacesave').offsetHeight, dirBrowseHeight: $('browsedir').offsetHeight,
      theme: $('workspacetheme').value, themeOptions: $('workspacetheme').options.length, allThemes: $('theme').options.length,
      themeHeight: $('workspacetheme').offsetHeight, themeSelectHeight: $('workspacename').offsetHeight }; });
  const browserTheme = await page.evaluate(() => document.documentElement.dataset.theme);
  await page.selectOption('#workspacetheme', 'oxblood'); await page.waitForTimeout(200);
  const appliedTheme = await page.evaluate(t => { const now = document.documentElement.dataset.theme; window.MondocraftTheme.set(t); return now; }, browserTheme);
  await page.fill('#workspacename', 'Renamed'); await page.press('#workspacename', 'Tab'); await page.waitForTimeout(200);
  await page.click('#browseworkspacesave'); await page.waitForTimeout(300);
  const main = await page.evaluate(fake => { setServer({ workspaces: { ...fake, active: 'main' } }); renderWorkspaces();
    const vis = el => el.offsetParent !== null;
    return { mainExtraShown: vis(document.getElementById('workspaceextra')), mainRemoveShown: vis(document.getElementById('removeworkspace')) }; }, fake);
  await page.evaluate(old => { setServer({ workspaces: old }); renderWorkspaces(); document.getElementById('workspacemsg').textContent = '';
    document.getElementById('close').click(); }, old);
  await page.unroute('**/api/workspaces/update'); await page.unroute('**/api/browse-folder');
  return { ...shown, ...main, renamed, saved, browsed, themed, appliedTheme };
}
// Transfer uses neutral replies and records writes. Catalogs and workspace configuration are left alone.
async function reportPromptTransfer(page, shotDir) {
  const failures=[],posts=[],check=(ok,msg)=>{if(!ok)failures.push('Transfer: '+msg)};
  const catalogs={main:[{key:'a',id:'a',kind:'image',text:'A bright dark harbor, no text'},
    {key:'b',id:'b',kind:'video',text:'A rotating ceramic bowl'},{key:'c',id:'c',kind:'3d',text:'A paper sculpture'}],w1:[]};
  const fake={active:'main',list:[{id:'main',name:'Main',main:true},{id:'w1',name:'Transfer set'}]};
  let damaged=false;
  await page.route('**/api/workspaces/prompts?*',route=>route.fulfill({status:damaged?400:200,
    json:damaged?{error:'Fixture catalog is damaged.'}:catalogs[new URL(route.request().url()).searchParams.get('id')]}));
  await page.route('**/api/prompts',route=>route.fulfill({json:catalogs.main}));
  await page.route('**/api/workspaces/transfer',route=>{const b=route.request().postDataJSON();posts.push(b);
    const src=catalogs[b.source],dst=catalogs[b.destination],moved=[];
    for(const p of src)if(b.keys.includes(p.key)&&!dst.some(d=>d.key===p.key)){dst.push(p);moved.push(p.key)}
    if(b.mode==='move')catalogs[b.source]=src.filter(p=>!moved.includes(p.key));
    return route.fulfill({json:{transferred:moved.length,skipped:b.keys.length-moved.length,mode:b.mode}})});
  await page.evaluate(selectInPage,['gpt2',null]);
  const old=await page.evaluate(fake=>{const old={workspaces:state.server.workspaces,prompts:state.allPrompts,prompt:document.getElementById('prompt').value};
    document.getElementById('prompt').value='A neutral draft kept during transfer';window.transferPageMarker=true;
    setServer({workspaces:fake});renderWorkspaces();document.getElementById('gear').click();return old},fake);
  try{
    await expandSections(page,'options-prompts');
    check(await page.locator('#openprompttransfer').evaluate(el=>el.offsetHeight)===await page.locator('#openpromptviewer').evaluate(el=>el.offsetHeight),'button size differs from View and edit');
    await page.click('#openprompttransfer');await page.waitForSelector('#ptlist input');
    const actions=()=>page.evaluate(()=>['ptcopy','ptmove'].map(id=>{const b=document.getElementById(id);return b.textContent+(b.disabled?' (off)':'')}).join(' | '));
    const allBox=()=>page.evaluate(()=>{const c=document.getElementById('ptall');return c.disabled?'off':c.indeterminate?'some':c.checked?'all':'none'});
    check(await actions()==='Copy (off) | Move (off)','actions enabled without a selection: '+await actions());
    check(!await page.locator('#ptmode').count()&&!await page.locator('#ptnone').count(),'old mode menu or Clear all still present');
    check(await page.inputValue('#ptsource')==='main'&&await page.inputValue('#ptdestination')==='w1','wrong source or destination');
    check(!await page.locator('#ptdestination option[value=main]').count(),'destination offers the source');
    const heights=await page.evaluate(()=>['ptcopy','ptmove','ptclose'].map(id=>document.getElementById(id).offsetHeight));
    check(heights.every(h=>h===heights[0]),'action buttons differ in height: '+heights);
    await page.fill('#ptsearch','dark harbor');check(await page.locator('#ptlist input').count()===1,'search did not filter');
    await page.check('#ptlist input');
    check(await actions()==='Copy 1 prompt | Move 1 prompt'&&await allBox()==='all','one ticked row: '+await actions()+' / '+await allBox());
    await page.click('#ptcopy');
    await page.waitForFunction(()=>document.getElementById('ptmsg').textContent==='Copied 1 prompt.');
    check(JSON.stringify(posts[0])===JSON.stringify({source:'main',destination:'w1',mode:'copy',keys:['a']}),'wrong selected-copy request');
    check(await page.evaluate(()=>document.getElementById('prompttransfer').contains(document.activeElement)),'focus left the dialog after Copy');
    await page.fill('#ptsearch','absent words');
    check(await page.textContent('#ptlist')==='No matching prompts.'&&await allBox()==='off','empty search result: '+await page.textContent('#ptlist'));
    await page.fill('#ptsearch','');await page.check('#ptall');
    check(await page.textContent('#ptmsg')==='','last result stayed after a new selection');
    check(await page.locator('#ptcount').textContent()==='3 selected · 3 prompts'&&await actions()==='Copy 3 prompts | Move 3 prompts','Select all: '+await actions());
    await page.fill('#ptsearch','dark harbor');await page.uncheck('#ptall');await page.fill('#ptsearch','');
    check(await page.locator('#ptcount').textContent()==='2 selected · 3 prompts'&&await allBox()==='some','select-all changed hidden rows or lost its partial state: '+await allBox());
    await page.focus('#ptall');await page.keyboard.press('Space');
    check(await allBox()==='all'&&await page.locator('#ptcount').textContent()==='3 selected · 3 prompts','Space on a partial select-all did not select every row');
    if(shotDir){fs.mkdirSync(shotDir,{recursive:true});await page.screenshot({path:path.join(shotDir,'prompt-transfer.png')})}
    // A phone over the network address: the dialog and its buttons fit without sideways scrolling.
    await page.setViewportSize({width:380,height:760});
    const narrow=await page.evaluate(()=>{const d=document.getElementById('prompttransfer'),r=d.getBoundingClientRect();
      return {scroll:d.scrollWidth<=d.clientWidth,fit:['ptcopy','ptmove','ptclose'].every(id=>{const b=document.getElementById(id).getBoundingClientRect();return b.left>=r.left&&b.right<=r.right})}});
    if(shotDir)await page.screenshot({path:path.join(shotDir,'prompt-transfer-narrow.png')});
    await page.setViewportSize({width:1400,height:900});
    check(narrow.scroll&&narrow.fit,'narrow dialog overflows: '+JSON.stringify(narrow));
    await page.click('#ptmove');
    await page.waitForFunction(()=>document.getElementById('ptmsg').textContent==='Moved 2 prompts. Skipped 1 prompt already saved in the destination.');
    check([...posts[1].keys].sort().join()==='a,b,c'&&posts[1].mode==='move','wrong whole-catalog move request');
    check(await page.locator('#ptlist input').count()===1,'source did not refresh');
    check(await page.evaluate(()=>state.allPrompts.length===1&&state.allPrompts[0].id==='a'),'active list did not refresh');
    check(await page.evaluate(()=>window.transferPageMarker&&document.getElementById('prompt').value==='A neutral draft kept during transfer'),'lost working draft or reloaded page');
    await page.selectOption('#ptsource','w1');await page.waitForFunction(()=>document.querySelectorAll('#ptlist input').length===3);
    check(await page.inputValue('#ptdestination')==='main'&&await actions()==='Copy (off) | Move (off)','source change did not reset selection and destination');
    damaged=true;await page.selectOption('#ptsource','main');
    await page.waitForFunction(()=>document.getElementById('ptmsg').textContent==='Fixture catalog is damaged.');
    check(await actions()==='Copy (off) | Move (off)'&&!await page.locator('#ptlist input').count(),'failed load left stale selections');
    const r=await page.locator('#prompttransfer').boundingBox(),inside={x:r.x+3,y:r.y+3},outside={x:r.x-10,y:r.y+3};
    await page.mouse.click(inside.x,inside.y);check(await page.locator('#prompttransfer').evaluate(el=>el.open),'padding click closed dialog');
    await page.mouse.move(inside.x,inside.y);await page.mouse.down();await page.mouse.move(outside.x,outside.y);await page.mouse.up();
    check(await page.locator('#prompttransfer').evaluate(el=>el.open),'inside-to-outside drag closed dialog');
    await page.mouse.click(outside.x,outside.y);
    check(!await page.locator('#prompttransfer').evaluate(el=>el.open)&&await page.isVisible('#modal'),'outside click did not dismiss only transfer');
    damaged=false;await page.click('#openprompttransfer');await page.waitForSelector('#ptlist input');await page.keyboard.press('Escape');
    check(!await page.locator('#prompttransfer').evaluate(el=>el.open)&&await page.isVisible('#modal'),'Escape closed Options');
    await page.evaluate(fake=>{setServer({workspaces:{...fake,list:[fake.list[0]]}});renderWorkspaces()},fake);
    check(await page.isDisabled('#openprompttransfer'),'offered without another workspace');
  }finally{
    await page.evaluate(old=>{document.getElementById('prompttransfer').close();setServer({workspaces:old.workspaces});renderWorkspaces();setPrompts(old.prompts);
      document.getElementById('prompt').value=old.prompt;document.getElementById('close').click();delete window.transferPageMarker},old);
    await page.unroute('**/api/workspaces/prompts?*');await page.unroute('**/api/workspaces/transfer');await page.unroute('**/api/prompts');
  }
  return failures;
}
// Options → Backup: Back up asks for an optional password (repeated before it can be used) and posts it; Restore
// asks before replacing the current files, sends the chosen file and asks for the password when the server says the zip is protected; Escape in the dialog
// leaves Options open. Both replies are faked, so no zip is written and no file is restored.
function backupFailures(b) {
  const f = [];
  if (!b.saveOrder) f.push('Backup: Save with password must appear before Save without password');
  if (!b.opened || b.title !== 'Back up') f.push(`Backup: the password dialog did not open (${b.title})`);
  if (!b.disabledEmpty || !b.disabledMismatch || b.disabledMatch) f.push('Backup: Save with password is not enabled only when both passwords match');
  if (!b.posted || b.posted.password !== 'pw1') f.push(`Backup: posted ${JSON.stringify(b.posted)}`);
  if (!b.plain || 'password' in b.plain) f.push(`Backup: Save without password posted ${JSON.stringify(b.plain)}`);
  if (!b.msg.includes('/picked/mondocraft-backup.zip')) f.push(`Backup: the message reads ${b.msg}`);
  if (!b.optionsAfterEscape) f.push('Backup: Escape in the password dialog closed Options');
  if (b.confirmText !== 'Restore b.zip? Your current settings and saved prompts will be overwritten.') f.push(`Backup: Restore asked ${b.confirmText}`);
  if (b.sentAfterCancel !== 0) f.push('Backup: cancelling the Restore question still sent the zip');
  if (b.restoreTitle !== 'Restore' || b.restoreRepeatShown || b.restoreNoPassShown) f.push('Backup: the restore password dialog shows backup controls');
  if (b.restoreHeader !== 'pw%C3%A92') f.push(`Backup: restore sent the password header ${b.restoreHeader}`);
  if (b.wrongMsg !== 'Wrong password.') f.push(`Backup: a wrong password reads ${b.wrongMsg}`);
  for (const e of b.archiveErrors || []) if (e.actual !== e.expected) f.push(`Backup: untranslated archive error ${e.message}: ${e.actual}`);
  if (b.buttonHeight !== b.browseHeight) f.push(`Backup: the buttons are ${b.buttonHeight}px high, Browse ${b.browseHeight}px`);
  return f;
}
async function reportBackup(page) {
  const posts = [], headers = []; let archiveError = null;
  await page.route('**/api/backup', route => { posts.push(JSON.parse(route.request().postData()));
    route.fulfill({ contentType: 'application/json', body: JSON.stringify({ path: '/picked/mondocraft-backup.zip' }) }); });
  await page.route('**/api/backup/restore', route => { const h = route.request().headers()['x-backup-password'];
    headers.push(h); route.fulfill({ status: 400, contentType: 'application/json',
      body: JSON.stringify(archiveError ? {error: archiveError} : { error: 'x', password: h ? 'wrong' : 'needed' }) }); });
  const $ = (id, js) => page.evaluate(([id, js]) => { const el = document.getElementById(id); return new Function('el', 'return ' + js)(el); }, [id, js]);
  await page.evaluate(() => document.getElementById('gear').click());
  await page.click('#makebackup');
  const r = { opened: await $('backuppass', 'el.open'), title: await $('backuppasstitle', 'el.textContent'),
    disabledEmpty: await $('backuppassok', 'el.disabled'),
    saveOrder: await $('backuppassok', "!!(el.compareDocumentPosition(document.getElementById('backupnopass')) & Node.DOCUMENT_POSITION_FOLLOWING)") };
  await page.fill('#backuppassword', 'pw1'); await page.fill('#backuppassword2', 'pw');
  r.disabledMismatch = await $('backuppassok', 'el.disabled');
  await page.fill('#backuppassword2', 'pw1'); r.disabledMatch = await $('backuppassok', 'el.disabled');
  await page.click('#backuppassok'); await page.waitForTimeout(300);
  r.posted = posts[0]; r.msg = await $('backupmsg', 'el.textContent');
  await page.click('#makebackup'); await page.press('#backuppassword', 'Escape'); await page.waitForTimeout(100);
  r.optionsAfterEscape = await $('modal', "getComputedStyle(el).display==='flex'") && !(await $('backuppass', 'el.open'));
  await page.click('#makebackup'); await page.click('#backupnopass'); await page.waitForTimeout(300); r.plain = posts[1];
  const pickZip = () => page.setInputFiles('#restorefile', { name: 'b.zip', mimeType: 'application/zip', buffer: Buffer.from('PK') });
  page.once('dialog', d => { r.confirmText = d.message(); d.dismiss(); });
  await pickZip(); await page.waitForTimeout(300);
  r.sentAfterCancel = headers.length;
  await page.evaluate(() => { document.getElementById('restorefile').value = ''; });
  page.once('dialog', d => d.accept());
  await pickZip(); await page.waitForTimeout(300);
  r.restoreTitle = await $('backuppasstitle', 'el.textContent');
  r.restoreRepeatShown = await $('backuppassword2', 'el.offsetParent!==null'); r.restoreNoPassShown = await $('backupnopass', 'el.offsetParent!==null');
  await page.fill('#backuppassword', 'pwé2'); await page.click('#backuppassok'); await page.waitForTimeout(300);
  r.restoreHeader = headers[1]; r.wrongMsg = await $('backuppassmsg', 'el.textContent');
  await page.click('#backuppasscancel');
  r.buttonHeight = await $('makebackup', 'el.offsetHeight'); r.browseHeight = await $('browsedir', 'el.offsetHeight');
  const strings = JSON.parse(fs.readFileSync(path.join(ROOT, 'locales/de.json'), 'utf8'));
  r.archiveErrors = [];
  await page.evaluate(strings => Core.setLanguage('de', strings), strings);
  try {
    for (const message of ['Another archive restore or import is running. Try again when it finishes.',
      'The archive could not be staged: Disk full: /picked/archive.zip.',
      'Invalid JSON.', 'Incomplete JSON.', 'Invalid JSON value.', 'Invalid JSON number.',
      'Invalid JSON object key.', 'Extra JSON data.']) {
      archiveError = message;
      await page.evaluate(() => restoreBackup(''));
      const expected = message.startsWith('The archive could not be staged: ')
        ? strings['The archive could not be staged: {error}.'].replace('{error}', 'Disk full: /picked/archive.zip') : strings[message];
      const actual = await page.textContent('#backupmsg');
      r.archiveErrors.push({ message, expected, actual });
    }
  } finally { await page.evaluate(() => Core.setLanguage('en-US')); }

  await page.evaluate(() => { document.getElementById('backupmsg').textContent = ''; document.getElementById('close').click(); });
  await page.unroute('**/api/backup'); await page.unroute('**/api/backup/restore');
  return r;
}
// Options → Prompt catalog → Workspace → Export: posts the shown workspace's id and the "Include downloads" box (off by
// default) and shows where the zip went, in the Back up message style. The reply is faked, so no zip is written.
async function reportWorkspaceExport(page) {
  const posts = [];
  await page.route('**/api/workspaces/export', route => { posts.push(JSON.parse(route.request().postData()));
    route.fulfill({ contentType: 'application/json', body: JSON.stringify({ path: '/picked/mondocraft-workspace.zip' }) }); });
  try {
    await page.evaluate(() => document.getElementById('gear').click());
    await expandSections(page, 'options-prompts');
    const r = await page.evaluate(() => ({ id: Core.workspaceView(state.server.workspaces).id,
      unticked: !document.getElementById('exportdownloads').checked,
      height: document.getElementById('exportworkspace').offsetHeight, newHeight: document.getElementById('newworkspace').offsetHeight }));
    await page.click('#exportworkspace'); await page.waitForTimeout(200);
    r.first = posts[0]; r.msg = await page.textContent('#workspacemsg');
    await page.check('#exportdownloads'); await page.click('#exportworkspace'); await page.waitForTimeout(200);
    r.second = posts[1];
    return r;
  } finally {
    await page.evaluate(() => { document.getElementById('exportdownloads').checked = false; document.getElementById('workspacemsg').textContent = '';
      document.getElementById('close').click(); });
    await page.unroute('**/api/workspaces/export');
  }
}
function workspaceExportFailures(r) {
  const f = [];
  if (!r.unticked) f.push('Workspace export: Include downloads is ticked by default');
  if (!r.first || r.first.id !== r.id || r.first.downloads !== false) f.push(`Workspace export: posted ${JSON.stringify(r.first)}`);
  if (!r.second || r.second.downloads !== true) f.push(`Workspace export: with Include downloads posted ${JSON.stringify(r.second)}`);
  if (r.msg !== 'Saved to /picked/mondocraft-workspace.zip.') f.push(`Workspace export: the message reads ${r.msg}`);
  if (r.height !== r.newHeight) f.push(`Workspace export: Export is ${r.height}px high, New ${r.newHeight}px`);
  return f;
}
// Options → Prompt catalog → Workspace → Import: the button opens the file dialog; a picked zip opens the import dialog
// with "Add as new workspace" chosen and a blank folder. Import posts the file's bytes with the mode and folder; an error
// stays in the dialog; padding clicks and inside-out drags keep it open, an outside click or Escape closes only it. A
// success reloads into the new workspace and reopens Options with "Imported …". Replace hides the folder, shows a
// workspace menu set to the open workspace and posts its id; replacing the open workspace closes the dialog, says
// "Replaced …" and fetches its saved prompts again without a page reload. Update posts the target with Include
// downloads, keeps the dialog open with the added and skipped counts and fetches the saved prompts again. The row
// reads Export, Import, Include downloads (the box serves both buttons). Replies are faked on a fresh page.
async function reportWorkspaceImport(cfg, browser) {
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } }); await quietAnnouncements(page);
  const posts = []; let fail = true, promptFetches = 0;
  await page.route('**/api/browse-folder', route => route.fulfill({ json: { path: '/picked/team' } }));
  await page.route('**/api/folders?*', route => route.fulfill({ json: { path: '/picked/team', parent: '/picked', folders: [] } }));
  await page.route('**/api/workspaces/import?*', async route => { const u = new URL(route.request().url()), mode = u.searchParams.get('mode');
    const downloads = u.searchParams.get('downloads');
    if (mode === 'replace' || mode === 'update') { posts.push({ mode, target: u.searchParams.get('target'), folder: u.searchParams.get('folder'), downloads, size: route.request().postDataBuffer()?.length });
      const ws = await page.evaluate(() => state.server.workspaces);
      return route.fulfill({ json: { ...ws, imported: mode === 'update' ? { name: 'Main', added: 1, skipped: 2, outputs: 0, mode } : { name: 'Main', prompts: 2, outputs: 0, mode } } }); }
    posts.push({ mode, folder: u.searchParams.get('folder'), downloads, size: route.request().postDataBuffer()?.length });
    route.fulfill(fail ? { status: 400, json: { error: 'The file is not a Mondocraft workspace zip.' } }
      : { json: { imported: { name: 'Shared set', prompts: 2, outputs: 0, mode } } }); });
  await page.route('**/api/prompts', route => { promptFetches++; route.continue(); });
  const r = { pageErrors: [] };
  page.on('pageerror', e => r.pageErrors.push(String(e)));
  try {
    await page.goto(cfg.url); await page.waitForFunction(() => state.server.workspaces && document.getElementById('gear')?.onclick);
    await page.click('#gear'); await expandSections(page, 'options-prompts');
    r.heights = await page.evaluate(() => ['importworkspace', 'exportworkspace'].map(id => document.getElementById(id).offsetHeight));
    r.order = await page.evaluate(() => [...document.getElementById('exportworkspace').parentElement.children].filter(e => e.offsetWidth)
      .map(e => e.id || e.querySelector('input')?.id));
    const chooser = page.waitForEvent('filechooser'); await page.click('#importworkspace');
    await (await chooser).setFiles({ name: 'shared.zip', mimeType: 'application/zip', buffer: Buffer.from('PK fixture bytes') });
    await page.waitForFunction(() => document.getElementById('wsimport').open);
    r.opened = await page.evaluate(() => ({ file: document.getElementById('wsimportfile').textContent, mode: document.getElementById('wsimportmode').value,
      modeText: document.getElementById('wsimportmode').selectedOptions[0].textContent, folder: document.getElementById('wsimportfolder').value }));
    await page.click('#browsewsimportfolder');
    await page.waitForFunction(() => document.getElementById('wsimportfolder').value === '/picked/team' && !document.getElementById('browsewsimportfolder').disabled);
    r.nativeFolder = await page.evaluate(() => ({ path: document.getElementById('wsimportfolder').value,
      error: document.getElementById('wsimportmsg').textContent, open: document.getElementById('wsimport').open }));
    r.nativeFolder.posts = posts.length;
    await page.click('#wsimportok');
    await page.waitForFunction(() => document.getElementById('wsimportmsg').textContent);
    r.error = await page.textContent('#wsimportmsg'); r.openAfterError = await page.evaluate(() => document.getElementById('wsimport').open);
    // Exercise the upload response path in a translated locale, without importing anything.
    let archiveError;
    const errorRoute = route => route.fulfill({ status: 400, json: { error: archiveError } });
    const strings = JSON.parse(fs.readFileSync(path.join(ROOT, 'locales/de.json'), 'utf8'));
    await page.route('**/api/workspaces/import?*', errorRoute);
    await page.evaluate(strings => Core.setLanguage('de', strings), strings);
    r.archiveErrors = [];
    try {
      for (const message of ['Another archive restore or import is running. Try again when it finishes.',
        'The archive could not be staged: Disk full: /picked/archive.zip.',
        'Invalid JSON.', 'Incomplete JSON.', 'Invalid JSON value.', 'Invalid JSON number.',
        'Invalid JSON object key.', 'Extra JSON data.']) {
        archiveError = message;
        const expected = message.startsWith('The archive could not be staged: ')
          ? strings['The archive could not be staged: {error}.'].replace('{error}', 'Disk full: /picked/archive.zip') : strings[message];
        await page.click('#wsimportok');
        await page.waitForFunction(expected => document.getElementById('wsimportmsg').textContent === expected, expected);
        r.archiveErrors.push(await page.textContent('#wsimportmsg'));
      }
    } finally {
      await page.unroute('**/api/workspaces/import?*', errorRoute);
      await page.evaluate(() => Core.setLanguage('en-US'));
    }

    const box = await page.locator('#wsimport').boundingBox(), inside = { x: box.x + 3, y: box.y + 3 }, outside = { x: box.x - 10, y: box.y + 3 };
    await page.mouse.click(inside.x, inside.y); r.paddingKeeps = await page.evaluate(() => document.getElementById('wsimport').open);
    await page.mouse.move(inside.x, inside.y); await page.mouse.down(); await page.mouse.move(outside.x, outside.y); await page.mouse.up();
    r.dragKeeps = await page.evaluate(() => document.getElementById('wsimport').open);
    await page.mouse.click(outside.x, outside.y);
    r.outsideCloses = await page.evaluate(() => !document.getElementById('wsimport').open && getComputedStyle(document.getElementById('modal')).display !== 'none');
    const pick = async () => { const c = page.waitForEvent('filechooser'); await page.click('#importworkspace');
      await (await c).setFiles({ name: 'shared.zip', mimeType: 'application/zip', buffer: Buffer.from('PK fixture bytes') });
      await page.waitForFunction(() => document.getElementById('wsimport').open); };
    await pick(); await page.keyboard.press('Escape');
    r.escapeCloses = await page.evaluate(() => !document.getElementById('wsimport').open && getComputedStyle(document.getElementById('modal')).display !== 'none');
    fail = false;
    await pick(); await page.evaluate(() => setServer({ client: { local: false } }));
    await page.click('#browsewsimportfolder'); await page.waitForFunction(() => document.getElementById('folderpicker').style.display === 'flex');
    await page.click('#folderpickeruse');
    r.remoteFolder = await page.evaluate(() => ({ path: document.getElementById('wsimportfolder').value,
      error: document.getElementById('wsimportmsg').textContent, open: document.getElementById('wsimport').open,
      pickerClosed: document.getElementById('folderpicker').style.display === 'none' }));
    r.remoteFolder.posts = posts.length;
    await page.evaluate(() => setServer({ client: { local: true } }));
    await Promise.all([page.waitForEvent('load'), page.click('#wsimportok')]);
    await page.waitForFunction(() => document.getElementById('workspacemsg')?.textContent);
    r.after = await page.evaluate(() => ({ msg: document.getElementById('workspacemsg').textContent,
      options: getComputedStyle(document.getElementById('modal')).display !== 'none' }));
    await page.evaluate(() => { window.__noReload = true; document.getElementById('workspacemsg').textContent = ''; });
    await pick(); await page.selectOption('#wsimportmode', 'replace');
    const rows = () => page.evaluate(() => { const $ = id => document.getElementById(id), sel = $('wsimporttarget');
      return { target: !$('wsimporttargetrow').hidden && $('wsimporttargetrow').offsetHeight > 0, folder: $('wsimportfolderrow').offsetHeight > 0,
        value: sel.value, active: state.server.workspaces.active, options: sel.options.length, list: state.server.workspaces.list.length }; });
    r.replaceRows = await rows(); await page.selectOption('#wsimportmode', 'new'); r.newRows = await rows();
    await page.selectOption('#wsimportmode', 'replace'); promptFetches = 0;
    await page.click('#wsimportok');
    await page.waitForFunction(() => document.getElementById('workspacemsg').textContent);
    r.replaced = await page.evaluate(() => ({ msg: document.getElementById('workspacemsg').textContent, dialog: document.getElementById('wsimport').open,
      options: getComputedStyle(document.getElementById('modal')).display !== 'none', sameDocument: window.__noReload === true }));
    for (let i = 0; i < 40 && !promptFetches; i++) await page.waitForTimeout(50); r.replaced.promptFetches = promptFetches;
    await page.evaluate(() => { document.getElementById('workspacemsg').textContent = ''; });
    await page.check('#exportdownloads'); await pick(); await page.selectOption('#wsimportmode', 'update');
    r.updateRows = await rows(); promptFetches = 0; await page.click('#wsimportok');
    await page.waitForFunction(() => document.getElementById('wsimportmsg').textContent);
    r.updated = await page.evaluate(() => ({ msg: document.getElementById('wsimportmsg').textContent, dialog: document.getElementById('wsimport').open,
      sameDocument: window.__noReload === true }));
    for (let i = 0; i < 40 && !promptFetches; i++) await page.waitForTimeout(50); r.updated.promptFetches = promptFetches;
    r.posts = posts;
  } finally { await page.close(); }
  return r;
}
function workspaceImportFailures(r) {
  const f = [], want = { mode: 'new', folder: '/picked/team', downloads: '0', size: 16 };
  if (r.pageErrors?.length) f.push(`Workspace import: page errors ${r.pageErrors.join('; ')}`);
  if (JSON.stringify(r.nativeFolder) !== JSON.stringify({ path: '/picked/team', error: '', open: true, posts: 0 }))
    f.push(`Workspace import: native folder selection ${JSON.stringify(r.nativeFolder)}`);
  if (JSON.stringify(r.remoteFolder) !== JSON.stringify({ path: '/picked/team', error: '', open: true, pickerClosed: true, posts: 1 }))
    f.push(`Workspace import: paired-device folder selection ${JSON.stringify(r.remoteFolder)}`);
  if (!r.heights || r.heights[0] !== r.heights[1]) f.push(`Workspace import: Import and Export heights differ: ${r.heights}`);
  if (JSON.stringify(r.order) !== JSON.stringify(['exportworkspace', 'importworkspace', 'exportdownloads']))
    f.push(`Workspace import: the Export/Import row reads ${JSON.stringify(r.order)}; Include downloads belongs after both buttons`);
  if (JSON.stringify(r.opened) !== JSON.stringify({ file: 'shared.zip', mode: 'new', modeText: 'Add as new workspace', folder: '' }))
    f.push(`Workspace import: the dialog opened with ${JSON.stringify(r.opened)}`);
  if (!r.posts || JSON.stringify(r.posts[0]) !== JSON.stringify(want) || JSON.stringify(r.posts[1]) !== JSON.stringify(want))
    f.push(`Workspace import: posted ${JSON.stringify(r.posts)}`);
  if (r.error !== 'The file is not a Mondocraft workspace zip.' || !r.openAfterError) f.push(`Workspace import: error shown as ${r.error}`);
  if (!r.paddingKeeps || !r.dragKeeps) f.push('Workspace import: a padding click or inside-out drag closed the dialog');
  if (!r.outsideCloses || !r.escapeCloses) f.push('Workspace import: an outside click or Escape did not close only the dialog');
  if (!r.after || r.after.msg !== 'Imported Shared set.' || !r.after.options) f.push(`Workspace import: after import ${JSON.stringify(r.after)}`);
  const rr = r.replaceRows, nr = r.newRows;
  if (!rr || !rr.target || rr.folder || rr.value !== rr.active || rr.options !== rr.list)
    f.push(`Workspace import: Replace shows ${JSON.stringify(rr)}`);
  if (!nr || nr.target || !nr.folder) f.push(`Workspace import: back on Add as new workspace shows ${JSON.stringify(nr)}`);
  const rp = r.posts && r.posts[2];
  if (!rp || rp.mode !== 'replace' || rp.target !== (rr && rr.active) || rp.folder !== null || rp.downloads !== '0' || rp.size !== 16)
    f.push(`Workspace import: Replace posted ${JSON.stringify(rp)}`);
  if (!r.replaced || r.replaced.msg !== 'Replaced Main.' || r.replaced.dialog || !r.replaced.options || !r.replaced.sameDocument || r.replaced.promptFetches < 1)
    f.push(`Workspace import: after Replace ${JSON.stringify(r.replaced)}`);
  const ur = r.updateRows, up = r.posts && r.posts[3];
  if (!ur || !ur.target || ur.folder) f.push(`Workspace import: Update shows ${JSON.stringify(ur)}`);
  if (!up || up.mode !== 'update' || up.target !== (ur && ur.active) || up.downloads !== '1' || up.size !== 16)
    f.push(`Workspace import: Update posted ${JSON.stringify(up)}`);
  if (!r.updated || r.updated.msg !== 'Updated Main. Added 1 prompt. Skipped 2 prompts already saved in the destination.' || !r.updated.dialog
      || !r.updated.sameDocument || r.updated.promptFetches < 1) f.push(`Workspace import: after Update ${JSON.stringify(r.updated)}`);
  return f;
}
// Options → Saved prompts → View and edit: the dialog lists every prompt of the model's kind whole; Edit opens a text box
// whose Save posts only the id and the new text; Escape in the box ends the edit and leaves the dialog open; Escape then
// closes the dialog and leaves Options open; outside clicks and Close do the same, while inside clicks and drags from
// inside to outside keep it open. Remove posts the id and offers Undo. Search and replace marks and ticks
// every match, posts only the ticked ids and offers Undo. Replies are faked, so no file changes.
function promptViewerFailures(v) {
  const f = [];
  if (!v.opened || v.rows !== 2) f.push(`Saved prompts viewer: did not open with both image prompts (${v.opened}, ${v.rows})`);
  if (v.firstText !== 'a red door,\nno doors at all') f.push(`Saved prompts viewer: shows ${JSON.stringify(v.firstText)}`);
  if (v.boxText !== 'a red door,\nno doors at all') f.push(`Saved prompts viewer: the edit box holds ${JSON.stringify(v.boxText)}`);
  if (!v.escKeptDialog || v.boxAfterEsc) f.push('Saved prompts viewer: Escape in the edit box did not just end the edit');
  if (JSON.stringify(v.posted) !== JSON.stringify({ id: 'pv1', text: 'a red door, no doors at all, wide open' })) f.push(`Saved prompts viewer: Save posted ${JSON.stringify(v.posted)}`);
  if (v.savedText !== 'a red door, no doors at all, wide open') f.push(`Saved prompts viewer: after Save the row reads ${JSON.stringify(v.savedText)}`);
  if (JSON.stringify(v.deleted) !== JSON.stringify({ id: 'pv2' }) || !v.undoShown) f.push(`Saved prompts viewer: Remove posted ${JSON.stringify(v.deleted)}, undo ${v.undoShown}`);
  const rp = v.replace || {};
  if (rp.marks !== 4 || rp.picks !== 3 || rp.barHidden !== false || rp.before !== 'Replace in 3 prompts') f.push(`Saved prompts viewer: search for door showed ${JSON.stringify(rp)}`);
  if (rp.afterUntick !== 'Replace in 2 prompts' || rp.afterClear !== 'Replace in 0 prompts' || rp.afterTickAll !== 'Replace in 3 prompts') f.push(`Saved prompts viewer: ticks gave ${rp.afterUntick} / ${rp.afterClear} / ${rp.afterTickAll}`);
  if (JSON.stringify(rp.posted) !== JSON.stringify({ kind: 'image', find: 'door', replace: 'gate', ids: ['pv1', 'pv4'] })) f.push(`Saved prompts viewer: Replace posted ${JSON.stringify(rp.posted)}`);
  if (rp.msg || rp.undoText !== '↩ Undo replace in 2 prompts') f.push(`Saved prompts viewer: after Replace the message reads ${JSON.stringify(rp.msg)}, undo ${JSON.stringify(rp.undoText)}`);
  if (!rp.undoPosted || rp.undoPosted.changed?.length !== 2 || rp.undoLeft) f.push(`Saved prompts viewer: Undo replace posted ${JSON.stringify(rp.undoPosted)}`);
  if (rp.replaceHeight !== rp.searchHeight) f.push(`Saved prompts viewer: the Replace field is ${rp.replaceHeight}px high, the search ${rp.searchHeight}px`);
  if (!v.closedKeptOptions) f.push('Saved prompts viewer: Escape closed Options too');
  if (!v.insideKeptDialog) f.push('Saved prompts viewer: an inside click closed the dialog');
  if (!v.dragKeptDialog) f.push('Saved prompts viewer: dragging from inside to outside closed the dialog');
  if (!v.outsideClosedKeptOptions || !v.outsideClearedList) f.push('Saved prompts viewer: outside click did not close and clean up only the top dialog');
  if (!v.buttonClosedKeptOptions) f.push('Saved prompts viewer: Close did not close only the top dialog');
  if (v.buttonHeight !== v.backupHeight) f.push(`Saved prompts viewer: View and edit is ${v.buttonHeight}px high, Back up ${v.backupHeight}px`);
  return f;
}
async function reportPromptViewer(page, shotDir) {
  const fake = [{ id: 'pv1', text: 'a red door,\nno doors at all', kind: 'image', model: 'gpt2', harvest: { folders: [] } },
    { id: 'pv2', text: 'a blue sky', kind: 'image', model: 'gpt2' }, { id: 'pv3', text: 'a slow pan', kind: 'video', model: '' }];
  let posted = null, deleted = null;
  await page.route('**/api/prompts/edit', route => { posted = JSON.parse(route.request().postData());
    route.fulfill({ contentType: 'application/json', body: JSON.stringify(fake.map(p => p.id === posted.id ? { ...p, text: posted.text } : p)) }); });
  await page.route('**/api/prompts/delete', route => { deleted = JSON.parse(route.request().postData());
    route.fulfill({ contentType: 'application/json', body: JSON.stringify(fake.filter(p => p.id !== deleted.id)) }); });
  const old = await page.evaluate(fake => { const m = document.getElementById('model'), old = { prompts: state.allPrompts, model: m.value };
    m.value = 'gpt2'; m.dispatchEvent(new Event('change')); setPrompts(fake); return old; }, fake);
  await page.evaluate(() => document.getElementById('gear').click());
  await page.click('#openpromptviewer');
  const r = await page.evaluate(() => ({ opened: document.getElementById('promptviewer').open, rows: document.querySelectorAll('#pvlist [data-vid]').length,
    firstText: document.querySelector('#pvlist .pvtext').textContent,
    buttonHeight: document.getElementById('openpromptviewer').offsetHeight, backupHeight: document.getElementById('makebackup').offsetHeight }));
  if (shotDir) await page.screenshot({ path: path.join(shotDir, 'prompt-viewer.png') });
  await page.click('[data-pvedit="pv1"]');
  r.boxText = await page.$eval('.pvedit', el => el.value);
  if (shotDir) await page.screenshot({ path: path.join(shotDir, 'prompt-viewer-edit.png') });
  await page.press('.pvedit', 'Escape'); await page.waitForTimeout(100);
  r.escKeptDialog = await page.evaluate(() => document.getElementById('promptviewer').open); r.boxAfterEsc = !!(await page.$('.pvedit'));
  await page.click('[data-pvedit="pv1"]');
  await page.fill('.pvedit', 'a red door, no doors at all, wide open');
  await page.click('[data-pvsave="pv1"]'); await page.waitForTimeout(300);
  r.posted = posted; r.savedText = await page.$eval('[data-vid="pv1"] .pvtext', el => el.textContent).catch(() => null);
  await page.click('[data-pvdel="pv2"]'); await page.waitForTimeout(300);
  r.deleted = deleted; r.undoShown = !!(await page.$('[data-pvundo]'));
  // Search and replace: every match marked and ticked; the button counts the ticked prompts it changes; the reply is faked.
  const many = [{ id: 'pv1', text: 'a red door, no doors at all', kind: 'image', model: 'gpt2' }, { id: 'pv4', text: 'an open door', kind: 'image', model: 'gpt2' },
    { id: 'pv5', text: 'a closed DOOR', kind: 'image', model: 'gpt2' }, { id: 'pv6', text: 'a blue sky', kind: 'image', model: 'gpt2' }];
  let replaced = null, undone = null;
  await page.route('**/api/prompts/replace', route => { replaced = JSON.parse(route.request().postData());
    const changed = [{ id: 'pv1', old: many[0].text, new: 'a red gate, no doors at all' }, { id: 'pv4', old: many[1].text, new: 'an open gate' }];
    route.fulfill({ contentType: 'application/json', body: JSON.stringify({ changed,
      prompts: many.map(p => { const c = changed.find(x => x.id === p.id); return c ? { ...p, text: c.new } : p; }) }) }); });
  await page.route('**/api/prompts/replace/undo', route => { undone = JSON.parse(route.request().postData());
    route.fulfill({ contentType: 'application/json', body: JSON.stringify(many) }); });
  await page.evaluate(many => setPrompts(many), many);
  await page.fill('#pvsearch', 'door');
  const bar = () => page.$eval('#pvdoreplace', el => el.textContent);
  const rp = await page.evaluate(() => ({ marks: document.querySelectorAll('#pvlist .pvtext mark').length, picks: document.querySelectorAll('#pvlist .pvpick:checked').length,
    barHidden: document.getElementById('pvreplacebar').hidden, replaceHeight: document.getElementById('pvreplace').offsetHeight, searchHeight: document.getElementById('pvsearch').offsetHeight }));
  await page.fill('#pvreplace', 'gate'); rp.before = await bar();
  if (shotDir) await page.screenshot({ path: path.join(shotDir, 'prompt-viewer-replace.png') });
  await page.click('[data-pvpick="pv5"]'); rp.afterUntick = await bar();
  await page.click('#pvclearall'); rp.afterClear = await bar();
  await page.click('#pvtickall'); rp.afterTickAll = await bar();
  await page.click('[data-pvpick="pv5"]');
  await page.click('#pvdoreplace'); await page.waitForTimeout(300);
  rp.posted = replaced; rp.msg = await page.$eval('#pvmsg', el => el.textContent);
  rp.undoText = await page.$eval('[data-pvundoreplace]', el => el.textContent).catch(() => null);
  await page.click('[data-pvundoreplace]'); await page.waitForTimeout(300);
  rp.undoPosted = undone; rp.undoLeft = !!(await page.$('[data-pvundoreplace]'));
  r.replace = rp;
  await page.fill('#pvsearch', ''); await page.fill('#pvreplace', '');
  await page.unroute('**/api/prompts/replace'); await page.unroute('**/api/prompts/replace/undo');
  await page.press('#pvsearch', 'Escape'); await page.waitForTimeout(100);
  r.closedKeptOptions = await page.evaluate(() => !document.getElementById('promptviewer').open && getComputedStyle(document.getElementById('modal')).display === 'flex');
  await page.click('#openpromptviewer');
  const box = await page.locator('#promptviewer').boundingBox();
  await page.mouse.click(box.x + 5, box.y + 5); // Padding targets the dialog, just like its backdrop.
  await page.click('#pvsearch');
  r.insideKeptDialog = await page.$eval('#promptviewer', el => el.open);
  await page.mouse.move(box.x + 5, box.y + 5); await page.mouse.down();
  await page.mouse.move(box.x - 10, box.y + 5); await page.mouse.up();
  r.dragKeptDialog = await page.$eval('#promptviewer', el => el.open);
  await page.mouse.click(box.x - 10, box.y + 5);
  await page.waitForFunction(() => !document.getElementById('promptviewer').open);
  r.outsideClosedKeptOptions = await page.$eval('#modal', el => getComputedStyle(el).display === 'flex');
  await page.waitForFunction(() => !document.getElementById('pvlist').children.length);
  r.outsideClearedList = await page.$eval('#pvlist', el => !el.children.length);
  await page.click('#openpromptviewer'); await page.click('#pvclose');
  r.buttonClosedKeptOptions = await page.evaluate(() => !document.getElementById('promptviewer').open && getComputedStyle(document.getElementById('modal')).display === 'flex');
  await page.evaluate(old => { const m = document.getElementById('model'); m.value = old.model; m.dispatchEvent(new Event('change'));
    setPrompts(old.prompts); document.getElementById('close').click(); }, old);
  await page.unroute('**/api/prompts/edit'); await page.unroute('**/api/prompts/delete');
  return r;
}
// A registered "Test" workspace (folder workspaces/test, as config.json holds it) reaches the Workspace list from the
// page's own /api/state reply, with the main workspace still active. The reply is the real one with a faked workspace
// list, so config.json is left alone.
function registeredTestFailures(r) {
  const f = [];
  if (!r.options.includes('Test')) f.push(`Workspace: the list does not offer Test (${r.options.join()})`);
  if (r.selected !== 'main') f.push(`Workspace: ${r.selected} is selected instead of the main workspace`);
  return f;
}
async function reportRegisteredTest(cfg, browser) {
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  await quietAnnouncements(page);
  await page.route('**/api/state', async route => {
    const res = await route.fetch(), body = await res.json(), dl = body.workspaces ? body.workspaces.download_dir : '';
    body.workspaces = { active: 'main', download_dir: dl, list: [{ id: 'main', name: 'Main', folder: '/app', save_dir: '', main: true },
      { id: 'test1', name: 'Test', folder: '/app/workspaces/test', save_dir: '/app/workspaces/test/downloads', main: false }] };
    route.fulfill({ response: res, json: body }); });
  await page.goto(cfg.url); await page.waitForFunction(() => state.server.workspaces);
  const r = await page.evaluate(() => { document.getElementById('gear').click(); const w = document.getElementById('workspace');
    return { options: [...w.options].map(o => o.textContent), selected: w.value }; });
  await page.close();
  return r;
}
/** Check the ratio chips and price with read-only estimate replies; Generate is never clicked. */
async function reportMultiAspect(page) {
  const model = 'bfl-flux2-pro';
  await page.route('**/api/estimate', route => {
    const b = route.request().postDataJSON();
    route.fulfill({contentType:'application/json', body:JSON.stringify({total_after_discount_usd: b.count * (b.aspect === '16:9' ? 0.2 : 0.1), note:'Test quote.'})});
  });
  const result = await page.evaluate(model => {
    const $ = id => document.getElementById(id), keys = ['aspect:', 'aspects:', 'multiaspect:'].map(x => x + model);
    window.__aspectOld = Object.fromEntries(keys.map(k => [k, localStorage.getItem(k)]));
    keys.forEach(k => localStorage.removeItem(k));selectInPage([model, null]);
    $('count').value = '2';$('count').dispatchEvent(new Event('change', {bubbles:true}));
    return {initial:[...$('aspects').querySelectorAll('.on')].map(c => c.dataset.a)};
  }, model);
  await page.waitForTimeout(800);result.singlePrice = await page.evaluate(() => document.getElementById('go').textContent);
  result.singleTitle = await page.$eval('#go', el => el.dataset.tooltip);
  Object.assign(result, await page.evaluate(() => {
    const $ = id => document.getElementById(id);$('multiaspect').click();
    const second = [...$('aspects').children].find(c => c.dataset.a === '16:9' && !c.classList.contains('on')) || [...$('aspects').children].find(c => !c.classList.contains('on'));
    second.click();return {multi:[...$('aspects').querySelectorAll('.on')].map(c => c.dataset.a)};
  }));
  await page.waitForTimeout(800);Object.assign(result, await page.evaluate(() => ({multiPrice: document.getElementById('go').textContent, multiTitle: document.getElementById('go').dataset.tooltip})));
  Object.assign(result, await page.evaluate(() => {
    const $ = id => document.getElementById(id);$('aspects').querySelector('.on').click();
    return {remaining:[...$('aspects').querySelectorAll('.on')].map(c => c.dataset.a)};
  }));
  await page.waitForTimeout(800);result.afterRemove = await page.evaluate(() => document.getElementById('go').textContent);
  Object.assign(result, await page.evaluate(model => {
    const $ = id => document.getElementById(id);$('aspects').querySelector('.on').click();
    const afterLastClick=[...$('aspects').querySelectorAll('.on')].map(c => c.dataset.a);
    selectInPage(['gpt2', null]);selectInPage([model, null]);
    const restored=[...$('aspects').querySelectorAll('.on')].map(c => c.dataset.a), remembered=$('multiaspect').checked;
    selectInPage(['seedream55-layers', null]);
    const noAspectVisible=getComputedStyle($('multiaspectbox')).display !== 'none';
    for(const [key, value] of Object.entries(window.__aspectOld))value===null?localStorage.removeItem(key):localStorage.setItem(key,value);
    patchIn('price',{cache:{}});
    return {afterLastClick, restored, remembered, noAspectVisible};
  }, model));
  await page.unroute('**/api/estimate');
  return result;
}
const versionFailures = v => [
  ...(/^Mondocraft v\d+\.\d+\.\d+$/.test(v.text) ? [] : [`version label reads "${v.text}"`]),
  ...(v.last ? [] : ['version label is not at the bottom of the creation panel']),
  ...(v.leftEdge <= 20 ? [] : [`version label is ${v.leftEdge}px from the panel's left edge`]),
  ...(v.href === 'https://github.com/hodgemann/Mondocraft' && v.target === '_blank'
    && (v.rel || '').split(/\s+/).includes('noopener') && (v.rel || '').split(/\s+/).includes('noreferrer') ? [] : ['version repository link attributes']),
  ...(v.inherited && v.sameSize ? [] : ['version link changed label styling, size or position']),
  ...(v.opened && v.noOpener && v.appKept ? [] : ['version link did not open separately and preserve the app']),
];
// Languages: a browser set to each locale gets that language on Automatic. Any page text still in English that the
// language translates is reported, along with the html lang/dir and the Generate button.
const LANGUAGE_CASES = [['de-DE', 'de', 'ltr'], ['ar-EG', 'ar', 'rtl'], ['sw-KE', 'sw', 'ltr'], ['en-NZ', 'en-GB', 'ltr']];
function reportLanguage() {
  const untranslated = [], walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n = walk.nextNode(); n; n = walk.nextNode()) {
    const s = n.nodeValue.trim();
    // Image/video provider choices stay in English; only 3D model choices are translated by optionsHTML.
    const rawProviderChoice = !Core.is3D(M()) && n.parentElement.closest('#opts option');
    if (s && !n.parentElement.closest('script,style') && !rawProviderChoice && Core.t(s) !== s) untranslated.push(s);
  }
  for (const el of document.querySelectorAll('[data-tooltip],[placeholder],[aria-label]'))
    for (const a of ['data-tooltip', 'placeholder', 'aria-label']) { const s = el.getAttribute(a); if (s && Core.t(s) !== s) untranslated.push(`${a}: ${s}`); }
  return { lang: document.documentElement.lang, dir: document.documentElement.dir, go: document.getElementById('go').textContent,
    menu: document.getElementById('language').selectedOptions[0]?.textContent, choices: document.getElementById('language').options.length,
    hidden: document.body.style.visibility === 'hidden', untranslated };
}
const languageFailures = (results, available) => Object.entries(results).flatMap(([tag, r]) => [
  ...(r.lang !== r.want ? [`${tag}: page language ${r.lang}, expected ${r.want}`] : []),
  ...(r.dir !== r.wantDir ? [`${tag}: direction ${r.dir}`] : []),
  ...(r.hidden ? [`${tag}: page left hidden`] : []),
  ...(r.untranslated.length ? [`${tag}: untranslated text: ${r.untranslated.slice(0, 5).join(' | ')}`] : []),
  ...(r.choices !== available + 1 ? [`${tag}: language menu has ${r.choices} entries`] : []),
]);
async function runLanguages(cfg, browser) {
  const results = {}, available = fs.readdirSync(path.join(ROOT, 'locales')).filter(f => f.endsWith('.json')).length + 1, errors = [];
  for (const [tag, want, wantDir] of LANGUAGE_CASES) {
    if (!fs.existsSync(path.join(ROOT, 'locales', want + '.json'))) continue;
    const context = await browser.newContext({ locale: tag, viewport: { width: 1400, height: 900 } });
    await quietAnnouncements(context); const page = await context.newPage();
    page.on('pageerror', e => errors.push(`${tag}: ${e}`));
    await page.goto(cfg.url); await page.waitForTimeout(1500);
    await page.evaluate(() => document.getElementById('gear').click());
    results[tag] = { want, wantDir, ...await page.evaluate(reportLanguage) };
    // Cover the translated 3D schema choices and help, alongside the normal image panel.
    for (const model of ['meshy-t2.5-text-to-3d', 'meshy-relief', 'meshy-n1-retexture']) {
      await page.evaluate(selectInPage, [model, null]);
      results[tag].untranslated.push(...(await page.evaluate(reportLanguage)).untranslated);
    }
    await page.evaluate(selectInPage, ['gpt2', null]);
    if (cfg.shotDir) { fs.mkdirSync(cfg.shotDir, { recursive: true }); await page.screenshot({ path: path.join(cfg.shotDir, `options-${want}.png`) });
      await page.evaluate(() => document.getElementById('close').click()); await page.screenshot({ path: path.join(cfg.shotDir, `panel-${want}.png`) }); }
    await context.close();
  }
  console.log('Languages:', JSON.stringify(Object.fromEntries(Object.entries(results).map(([k, r]) => [k, { ...r, untranslated: r.untranslated.length }]))));
  return [...languageFailures(results, available), ...errors.map(e => 'page error: ' + e)];
}
// A long prompt in a short prompt box, with a real scroll bar (this check's own browser shows scroll bars; the main one
// hides them): each @image mark in view must sit on its own tag's text in the box. The text under a mark's left edge is
// read from the textarea itself (caretPositionFromPoint), so the layer is checked against the box, not against a copy.
// Checked at the top, the middle and the bottom, after the box is made shorter and narrower, and after typing at the end.
async function reportPromptScroll() {
  clearSlots(); selectInPage(['gpt2', null]); fillSlotUrl(0);
  const t = document.getElementById('prompt'), hl = document.getElementById('prompthl'), wrap = document.getElementById('promptwrap');
  const before = t.value, frame = () => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
  const setPrompt = v => { t.value = v; t.dispatchEvent(new Event('input', { bubbles: true })); };
  const words = ['a misty valley at dawn with ', 'soft light, ', 'a long winding road through '];   // several tags to a line
  let text = ''; for (let i = 1; i <= 24; i++) text += words[i % 3] + (i % 2 ? '@image ' : '@image') + (i % 3 + 1) + ' ';
  t.style.height = '120px'; setPrompt(text); await frame();
  const scrollTo = async top => { t.scrollTop = top; t.dispatchEvent(new Event('scroll')); await frame(); };
  const probe = name => {
    const box = t.getBoundingClientRect(), tags = [...t.value.matchAll(/(?<![\w@])@image ?(\d+)(?!\w)/gi)].map(m => [m.index, m.index + m[0].length]);
    const marks = [...hl.querySelectorAll('mark')], seen = [];
    marks.forEach((m, i) => {
      const r = m.getBoundingClientRect(), y = r.top + r.height / 2;
      if (y < box.top + 8 || y > box.bottom - 8) return;
      const at = x => { const c = document.caretPositionFromPoint(x, y); return c && c.offsetNode === t ? c.offset : null; };
      const [a, b] = tags[i], start = at(r.left + 1), end = at(r.right - 1);   // both edges land inside the tag
      seen.push({ tag: i + 1, ok: start !== null && end !== null && start >= a && start <= a + 1 && end >= b - 1 && end <= b, at: [start, end], want: [a, b] });
    });
    return { name, scrollbar: t.offsetWidth - t.clientWidth > 2, synced: hl.scrollTop === t.scrollTop, marks: seen };
  };
  const out = [];
  await scrollTo(0); out.push(probe('top'));
  await scrollTo((t.scrollHeight - t.clientHeight) / 2); out.push(probe('middle'));
  await scrollTo(t.scrollHeight); out.push(probe('bottom'));
  wrap.style.width = '300px'; t.style.height = '110px'; await frame(); await scrollTo(t.scrollHeight / 2); out.push(probe('resized'));
  t.focus(); t.setSelectionRange(t.value.length, t.value.length); setPrompt(t.value + 'then more road and @image 1 at the end\n');
  await scrollTo(t.scrollHeight); out.push(probe('typed at the end'));
  wrap.style.width = ''; t.style.height = ''; setPrompt(before); clearSlots();
  return out;
}
const promptScrollFailures = r => r.flatMap(s => [
  ...(!s.scrollbar ? [`prompt scroll (${s.name}): the box shows no scroll bar`] : []),
  ...(!s.synced ? [`prompt scroll (${s.name}): the tag layer is scrolled out of step with the box`] : []),
  ...(!s.marks.length ? [`prompt scroll (${s.name}): no @image mark in view`] : []),
  ...s.marks.filter(m => !m.ok).map(m => `prompt scroll (${s.name}): mark ${m.tag} covers characters ${m.at.join('–')}, its tag is ${m.want.join('–')}`),
]);
async function runPromptScroll(cfg, chromium, executablePath) {
  const browser = await chromium.launch({ executablePath, ignoreDefaultArgs: ['--hide-scrollbars'] }), errors = [];
  try {
    const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
    await quietAnnouncements(page); page.on('pageerror', e => errors.push(String(e)));
    await page.goto(cfg.url);
    await page.addScriptTag({ content: [selectInPage, fillSlotUrl, clearSlots].map(String).join('\n') });
    await page.waitForTimeout(1500);
    const r = await page.evaluate(reportPromptScroll);
    console.log('Prompt tags in a scrolled box:', JSON.stringify(r.map(s => ({ ...s, marks: s.marks.map(m => m.ok ? m.tag : `${m.tag} off`) }))));
    if (cfg.shotDir) { fs.mkdirSync(cfg.shotDir, { recursive: true });
      await page.evaluate(async () => { selectInPage(['gpt2', null]); const t = document.getElementById('prompt');
        t.style.height = '120px'; t.value = 'a misty valley at dawn with soft light '.repeat(12) + '@image 1 and @image 2 '.repeat(2) + 'road '.repeat(30);
        t.dispatchEvent(new Event('input', { bubbles: true })); t.scrollTop = 120; t.dispatchEvent(new Event('scroll')); });
      await page.locator('#promptwrap').screenshot({ path: path.join(cfg.shotDir, 'prompt-tags-scrolled.png') }); }
    return [...promptScrollFailures(r), ...errors.map(e => 'page error: ' + e)];
  } finally { await browser.close(); }
}
// Options → Network access and other devices, at phone width. Every network answer is faked, so the switch, pairing
// and config.json are left alone: (1) this computer sees the address, QR code, code and paired devices, inside the
// screen; (2) under WSL the Windows step shows first; (3) a paired device has no Network access section and Browse lists
// folders in the page; (4) an unpaired device gets the pairing dialog and sends the code.
const fakeNet = over => ({ certificate: {fingerprint: Array(32).fill('AB').join(':'), download:'/api/network/certificate'}, on: true, url: 'https://192.168.1.5:9443', code: '123456', error: '', windows: null,
  qr: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 29 29"><rect width="29" height="29" fill="#fff"/><path d="M4,4h7v7h-7z"/></svg>',
  devices: [{ id: 'd1', name: 'iPhone · Safari', paired: 1767225600 }], ...over });
function networkFailures(n) {
  const f = [];
  if (!n.ready.shown) f.push('Network access: the section is hidden on this computer');
  if (!n.ready.pair || n.ready.url !== 'https://192.168.1.5:9443' || n.ready.code !== '123456') f.push(`Network access: address and code not shown (${JSON.stringify(n.ready)})`);
  if (!n.ready.certificate) f.push('Network access: public fingerprint missing');
  if (n.ready.devices !== 1) f.push('Network access: the paired device is not listed');
  if (n.ready.overflow) f.push(`Network access: Options is wider than a phone screen (${n.ready.overflow}px)`);
  if (!n.ready.qrInside) f.push('Network access: the QR code does not fit the phone screen');
  if (!n.windows.step || !n.windows.button || n.windows.pair) f.push(`Network access: the Windows step is wrong (${JSON.stringify(n.windows)})`);
  if (n.remote.section) f.push('Network access: another device sees the section');
  if (!n.remote.picker || n.remote.folders !== 2 || n.remote.used !== '/srv/pics/cats' || n.remote.dialogAsked) f.push(`Browse on another device: ${JSON.stringify(n.remote)}`);
  if (!n.unpaired.dialog || n.unpaired.sent !== '654321') f.push(`Pairing dialog: ${JSON.stringify(n.unpaired)}`);
  return f;
}
async function runNetwork(cfg, browser) {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  await quietAnnouncements(context);
  const page = await context.newPage(), errors = [];
  page.on('pageerror', e => errors.push('network page error: ' + e));
  let net = fakeNet();
  await page.route('**/api/network**', route => route.fulfill({ contentType: 'application/json', body: JSON.stringify(net) }));
  await page.goto(cfg.url);
  await page.waitForFunction(() => state.server.models && Object.keys(state.server.models).length);
  const look = () => page.evaluate(() => {
    const $ = id => document.getElementById(id), shown = el => !!el && !el.hidden && el.getClientRects().length > 0;
    const box = document.querySelector('#modal .box'), qr = $('lanqr').getBoundingClientRect();
    return { shown: shown($('network')), pair: shown($('lanpair')), url: $('lanurl').textContent, code: $('lancode').textContent,
      certificate: shown($('lancertificate')) && $('lanfingerprint').textContent === Array(32).fill('AB').join(':'),
      devices: $('landevices').querySelectorAll('[data-remove-device]').length, step: shown($('lanwindows')), button: shown($('lanwindowsbtn')),
      overflow: Math.max(0, box.scrollWidth - box.clientWidth, document.documentElement.scrollWidth - innerWidth),
      qrInside: qr.width > 100 && qr.left >= 0 && qr.right <= innerWidth };
  });
  await page.click('#gear'); await page.waitForTimeout(400);
  await expandSections(page, 'network');
  await page.locator('#network').scrollIntoViewIfNeeded();
  const ready = await look();
  if (cfg.shotDir) await page.locator('#network').screenshot({ path: path.join(cfg.shotDir, 'network-phone.png') });
  net = fakeNet({ url: '', windows: { mode: 'nat', address: '192.168.1.5', forward: false, stale: false, firewall: false, public: false } });
  await page.evaluate(() => refreshNetwork(false)); await page.waitForTimeout(300);
  const windows = await look();
  // Hold a mocked setup request open: the translated running label survives polling,
  // keeps the button dimensions, and restores the original label after either outcome.
  for (const failed of [false, true]) {
    let finish;
    await page.route('**/api/network/windows', async route => {
      await new Promise(resolve => { finish = resolve; });
      await route.fulfill({status:failed?400:200, contentType:'application/json',
        body:JSON.stringify(failed?{error:'Synthetic setup failure'}:net)});
    });
    const before = await page.locator('#lanwindowsbtn').boundingBox();
    const label = await page.locator('#lanwindowsbtn').textContent();
    await page.click('#lanwindowsbtn');
    await page.waitForFunction(()=>document.getElementById('lanwindowsbtn').disabled);
    await page.evaluate(()=>refreshNetwork(false));
    const during = await page.locator('#lanwindowsbtn').boundingBox();
    if (!(await page.locator('#lanwindowsbtn').isDisabled()) ||
        await page.locator('#lanwindowsbtn').textContent() !== await page.evaluate(()=>t('running')) ||
        Math.abs(before.width-during.width) > 0.1 || Math.abs(before.height-during.height) > 0.1)
      errors.push('Windows setup lost its progress label or changed button dimensions');
    finish();
    await page.waitForFunction(()=>!document.getElementById('lanwindowsbtn').disabled);
    if (await page.locator('#lanwindowsbtn').textContent() !== label) errors.push('Windows setup did not restore its label');
    if (failed && !(await page.locator('#lanmsg').textContent()).includes('Synthetic setup failure'))
      errors.push('Windows setup hid its failure');
    await page.unroute('**/api/network/windows');
  }
  if (cfg.shotDir) await page.locator('#network').screenshot({ path: path.join(cfg.shotDir, 'network-windows.png') });
  net = fakeNet({url:'', error:'Network access could not start: synthetic bind failure'});
  await page.evaluate(async()=>{ document.getElementById('lanaccess').checked=true; await document.getElementById('lanaccess').onchange(); });
  if (!(await page.locator('#lanmsg').textContent()).includes('synthetic bind failure')) errors.push('Network access toggle hid its TLS failure');
  // Localized listener failures and setup API failures use the real rendering/catch paths.
  for (const code of ['de', 'ar', 'sw']) {
    const strings = JSON.parse(fs.readFileSync(path.join(ROOT, 'locales', code + '.json'), 'utf8'));
    await page.evaluate(({code, strings}) => Core.setLanguage(code, strings), {code, strings});
    const reason = 'Invalid TLS identity. Reset certificate on the Mondocraft computer.';
    net = fakeNet({url:'', error:'Network access could not start: ' + reason});
    await page.evaluate(() => refreshNetwork(false));
    if (await page.locator('#lanmsg').textContent() !== strings['Network access could not start: {error}'].replace('{error}', strings[reason]))
      errors.push(`${code}: HTTPS listener diagnostic was not translated`);
    const detail = 'OS detail: {address}:9443 <unavailable>';
    net = fakeNet({url:'', error:'Network access could not start: ' + detail});
    await page.evaluate(() => refreshNetwork(false));
    if (await page.locator('#lanmsg').textContent() !== strings['Network access could not start: {error}'].replace('{error}', detail))
      errors.push(`${code}: HTTPS listener diagnostic lost OS detail`);
    net = fakeNet({url:'', windows:{mode:'native', firewall:false}});
    await page.evaluate(() => refreshNetwork(false));
    const setupReason = 'Set up Windows requires Windows or WSL.';
    const setupError = route => route.fulfill({status:400, contentType:'application/json', body:JSON.stringify({error:setupReason})});
    await page.route('**/api/network/windows', setupError);
    try {
      await page.click('#lanwindowsbtn');
      await page.waitForFunction(() => !document.getElementById('lanwindowsbtn').disabled);
      if (await page.locator('#lanmsg').textContent() !== strings[setupReason])
        errors.push(`${code}: Windows setup API diagnostic was not translated`);
    } finally { await page.unroute('**/api/network/windows', setupError); }
  }
  await page.evaluate(() => Core.setLanguage('en-US'));
  net = fakeNet({on:false,url:''});
  await page.evaluate(()=>refreshNetwork(false));
  if (!(await look()).certificate) errors.push('Network access hid its certificate while off');
  // (3) a paired device
  await page.route('**/api/state', async route => { const r = await route.fetch(), j = await r.json();
    route.fulfill({ response: r, body: JSON.stringify({ ...j, client: { local: false } }) }); });
  let dialogAsked = false;
  await page.route('**/api/browse-folder', route => { dialogAsked = true; route.fulfill({ contentType: 'application/json', body: '{"path":null}' }); });
  await page.route('**/api/folders**', route => { const p = new URL(route.request().url()).searchParams.get('path');
    const at = p === '/srv/pics/cats' ? '/srv/pics/cats' : '/srv/pics';
    route.fulfill({ contentType: 'application/json', body: JSON.stringify(at === '/srv/pics'
      ? { path: at, parent: '/srv', folders: [{ name: 'cats', path: '/srv/pics/cats' }, { name: 'dogs', path: '/srv/pics/dogs' }] }
      : { path: at, parent: '/srv/pics', folders: [] }) }); });
  await page.reload();
  await page.waitForFunction(() => state.server.client && state.server.client.local === false);
  await page.evaluate(() => { document.getElementById('gear').click(); const d = document.getElementById('dir'); d.value = '/srv/pics'; window.__saved = 0; d.onchange = async () => { window.__saved++; }; });
  await page.click('#browsedir'); await page.waitForTimeout(300);
  const folders = await page.evaluate(() => document.querySelectorAll('#folderpickerlist button').length);
  const picker = await page.evaluate(() => document.getElementById('folderpicker').style.display === 'flex');
  if (cfg.shotDir) await page.locator('#folderpicker .box').screenshot({ path: path.join(cfg.shotDir, 'folders-remote.png') });
  await page.click('#folderpickerlist button >> nth=0'); await page.waitForTimeout(300);
  await page.click('#folderpickeruse');
  const remote = await page.evaluate(() => ({ section: !document.getElementById('network').hidden, used: document.getElementById('dir').value, saved: window.__saved }));
  Object.assign(remote, { picker, folders, dialogAsked });
  // (4) an unpaired device
  await page.unroute('**/api/state');
  await page.route('**/api/state', route => route.fulfill({ status: 401, contentType: 'application/json',
    body: JSON.stringify({ error: 'pair', pair: true, language: { choice: 'auto', choices: [] } }) }));
  let sent = null;
  await page.route('**/api/pair', route => { sent = JSON.parse(route.request().postData()).code;
    route.fulfill({ status: 403, contentType: 'application/json', body: '{"error":"wrong code"}' }); });
  await page.reload(); await page.waitForTimeout(500);
  const dialog = await page.evaluate(() => document.getElementById('pairing').style.display === 'flex');
  await page.fill('#paircode', '654321'); await page.click('#pairbtn'); await page.waitForTimeout(300);
  if (cfg.shotDir) await page.locator('#pairing .box').screenshot({ path: path.join(cfg.shotDir, 'pairing.png') });
  const report = { ready, windows, remote, unpaired: { dialog, sent } };
  console.log('Network access:', JSON.stringify(report));
  await context.close();
  return [...networkFailures(report), ...errors];
}
// Developer mode: Ctrl+Shift+Alt+click opens the note box instead of pressing the control, and the note names the element.
// The note and Generate requests are intercepted, so nothing is written to TODO.md and nothing is generated.
async function reportDevMode(page, shotDir) {
  let note = null, generated = false;
  await page.route('**/api/dev/note', route => { note = JSON.parse(route.request().postData());
    route.fulfill({ contentType: 'application/json', body: '{"line":"- [ ] Dev note"}' }); });
  await page.route('**/api/generate', route => { generated = true; route.fulfill({ status: 500, body: '{}' }); });
  const descOff = await page.evaluate(() => { setServer({ dev_mode: false }); renderDevMode(); return !!document.querySelector('#devsection label[data-tooltip]'); });
  const hideOff = await page.evaluate(() => !document.getElementById('hideprompts').checkVisibility());
  await page.evaluate(() => { setServer({ dev_mode: true }); renderDevMode(); });
  const descOn = await page.evaluate(() => !!document.querySelector('#devsection label[data-tooltip]'));
  const copyShown = await page.isVisible('#copydebug');
  // Hide prompts: the lower-left button hides the prompt text (the box stays, empty-looking) and the batch prompts, and shows them again
  await page.click('#hideprompts');
  await page.fill('#prompt', 'private words');
  const vis = () => page.evaluate(() => { const wrap = getComputedStyle(document.getElementById('promptwrap')).visibility,
    text = getComputedStyle(document.getElementById('prompt')).color, hl = getComputedStyle(document.getElementById('prompthl')).visibility;
    return wrap !== 'visible' ? 'box hidden' : text === 'rgba(0, 0, 0, 0)' && hl === 'hidden' ? 'hidden' : 'visible'; });
  const hidden = await vis(), hiddenLabel = await page.textContent('#hideprompts');
  if (shotDir) { fs.mkdirSync(shotDir, { recursive: true }); await page.screenshot({ path: path.join(shotDir, 'hideprompts.png') }); }
  await page.click('#hideprompts');
  const shown = await vis();
  await page.fill('#prompt', '');
  await page.evaluate(() => { document.getElementById('go').textContent = 'Generate'; });   // no price, so the label is fixed
  await page.click('#go', { modifiers: ['Control', 'Shift', 'Alt'] });
  const boxOpen = await page.isVisible('#devnote');
  await page.fill('#devnotetext', 'Make the button bigger');
  if (shotDir) { fs.mkdirSync(shotDir, { recursive: true });
    await page.evaluate(() => { const left = document.getElementById('left'); left.scrollTop = left.scrollHeight; });
    await page.screenshot({ path: path.join(shotDir, 'devmode.png') }); }
  await page.press('#devnotetext', 'Enter'); await page.waitForSelector('#devnote', { state: 'hidden' });
  await page.evaluate(() => { const t = document.getElementById('prompt'); t.value = 'private words'; });
  await page.click('#prompt', { modifiers: ['Control', 'Shift', 'Alt'] });
  const promptLabel = await page.evaluate(() => document.getElementById('devnotetarget').textContent);
  await page.keyboard.press('Escape');
  const closed = await page.isHidden('#devnote');
  const mainNote = note;
  const modalNotes = [];
  await page.click('#gear');
  await expandSections(page, 'options-files');
  // Exercise ordinary overlays and the native backup dialog through the same note-opening path.
  for (const native of [false, true]) {
    if (native) {
      await page.click('#makebackup');
      await page.fill('#backuppassword', 'neutral-password');
      await page.fill('#backuppassword2', 'neutral-password');
    }
    const target = native ? '#backuppassok' : '#makebackup';
    const before = await page.locator(target).boundingBox();
    await page.click(target, { modifiers: ['Control', 'Shift', 'Alt'] });
    const focused = await page.evaluate(() => document.activeElement.id === 'devnotetext' && document.getElementById('devnote').matches(':modal'));
    await page.keyboard.type('Keep this control accessible');
    const typed = await page.inputValue('#devnotetext');
    const above = await page.locator('#devnotetext').evaluate(el => {
      const r = el.getBoundingClientRect(); return document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2) === el;
    });
    await page.keyboard.press('Tab');
    const tabInside = await page.evaluate(() => document.getElementById('devnote').contains(document.activeElement));
    await page.click('#devnotesave');
    await page.waitForSelector('#devnote', { state: 'hidden' });
    const captured = note.target.id === target.slice(1) && note.note === typed && note.page.open.includes(native ? 'Backup password dialog' : 'Options');
    // Cancel and Escape must leave the underlying dialog and its fields alone.
    await page.click(target, { modifiers: ['Control', 'Shift', 'Alt'] });
    await page.click('#devnotecancel');
    await page.click(target, { modifiers: ['Control', 'Shift', 'Alt'] });
    await page.keyboard.press('Escape');
    const underlying = await page.evaluate(native => document.getElementById('modal').style.display === 'flex' &&
      (!native || (document.getElementById('backuppass').open && document.getElementById('backuppassword').value === 'neutral-password')), native);
    const restored = await page.evaluate(() => !document.getElementById('devnote').contains(document.activeElement));
    const after = await page.locator(target).boundingBox();
    modalNotes.push({ native, focused, typed, above, tabInside, captured, underlying, restored,
      sameSize: before.width === after.width && before.height === after.height });
    if (native) await page.click('#backuppasscancel');
  }
  await page.click('#close');
  note = mainNote;
  await page.evaluate(() => { setPromptsHidden(true); setServer({ dev_mode: false }); renderDevMode(); document.getElementById('prompt').value = ''; });
  const offResets = await page.evaluate(() => !document.body.classList.contains('hideprompts') && !document.getElementById('hideprompts').checkVisibility());
  await page.unroute('**/api/dev/note'); await page.unroute('**/api/generate');
  return { descOff, descOn, copyShown, hide: { hideOff, hidden, hiddenLabel, shown, offResets }, boxOpen, closed, generated, promptLabel, modalNotes, note: note && { note: note.note, id: note.target.id, label: note.target.label,
    path: note.target.path, model: note.page.model } };
}
const devModeFailures = d => [
  ...d.modalNotes.flatMap(r => r.focused && r.typed === 'Keep this control accessible' && r.above && r.tabInside && r.captured && r.underlying && r.restored && r.sameSize ? [] : ['developer note over dialog: ' + JSON.stringify(r)]),
  ...(!d.descOff || !d.descOn ? ['developer mode help missing with the setting off or on'] : []),
  ...(!d.copyShown ? ['Copy debug info not shown in developer mode'] : []),
  ...(d.hide.hideOff ? [] : ['Hide prompts shown outside developer mode']),
  ...(d.hide.hidden === 'hidden' && d.hide.hiddenLabel === 'Show prompts' && d.hide.shown === 'visible' ? [] : ['Hide prompts did not toggle: ' + JSON.stringify(d.hide)]),
  ...(d.hide.offResets ? [] : ['turning developer mode off left prompts hidden or the button shown']),
  ...(!d.boxOpen ? ['Ctrl+Shift+Alt+click did not open the note box'] : []),
  ...(d.generated ? ['Ctrl+Shift+Alt+click on Generate started a generation'] : []),
  ...(!d.note || d.note.id !== 'go' || d.note.path !== '#go' || d.note.label !== 'Generate' || !d.note.model ? ['note payload incomplete: ' + JSON.stringify(d.note)] : []),
  ...(/private/.test(d.promptLabel) ? ['the note box showed prompt text'] : []),
  ...(!d.closed ? ['Escape did not close the note box'] : []),
];
// Exercise actual Fullscreen API transitions and native Enter actions in either the host page or its 3D frame.
async function checkFullscreenEnter(target) {
  const keyboard = (typeof target.page === 'function' ? target.page() : target).keyboard;
  await target.evaluate(() => {
    const fixture = document.createElement('form'); fixture.id = 'enter-fullscreen-check';
    fixture.style.cssText = 'position:fixed;inset:100px auto auto 100px;z-index:999999;background:#222;padding:12px';
    fixture.innerHTML = '<button type="button" id="enter-start">Full screen</button><input id="enter-input">'
      + '<textarea id="enter-textarea"></textarea><select id="enter-select"><option>A</option></select>'
      + '<button type="button" id="enter-button"><span>Action</span></button>'
      + '<div id="enter-edit" contenteditable="true"><span>Editable</span></div>'
      + '<span id="enter-role" role="button" tabindex="0"><span>Action</span></span>'
      + '<div id="enter-plain" tabindex="0">View</div>';
    fixture.onsubmit = e => { e.preventDefault(); fixture.dataset.submitted = 'yes'; };
    fixture.querySelector('#enter-button').onclick = () => { fixture.dataset.clicked = 'yes'; };
    fixture.querySelector('#enter-start').onclick = () => document.documentElement.requestFullscreen();
    document.body.appendChild(fixture);
  });
  try {
    await target.click('#enter-start');
    await target.waitForFunction(() => !!document.fullscreenElement);
    const failures = [];
    for (const id of ['enter-input', 'enter-textarea', 'enter-select', 'enter-button', 'enter-edit', 'enter-role']) {
      await target.focus('#' + id); await keyboard.press('Enter');
      await target.waitForTimeout(100);
      if (!await target.evaluate(() => !!document.fullscreenElement)) failures.push('Enter left full screen in ' + id);
    }
    const native = await target.evaluate(() => ({
      submitted: document.getElementById('enter-fullscreen-check').dataset.submitted,
      clicked: document.getElementById('enter-fullscreen-check').dataset.clicked,
      newline: document.getElementById('enter-textarea').value === '\n',
    }));
    if (native.submitted !== 'yes' || native.clicked !== 'yes' || !native.newline)
      failures.push('Enter did not retain native submit, button or textarea behavior: ' + JSON.stringify(native));
    await target.focus('#enter-plain'); await keyboard.press('Shift+Enter');
    if (!await target.evaluate(() => !!document.fullscreenElement)) failures.push('Shift+Enter left full screen');
    await keyboard.press('Enter');
    await target.waitForFunction(() => !document.fullscreenElement);
    return failures;
  } finally {
    await target.evaluate(async () => {
      if (document.fullscreenElement) await document.exitFullscreen();
      document.getElementById('enter-fullscreen-check').remove();
    });
  }
}
// Result viewer: fake results (served by a route, never real downloads) open in the bordered view with a
// Full screen button that takes the whole screen; they are stepped with the arrows and the wheel, held at the ends; a video fills the screen, paused and looping; + and - zoom images only; a dragged zoomed image does not close; Esc and a click do.
// Up and Down pan a zoomed image an eighth of the screen per press, held at its edges, and do nothing unzoomed or on a video.
// Home and End scroll the output pane to its top and bottom, never from a text field or under a viewer or dialog.
async function reportViewer(page) {
  const svg = (w, h) => `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}"><rect width="${w}" height="${h}" fill="teal"/></svg>`;
  await page.route(/\/file\?p=viewer-/, r => r.request().url().includes('.svg')
    ? r.fulfill({ contentType: 'image/svg+xml', body: svg(1600, 1200) }) : r.fulfill({ status: 404, body: '' }));
  await page.evaluate(() => { cancel('poll'); const out = document.getElementById('out'); out.dataset.saved = out.innerHTML;
    out.innerHTML = ['viewer-a.svg', 'viewer-b.mp4', 'viewer-c.svg'].map(f => f.endsWith('.svg')
      ? `<div class="tile"><img src="/file?p=${f}" data-full="${f}"></div>` : `<div class="tile vid"><video data-result="${f}"></video></div>`).join(''); });
  const view = () => page.evaluate(() => { const lb = document.getElementById('lb'), img = document.getElementById('lbimg'), vid = document.getElementById('lbvid');
    return { open: lb.style.display === 'flex', shown: img.hidden ? vid.dataset.file : img.dataset.file, video: !vid.hidden,
             imageLoaded: !!img.getAttribute('src') && img.complete && img.naturalWidth > 0,
             zoom: +(img.style.getPropertyValue('--z') || 1), x: parseFloat(img.style.getPropertyValue('--x')) || 0, y: parseFloat(img.style.getPropertyValue('--y')) || 0,
             paused: vid.paused, loop: vid.loop, fills: vid.offsetWidth === innerWidth && vid.offsetHeight === innerHeight,
             fullscreen: document.fullscreenElement === lb, button: document.getElementById('lbfull').offsetWidth > 0,
             bordered: img.offsetWidth > 0 && img.offsetWidth <= innerWidth * 0.94 && img.offsetHeight <= innerHeight * 0.94, imgFills: img.offsetWidth === innerWidth && img.offsetHeight === innerHeight && getComputedStyle(img).objectFit === 'contain' }; });
  const r = { enter: await checkFullscreenEnter(page) };
  await page.dblclick('#out img[data-full="viewer-a.svg"]', { delay: 100 });
  await page.waitForTimeout(700); r.thumbnailFull = await view();
  await page.keyboard.press('Escape'); await page.waitForTimeout(100); r.thumbnailEscaped = await view();
  await page.dblclick('#out img[data-full="viewer-a.svg"]', { delay: 100 });
  await page.waitForFunction(() => !!document.fullscreenElement);
  await page.keyboard.press('Enter');
  await page.waitForFunction(() => !document.fullscreenElement);
  // fullscreenElement clears before fullscreenchange closes the viewer. Wait for that handler too:
  // an immediate snapshot can still see the overlay open after Enter has successfully left full screen.
  await page.locator('#lb').waitFor({ state: 'hidden' });
  r.thumbnailEntered = await view();
  await page.click('#out img[data-full="viewer-a.svg"]'); await page.waitForTimeout(400); r.bordered = await view();
  await page.keyboard.press('Enter'); r.borderedEntered = await view();
  await page.click('#lbfull'); await page.waitForTimeout(200); r.opened = await view();
  await page.keyboard.press('ArrowLeft'); r.heldAtStart = await view();
  await page.keyboard.press('+'); await page.keyboard.press('+'); r.zoomed = await view();
  await page.mouse.move(700, 450); await page.mouse.down(); await page.mouse.move(600, 400, { steps: 5 }); await page.mouse.up();
  await page.waitForTimeout(50); r.dragged = await view();
  // Returning to the same image after a video must restore its pixels as well as its zoom and pan.
  await page.mouse.move(100, 100); await page.mouse.wheel(0, 120); await page.waitForTimeout(100);
  await page.mouse.wheel(0, -120); await page.waitForTimeout(200); r.returnedFromVideo = await view();
  // Up and Down pan a zoomed image an eighth of the screen per press, held where its edge meets the screen's
  r.stepY = await page.evaluate(() => innerHeight / 8);
  await page.keyboard.press('ArrowDown'); r.arrowDown = await view();
  await page.keyboard.press('ArrowUp'); await page.keyboard.press('ArrowUp'); r.arrowUp = await view();
  for (let i = 0; i < 12; i++) await page.keyboard.press('ArrowDown');
  r.arrowEdge = await view(); await page.keyboard.press('ArrowDown'); r.arrowHeld = await view();
  await page.keyboard.press('-'); await page.keyboard.press('-'); await page.keyboard.press('-'); r.unzoomed = await view();
  await page.keyboard.press('ArrowDown'); r.unzoomedArrow = await view();
  await page.keyboard.press('ArrowRight'); await page.waitForTimeout(100); r.video = await view();
  await page.keyboard.press('+'); r.videoZoom = await view();
  await page.keyboard.press('ArrowDown'); r.videoArrow = await view();
  await page.mouse.move(100, 100); await page.mouse.wheel(0, 120); await page.waitForTimeout(100); r.wheeled = await view();
  await page.keyboard.press('ArrowRight'); r.heldAtEnd = await view();
  await page.mouse.wheel(0, -120); await page.waitForTimeout(100); r.wheeledBack = await view();
  await page.keyboard.press('Escape'); r.escaped = await view();
  await page.click('#out img[data-full="viewer-c.svg"]'); await page.waitForTimeout(400); r.reopened = await view();
  await page.mouse.click(20, 20); r.clicked = await view();
  // a single click on the image closes a moment later (it waits for a double click); a double click goes full screen
  await page.click('#out img[data-full="viewer-c.svg"]'); await page.waitForTimeout(400);
  await page.click('#lbimg'); await page.waitForTimeout(100); r.imgClickWait = await view();
  await page.waitForTimeout(500); r.imgClicked = await view();
  await page.click('#out img[data-full="viewer-c.svg"]'); await page.waitForTimeout(400);
  await page.dblclick('#lbimg'); await page.waitForTimeout(700); r.dblFull = await view();
  // full screen: a single click shows 100% (image pixels per screen pixel, from the fitted size) after the double-click
  // wait, + zooms on from there, another click restores the fitted view; a double click goes back to the bordered view
  r.actualZoom = await page.evaluate(() => Math.round(Math.max(1600 / innerWidth, 1200 / innerHeight) * 1000) / 1000);
  await page.click('#lbimg'); await page.waitForTimeout(100); r.fullClickWait = await view();
  await page.waitForTimeout(500); r.actual = await view();
  await page.keyboard.press('+'); r.actualPlus = await view();
  // the zoom and the dragged position carry over to the next image (a video between them shows unzoomed) and back
  await page.mouse.move(700, 450); await page.mouse.down(); await page.mouse.move(600, 400, { steps: 5 }); await page.mouse.up();
  await page.waitForTimeout(50); r.actualDragged = await view();
  await page.keyboard.press('ArrowLeft'); await page.keyboard.press('ArrowLeft'); await page.waitForTimeout(200); r.actualNext = await view();
  await page.keyboard.press('ArrowRight'); await page.keyboard.press('ArrowRight'); await page.waitForTimeout(200); r.actualBack = await view();
  await page.mouse.move(100, 100); await page.mouse.wheel(0, -120); await page.waitForTimeout(100);
  await page.mouse.wheel(0, 120); await page.waitForTimeout(200); r.returnedFromPreviousVideo = await view();
  await page.click('#lbimg'); await page.waitForTimeout(600); r.restored = await view();
  await page.dblclick('#lbimg'); await page.waitForTimeout(700); r.dblBordered = await view();
  await page.keyboard.press('Escape'); await page.waitForTimeout(100); r.borderedEscaped = await view();
  // leaving the viewer, the results pane scrolls so the last viewed result sits where the clicked one was
  await page.evaluate(() => { document.getElementById('out').innerHTML = Array.from({ length: 12 }, (_, i) =>
    `<div class="tile" style="height:400px;max-width:none"><img src="/file?p=viewer-s${i}.svg" data-full="viewer-s${i}.svg"></div>`).join('');
    document.getElementById('right').scrollTop = 0; });
  const spot = f => page.evaluate(f => Math.round(document.querySelector(`#out img[data-full="${f}"]`).closest('.tile').getBoundingClientRect().top), f);
  const before = await spot('viewer-s1.svg');
  await page.click('#out img[data-full="viewer-s1.svg"]'); await page.waitForTimeout(400);
  for (let i = 0; i < 4; i++) await page.keyboard.press('ArrowRight');
  await page.keyboard.press('Escape'); await page.waitForTimeout(100);
  r.returned = { before, after: await spot('viewer-s5.svg'), scrolled: await page.evaluate(() => document.getElementById('right').scrollTop) };
  await page.dblclick('#out img[data-full="viewer-s5.svg"]', { delay: 100 });
  await page.waitForFunction(() => !!document.fullscreenElement);
  for (let i = 0; i < 3; i++) await page.keyboard.press('ArrowLeft');
  await page.keyboard.press('Escape'); await page.locator('#lb').waitFor({ state: 'hidden' }); await page.waitForTimeout(100);
  r.returnedFull = { before: r.returned.after, after: await spot('viewer-s2.svg') };
  // Home and End send the output pane to its top and bottom, but not from a text field or under a viewer or dialog
  const pane = () => page.evaluate(() => { const p = document.getElementById('right'); return { top: p.scrollTop, max: p.scrollHeight - p.clientHeight }; });
  await page.evaluate(() => { document.getElementById('right').scrollTop = 100; });
  await page.keyboard.press('End'); r.paneEnd = await pane();
  await page.keyboard.press('Home'); r.paneHome = await pane();
  // A closed search is visibility:hidden and cannot take focus, so open it first; otherwise End reaches the page and scrolls it
  await page.evaluate(() => openResultsSearch()); r.fieldFocused = await page.evaluate(() => document.activeElement === document.getElementById('rsearchq'));
  await page.keyboard.press('End'); r.paneField = await pane();
  await page.evaluate(() => document.getElementById('rsearchq').blur());
  await page.click('#out img[data-full="viewer-s2.svg"]'); await page.waitForTimeout(400);
  // Clicking the image scrolls it into view and closing the viewer scrolls back to it, so each guarded End starts from a
  // settled pane parked at 100: End must leave it there, where an unguarded End would send it to the bottom
  const park = async () => { let last = -1, now = (await pane()).top; while (now !== last) { await page.waitForTimeout(150); last = now; now = (await pane()).top; }
    await page.evaluate(() => { document.getElementById('right').scrollTop = 100; }); };
  await park(); await page.keyboard.press('End'); r.paneViewer = await pane();
  await page.keyboard.press('Escape'); await page.waitForTimeout(100);
  await page.evaluate(() => { document.getElementById('modal').style.display = 'flex'; });
  await park(); await page.keyboard.press('End'); r.paneDialog = await pane();
  await page.evaluate(() => { document.getElementById('modal').style.display = 'none'; });
  await page.evaluate(() => { const out = document.getElementById('out'); out.innerHTML = out.dataset.saved; delete out.dataset.saved; poll(); });
  await page.unroute(/\/file\?p=viewer-/);
  return r;
}
const viewerFailures = r => [
  ...r.enter,
  ...(!r.thumbnailFull.open || !r.thumbnailFull.fullscreen || !r.thumbnailFull.imgFills || r.thumbnailFull.shown !== 'viewer-a.svg' || r.thumbnailFull.zoom !== 1
    ? ['double-clicking a generation thumbnail did not open it fitted in full screen: ' + JSON.stringify(r.thumbnailFull)] : []),
  ...(r.thumbnailEscaped.open || r.thumbnailEscaped.fullscreen ? ['Escape did not close the viewer after a thumbnail double click'] : []),
  ...(r.thumbnailEntered.open || r.thumbnailEntered.fullscreen ? ['Enter did not close the full screen viewer like Escape'] : []),
  ...(!r.borderedEntered.open || r.borderedEntered.fullscreen ? ['Enter changed the bordered viewer'] : []),
  ...[[r.returnedFromVideo, r.dragged], [r.returnedFromPreviousVideo, r.actualBack]]
    .filter(([v, before]) => !v.imageLoaded || !v.fullscreen || v.video || v.shown !== before.shown || v.zoom !== before.zoom || v.x !== before.x || v.y !== before.y)
    .map(([v]) => 'returning from a video lost the image, zoom or position: ' + JSON.stringify(v)),
  ...(!r.bordered.open || r.bordered.shown !== 'viewer-a.svg' ? ['clicking a result image did not open the viewer'] : []),
  ...(r.bordered.fullscreen || !r.bordered.bordered || !r.bordered.button ? ['the viewer did not open in the bordered view with a Full screen button: ' + JSON.stringify(r.bordered)] : []),
  ...(!r.opened.open || r.opened.shown !== 'viewer-a.svg' || r.opened.button ? ['the Full screen button closed the viewer, or stayed visible full screen'] : []),
  ...(!r.opened.fullscreen || !r.opened.imgFills ? ['the viewer did not take the whole screen, edge to edge: ' + JSON.stringify(r.opened)] : []),
  ...(r.heldAtStart.shown !== 'viewer-a.svg' ? ['ArrowLeft on the first result moved'] : []),
  ...(r.zoomed.zoom !== 1.563 ? ['+ did not zoom: ' + r.zoomed.zoom] : []),
  ...(!r.dragged.open || r.dragged.x >= 0 ? ['dragging a zoomed image did not move it, or closed the viewer'] : []),
  ...(Math.abs(r.arrowDown.y - (r.dragged.y - r.stepY)) > 0.5 || r.arrowDown.x !== r.dragged.x ? ['ArrowDown did not pan the zoomed image an eighth of the screen: ' + JSON.stringify(r.arrowDown)] : []),
  ...(Math.abs(r.arrowUp.y - (r.dragged.y + r.stepY)) > 0.5 ? ['ArrowUp did not pan the zoomed image back an eighth of the screen: ' + JSON.stringify(r.arrowUp)] : []),
  ...(!(r.arrowEdge.y < r.arrowDown.y) || r.arrowHeld.y !== r.arrowEdge.y ? ['ArrowDown did not hold where the image edge meets the screen: ' + JSON.stringify([r.arrowEdge, r.arrowHeld])] : []),
  ...(r.unzoomed.zoom !== 1 || r.unzoomed.x !== 0 ? ['- did not zoom back to fitted'] : []),
  ...(r.unzoomedArrow.zoom !== 1 || r.unzoomedArrow.y !== 0 ? ['ArrowDown panned an unzoomed image'] : []),
  ...(r.videoArrow.y !== 0 || r.videoArrow.shown !== 'viewer-b.mp4' ? ['ArrowDown moved a video'] : []),
  ...(r.video.shown !== 'viewer-b.mp4' || !r.video.video ? ['ArrowRight did not move to the result video'] : []),
  ...(r.videoZoom.zoom !== 1 ? ['+ zoomed a video'] : []),
  ...(!r.video.paused || !r.video.loop || !r.video.fills ? ['the viewer video is not full screen, paused and looping: ' + JSON.stringify(r.video)] : []),
  ...(r.wheeled.shown !== 'viewer-c.svg' ? ['the wheel did not move to the next result'] : []),
  ...(r.heldAtEnd.shown !== 'viewer-c.svg' ? ['ArrowRight on the last result moved'] : []),
  ...(r.wheeledBack.shown !== 'viewer-b.mp4' ? ['the wheel did not move to the previous result'] : []),
  ...([['ArrowRight', r.video, 'fills'], ['the wheel', r.wheeled, 'imgFills'], ['the wheel back', r.wheeledBack, 'fills']]
      .filter(([, v, fit]) => !v.fullscreen || !v[fit]).map(([how]) => how + ' left full screen: the next result is not shown edge to edge')),
  ...(r.escaped.open || r.escaped.fullscreen ? ['Esc did not close the viewer and leave full screen'] : []),
  ...(!r.reopened.open || r.reopened.fullscreen || !r.reopened.bordered || !r.reopened.button ? ['after full screen, the next result did not open in the bordered view: ' + JSON.stringify(r.reopened)] : []),
  ...(r.clicked.open ? ['a click did not close the viewer'] : []),
  ...(!r.imgClickWait.open || r.imgClicked.open ? ['a click on the image did not close the viewer after the double-click wait'] : []),
  ...(!r.dblFull.open || !r.dblFull.fullscreen || !r.dblFull.imgFills || r.dblFull.shown !== 'viewer-c.svg' ? ['a double click on the image did not switch to full screen: ' + JSON.stringify(r.dblFull)] : []),
  ...(!r.fullClickWait.open || !r.fullClickWait.fullscreen || r.fullClickWait.zoom !== 1 ? ['a single click in full screen acted before the double-click wait, or closed the viewer: ' + JSON.stringify(r.fullClickWait)] : []),
  ...(!r.actual.open || !r.actual.fullscreen || Math.abs(r.actual.zoom - r.actualZoom) > 0.002 ? [`a single click in full screen did not show 100% (zoom ${r.actualZoom}): ` + JSON.stringify(r.actual)] : []),
  ...(Math.abs(r.actualPlus.zoom - r.actualZoom * 1.25) > 0.002 ? ['+ did not zoom on from 100%: ' + r.actualPlus.zoom] : []),
  ...(r.actualDragged.x >= 0 || r.actualNext.shown !== 'viewer-a.svg' || r.actualNext.zoom !== r.actualDragged.zoom || r.actualNext.x !== r.actualDragged.x
      || r.actualBack.shown !== 'viewer-c.svg' || r.actualBack.zoom !== r.actualDragged.zoom || r.actualBack.x !== r.actualDragged.x
      ? ['the zoom and position were not kept when stepping between images: ' + JSON.stringify([r.actualDragged, r.actualNext, r.actualBack])] : []),
  ...(!r.restored.open || !r.restored.fullscreen || r.restored.zoom !== 1 || r.restored.x !== 0 ? ['a second click in full screen did not restore the fitted view: ' + JSON.stringify(r.restored)] : []),
  ...(!r.dblBordered.open || r.dblBordered.fullscreen || !r.dblBordered.bordered || !r.dblBordered.button || r.dblBordered.zoom !== 1 || r.dblBordered.shown !== 'viewer-c.svg' ? ['a double click in full screen did not go back to the bordered view with the same result: ' + JSON.stringify(r.dblBordered)] : []),
  ...(r.borderedEscaped.open ? ['Esc did not close the viewer after a double click left full screen'] : []),
  ...([r.returned, r.returnedFull].some(x => Math.abs(x.after - x.before) > 1) || !(r.returned.scrolled > 0)
    ? ['leaving the viewer did not show the last viewed result where the clicked one was: ' + JSON.stringify([r.returned, r.returnedFull])] : []),
  ...(r.paneEnd.max <= 0 || r.paneEnd.top !== r.paneEnd.max ? ['End did not scroll the output pane to its bottom: ' + JSON.stringify(r.paneEnd)] : []),
  ...(r.paneHome.top !== 0 ? ['Home did not scroll the output pane to its top: ' + JSON.stringify(r.paneHome)] : []),
  ...(!r.fieldFocused ? ['the results search did not take focus, so the text-field End case was not tested'] : []),
  ...(r.paneField.top !== 0 ? ['End scrolled the output pane while the search field had focus'] : []),
  ...(r.paneViewer.top !== 100 ? ['End scrolled the output pane under the open viewer: ' + JSON.stringify(r.paneViewer)] : []),
  ...(r.paneDialog.top !== 100 ? ['End scrolled the output pane under an open dialog: ' + JSON.stringify(r.paneDialog)] : []),
];
// The page asks /api/batches with the filters and search as query fields; the fake results answer both forms.
const BATCHES_URL = /\/api\/batches(\?|$)/;
// The title bar over the results: always there, pinned while they scroll, its controls clear of the top screen edge (F11),
// with a magnifier that opens into a prompt-word search (Ctrl+F or "/"; Esc clears and closes it). Fake batches only.
async function reportTitleBar(page, shotDir) {
  const fake = Array.from({ length: 40 }, (_, i) => ({ id: `tb${i}`, model: 'gpt2', created: 1700000000 + i, accepted_generations: 1,
    prompt: i % 3 ? `plain test words ${i}` : `zebra lantern ${i}`, jobs: [{ id: `tbj${i}`, status: ['failed', 'running'][i] || 'done', error: 'test failure', files: [] }] }));   // shows the count and Clear failed
  await page.route(BATCHES_URL, r => r.fulfill({ contentType: 'application/json', body: JSON.stringify(fake) }));
  await page.evaluate(() => poll()); await page.waitForTimeout(300);
  const look = () => page.evaluate(() => { const bar = document.getElementById('result-actions'), q = document.getElementById('rsearchq'),
    btn = document.getElementById('rsearchbtn'), right = document.getElementById('right'), cf = document.getElementById('clearfailed');
    const b = bar.getBoundingClientRect(), s = document.getElementById('rsearch').getBoundingClientRect(), c = cf.getBoundingClientRect();
    const counter = document.getElementById('activegens'), light = getComputedStyle(counter, '::before');
    return { shown: b.height > 0, height: Math.round(b.height), barTop: Math.round(b.top - right.getBoundingClientRect().top), scrollTop: right.scrollTop,
      btnTop: Math.round(btn.getBoundingClientRect().top), open: document.getElementById('rsearch').classList.contains('open'),
      qWidth: Math.round(q.getBoundingClientRect().width), focused: document.activeElement === q, value: q.value,
      batches: document.querySelectorAll('#out .batch').length, overlap: !cf.hidden && s.right > c.left + 0.5, clearFailed: !cf.hidden && c.width > 0,
      count: !counter.hidden && counter.getBoundingClientRect().width > 0,
      counter: { text: counter.textContent, animation: light.animationName, color: light.backgroundColor, width: light.width, height: light.height,
        accent: getComputedStyle(document.documentElement).getPropertyValue('--accent').trim() } }; });
  const r = { start: await look() };
  await page.evaluate(() => { document.getElementById('right').scrollTop = 400; }); await page.waitForTimeout(50); r.scrolled = await look();
  await page.evaluate(() => { document.getElementById('right').scrollTop = 0; document.body.focus(); });
  await page.keyboard.press('Control+f'); await page.waitForTimeout(250); r.ctrlF = await look();
  await page.keyboard.type('ZEBRA'); await page.waitForTimeout(100); r.typed = await look();
  if (shotDir) await page.screenshot({ path: path.join(shotDir, 'title-bar.png'), clip: { x: 400, y: 0, width: 1000, height: 160 } });
  await page.evaluate(() => document.getElementById('prompt').focus()); await page.waitForTimeout(250); r.leftFilled = await look();
  await page.evaluate(() => document.getElementById('rsearchq').focus());
  await page.keyboard.press('Escape'); await page.waitForTimeout(250); r.escaped = await look();
  await page.evaluate(() => document.getElementById('prompt').focus()); await page.keyboard.press('/'); await page.waitForTimeout(100);
  r.slashInText = await look();
  await page.evaluate(() => { const t = document.getElementById('prompt'); t.value = t.value.replace(/\/$/, ''); t.blur(); });
  await page.keyboard.press('/'); await page.waitForTimeout(250); r.slash = await look();
  await page.evaluate(() => document.getElementById('prompt').focus()); await page.waitForTimeout(250); r.leftEmpty = await look();
  fake[1].jobs[0].status = 'done';
  await page.evaluate(() => poll()); r.idle = await look();
  fake.length = 0;
  await page.evaluate(() => poll()); r.empty = await look();
  await page.unroute(BATCHES_URL); await page.evaluate(() => poll()); await page.waitForTimeout(300);
  return r;
}
// The results come a page at a time: Newer and Older under the last tile step through the pages, each page shows only its
// own batches, and a new search goes back to the newest page. PageDown and PageUp turn the pages the same way, held at the
// ends and never from a text field. Fake batches only; the header says whether an older page follows.
async function reportResultPages(page) {
  const pages = [[0, 1, 2], [3, 4]].map((ids, n) => ids.map(i => ({ id: `pg${i}`, model: 'gpt2', created: 1700000000 - i, accepted_generations: 1,
    prompt: `page test ${i}`, jobs: [{ id: `pgj${i}`, status: 'done', files: [] }] })));
  const asked = [];
  await page.route(BATCHES_URL, r => { const u = new URL(r.request().url()), n = +(u.searchParams.get('page') || 0); asked.push(u.search);
    r.fulfill({ contentType: 'application/json', headers: { 'X-Mondocraft-Older': n < pages.length - 1 ? '1' : '0' }, body: JSON.stringify(pages[n] || []) }); });
  await page.evaluate(() => poll()); await page.waitForTimeout(300);
  const look = () => page.evaluate(() => { const nav = document.getElementById('rpages'), out = document.getElementById('out').getBoundingClientRect();
    return { shown: !nav.hidden && nav.getBoundingClientRect().height > 0, below: nav.getBoundingClientRect().top >= out.bottom - 0.5,
      newer: document.getElementById('rnewer').disabled, older: document.getElementById('rolder').disabled, label: document.getElementById('rpagenum').textContent,
      ids: [...document.querySelectorAll('#out .batch')].map(b => b.dataset.bid) }; });
  const r = { first: await look() };
  await page.click('#rolder'); await page.waitForTimeout(300); r.second = await look(); r.secondAsked = asked.at(-1);
  await page.click('#rnewer'); await page.waitForTimeout(300); r.back = await look();
  // PageDown and PageUp turn the pages like the buttons, held at the ends, never from a text field
  await page.keyboard.press('PageDown'); await page.waitForTimeout(300); r.keyOlder = await look(); r.keyOlderAsked = asked.at(-1);
  await page.keyboard.press('PageUp'); await page.waitForTimeout(300); r.keyNewer = await look();
  await page.keyboard.press('PageUp'); await page.waitForTimeout(300); r.keyHeldNewer = await look();
  // A closed search is visibility:hidden and cannot take focus, so open it first; otherwise the key reaches the page and turns it
  await page.evaluate(() => openResultsSearch()); await page.waitForTimeout(200);
  r.fieldFocused = await page.evaluate(() => document.activeElement === document.getElementById('rsearchq'));
  await page.keyboard.press('PageDown'); await page.waitForTimeout(300); r.keyField = await look();
  await page.evaluate(() => document.getElementById('rsearchq').blur());
  await page.click('#rolder'); await page.waitForTimeout(300);
  await page.keyboard.press('PageDown'); await page.waitForTimeout(300); r.keyHeldOlder = await look();
  await page.click('#rnewer'); await page.waitForTimeout(300);
  await page.click('#rolder'); await page.waitForTimeout(300);
  await page.evaluate(() => { const q = document.getElementById('rsearchq'); q.value = 'page'; q.dispatchEvent(new Event('input')); });
  await page.waitForTimeout(500); r.searched = await look(); r.searchedAsked = asked.at(-1);
  await page.evaluate(() => closeResultsSearch()); await page.waitForTimeout(300);
  pages.length = 1; await page.evaluate(() => poll()); await page.waitForTimeout(300); r.single = await look();
  await page.keyboard.press('PageDown'); await page.waitForTimeout(300); r.keySingle = await look();
  await page.unroute(BATCHES_URL); await page.evaluate(() => poll()); await page.waitForTimeout(300);
  return r;
}
const resultPagesFailures = r => [
  ...(!r.first.shown || !r.first.below || !r.first.newer || r.first.older || r.first.label !== 'Page 1' || r.first.ids.join() !== 'pg0,pg1,pg2'
    ? ['the newest results page lacks its Older button under the results: ' + JSON.stringify(r.first)] : []),
  ...(r.second.newer || !r.second.older || r.second.label !== 'Page 2' || r.second.ids.join() !== 'pg3,pg4' || !/page=1/.test(r.secondAsked)
    ? ['Older did not bring the next page in place of the first: ' + JSON.stringify([r.second, r.secondAsked])] : []),
  ...(r.back.label !== 'Page 1' || r.back.ids.join() !== 'pg0,pg1,pg2' ? ['Newer did not go back to the newest page: ' + JSON.stringify(r.back)] : []),
  ...(r.searched.label !== 'Page 1' || /page=/.test(r.searchedAsked) ? ['a new search did not go back to the newest page: ' + JSON.stringify([r.searched, r.searchedAsked])] : []),
  ...(r.single.shown ? ['the page buttons show when every result fits on one page'] : []),
  ...(r.keyOlder.label !== 'Page 2' || r.keyOlder.ids.join() !== 'pg3,pg4' || !/page=1/.test(r.keyOlderAsked)
    ? ['PageDown did not turn to the older page: ' + JSON.stringify([r.keyOlder, r.keyOlderAsked])] : []),
  ...(r.keyNewer.label !== 'Page 1' || r.keyNewer.ids.join() !== 'pg0,pg1,pg2' ? ['PageUp did not turn back to the newer page: ' + JSON.stringify(r.keyNewer)] : []),
  ...(r.keyHeldNewer.label !== 'Page 1' ? ['PageUp on the newest page changed the page'] : []),
  ...(!r.fieldFocused ? ['the results search did not take focus, so the text-field PageDown case was not tested'] : []),
  ...(r.keyField.label !== 'Page 1' ? ['PageDown turned the page while the search field had focus'] : []),
  ...(r.keyHeldOlder.label !== 'Page 2' ? ['PageDown on the last page changed the page'] : []),
  ...(r.keySingle.shown || r.keySingle.label !== 'Page 1' ? ['PageDown changed a single-page result list'] : []),
];
const titleBarFailures = r => [
  ...(!r.start.shown || r.start.height !== 48 || r.ctrlF.height !== 48 ? ['title bar missing or taller than the old slim bar: ' + JSON.stringify(r.start)] : []),
  ...(r.start.btnTop < 4 ? ['the search button sits against the top screen edge'] : []),
  ...(r.scrolled.scrollTop < 400 || r.scrolled.barTop !== 0 || r.scrolled.btnTop < 4 ? ['title bar did not stay pinned clear of the top edge: ' + JSON.stringify(r.scrolled)] : []),
  ...(r.start.open || r.start.qWidth > 0 || r.start.batches !== 40 ? ['search not closed to a magnifier at first, or results missing: ' + JSON.stringify(r.start)] : []),
  ...(!r.ctrlF.open || !r.ctrlF.focused ? ['Ctrl+F did not open and focus the results search'] : []),
  ...(r.typed.batches !== 14 ? ['search did not keep only the matching batches: ' + r.typed.batches] : []),
  ...(!r.typed.clearFailed || !r.typed.count ? ['the running count or Clear failed is missing from the title bar'] : []),
  ...(r.typed.overlap ? ['the search overlaps Clear failed'] : []),
  ...(!r.leftFilled.open || r.leftFilled.batches !== 14 ? ['a filled-in search closed or stopped filtering when left'] : []),
  ...(r.escaped.open || r.escaped.value || r.escaped.batches !== 40 ? ['Esc did not clear and close the search'] : []),
  ...(r.slashInText.focused ? ['"/" in a text box opened the search'] : []),
  ...(!r.slash.open || !r.slash.focused ? ['"/" did not open the search'] : []),
  ...(r.leftEmpty.open ? ['an empty search did not shrink back to the magnifier when left'] : []),
  ...(r.start.counter.text !== '1 generating' || r.start.counter.animation !== 'pulse' || r.start.counter.color !== 'rgb(46, 169, 191)'
    ? ['running generation counter lost its count or pulsing accent: ' + JSON.stringify(r.start.counter)] : []),
  ...[r.idle, r.empty].flatMap(s => !s.count || s.counter.text !== '0 generating' || s.counter.animation !== 'none'
    || s.counter.color !== 'rgb(107, 47, 47)' || s.counter.width !== '7px' || s.counter.height !== '7px'
    ? ['idle generation counter is hidden, moving or has the wrong appearance: ' + JSON.stringify(s.counter)] : []),
];
// The results filters: a funnel left of the magnifier opens a panel (type, date, model, provider) that combines with the search.
// Fake batches only: gpt2 (WaveSpeed images), bfl-flux2-pro (BFL images), bfl-flux3-video (BFL videos); half of them 40 days old.
async function reportFilters(page, shotDir) {
  const now = Math.floor(Date.now() / 1000), models = ['gpt2', 'bfl-flux2-pro', 'bfl-flux3-video'];
  const fake = Array.from({ length: 12 }, (_, i) => ({ id: `rf${i}`, model: models[i % 3], created: now - (i < 6 ? 60 * i : 40 * 86400 + i), accepted_generations: 1,
    prompt: i % 2 ? `odd filter words ${i}` : `even filter words ${i}`, jobs: [{ id: `rfj${i}`, status: 'done', files: i % 4 ? [] : [`/nowhere/rf${i} +++.png`, `/nowhere/rf${i}.png`], faves: i % 4 ? {} : { [`/nowhere/rf${i} +++.png`]: ' +++' } }],
    aspect: ['16:9', '4:5', '1:1', '9:16'][i % 4], resolution: i % 2 ? '4k' : '1k', refs: i % 3 ? 0 : 1 }));
  const asked = [];
  await page.route(BATCHES_URL, r => { asked.push(new URL(r.request().url()).search); r.fulfill({ contentType: 'application/json', body: JSON.stringify(fake) }); });
  await page.evaluate(() => poll()); await page.waitForTimeout(300);
  const look = () => page.evaluate(() => { const btn = document.getElementById('rfilterbtn'), p = document.getElementById('rfilters'), r = p.getBoundingClientRect();
    return { on: btn.classList.contains('on'), btnTop: Math.round(btn.getBoundingClientRect().top), open: !p.hidden, expanded: btn.getAttribute('aria-expanded'),
      inView: r.left >= 0 && r.right <= innerWidth && r.bottom <= innerHeight, models: ['gpt2', 'bfl-flux2-pro', 'bfl-flux3-video'].filter(m => p.querySelector(`[data-rf=models][value="${m}"]`)).length,
      providers: p.querySelectorAll('[data-rf=providers]').length, allProviders: Object.keys(state.server.provider_labels).length, checked: [...p.querySelectorAll('input:checked')].map(x => x.value).filter(Boolean).join(','),
      batches: document.querySelectorAll('#out .batch').length, imgs: document.querySelectorAll('#out .tile img').length, aspects: p.querySelectorAll('[data-rf=aspects]').length, aspectIcons: p.querySelectorAll('[data-rf=aspects] + .ar').length,
      resolutions: [...p.querySelectorAll('[data-rf=resolutions]')].map(x => x.value).join(','),
      secs: p.querySelectorAll('details[data-rf-sec]').length, secsOpen: p.querySelectorAll('details[data-rf-sec][open]').length, lit: [...p.querySelectorAll('summary.set')].map(x => x.parentNode.dataset.rfSec).join(','),
      reset: (() => { const x = p.querySelector('.rf-reset'), s = p.querySelector('summary'); if (!x || p.hidden) return null; const b = x.getBoundingClientRect(), h = s.getBoundingClientRect();
        return { disabled: x.disabled, right: Math.round(r.right - b.right), top: Math.round(b.top - r.top), besideHeading: b.top < h.bottom && b.bottom > h.top && b.left > h.left + 60, clears: p.querySelectorAll('[data-rf-clear]').length }; })() }; });
  const pick = sel => page.evaluate(sel => { const x = document.querySelector('#rfilters ' + sel); x.click(); }, sel);
  const r = { start: await look() };
  await page.evaluate(() => { try { localStorage.removeItem('rfOpened'); } catch {} });
  await page.click('#rfilterbtn'); await page.waitForTimeout(150); r.opened = await look();
  r.focusedHeading = await page.evaluate(() => document.activeElement?.tagName === 'SUMMARY');
  // every section starts closed; a click on each heading opens it
  for (const k of await page.evaluate(() => [...document.querySelectorAll('#rfilters details[data-rf-sec]')].map(d => d.dataset.rfSec)))
    await page.click(`#rfilters details[data-rf-sec="${k}"] > summary`);
  await page.waitForTimeout(100); r.allOpen = await look();
  await page.click('#rfilters details[data-rf-sec=refs] > summary'); await page.waitForTimeout(100);
  if (shotDir) await page.screenshot({ path: path.join(shotDir, 'filters.png'), clip: { x: 700, y: 0, width: 700, height: 600 } });
  await pick('[data-rf=models][value=gpt2]'); await page.waitForTimeout(100); r.model = await look();
  if (shotDir) { await page.evaluate(() => { document.getElementById('rfilters').scrollTop = 0; }); await page.locator('#rfilters').screenshot({ path: path.join(shotDir, 'filters-top.png') }); }
  await page.evaluate(() => poll()); await page.waitForTimeout(300); r.polled = await look();
  await pick('[data-rf=models][value=gpt2]'); await pick('[name=rf-type][value=video]'); await page.waitForTimeout(100); r.video = await look();
  await pick('[name=rf-type][value=""]'); await pick('[data-rf=providers][value=bfl]'); await page.waitForTimeout(100); r.provider = await look();
  r.askedProvider = asked.at(-1);
  await page.selectOption('#rfilters [data-rf=date]', 'today'); await page.waitForTimeout(100); r.today = await look();
  r.askedToday = asked.at(-1);
  r.rangeHidden = await page.evaluate(() => document.querySelector('#rfilters .rf-range').hidden);
  await page.evaluate(() => { const q = document.getElementById('rsearchq'); q.value = 'odd'; q.dispatchEvent(new Event('input')); }); await page.waitForTimeout(100);
  r.searched = await look();
  await page.evaluate(() => { const q = document.getElementById('rsearchq'); q.value = ''; q.dispatchEvent(new Event('input')); });
  await page.focus('#rfilters [data-rf=date]'); await page.keyboard.press('Escape'); await page.waitForTimeout(100); r.escaped = await look();
  await page.click('#rfilterbtn'); await page.waitForTimeout(100); r.reopened = await look();
  r.refsClosed = await page.evaluate(() => !document.querySelector('#rfilters details[data-rf-sec=refs]').open);
  await page.click('#rfilters details[data-rf-sec=refs] > summary'); await page.waitForTimeout(100);
  await pick('[data-rf-clear]'); await page.waitForTimeout(100); r.cleared = await look();
  r.askedCleared = asked.at(-1);
  await pick('[name=rf-shape][value=portrait]'); await page.waitForTimeout(100); r.portrait = await look();
  await pick('[data-rf=aspects][value="9:16"]'); await page.waitForTimeout(100); r.tall = await look();
  r.askedTall = asked.at(-1);
  await pick('[data-rf-clear]'); await pick('[name=rf-refs][value=with]'); await page.waitForTimeout(100); r.withRefs = await look();
  await pick('[data-rf=resolutions][value="4k"]'); await page.waitForTimeout(100); r.refs4k = await look();
  r.askedRefs4k = asked.at(-1);
  await pick('[name=rf-refs][value=without]'); await page.waitForTimeout(100); r.noRefs4k = await look();
  await pick('[data-rf-clear]'); await page.waitForTimeout(100); r.allImgs = (await look()).imgs;
  await pick('[name=rf-fave][value=only]'); await page.waitForTimeout(100); r.faves = await look();
  r.askedFaves = asked.at(-1);
  await pick('[data-rf-clear]'); await page.waitForTimeout(100);
  await page.mouse.click(200, 850); await page.waitForTimeout(100); r.outside = await look();
  await page.unroute(BATCHES_URL); await page.evaluate(() => poll()); await page.waitForTimeout(300);
  return r;
}
const filterFailures = r => [
  ...(r.start.on || r.start.open || r.start.batches !== 12 ? ['filters set or open at first, or results missing: ' + JSON.stringify(r.start)] : []),
  ...(r.start.btnTop < 4 ? ['the filter button sits against the top screen edge'] : []),
  ...(!r.opened.open || r.opened.expanded !== 'true' || !r.opened.inView || r.opened.models !== 3 || r.opened.providers !== r.opened.allProviders || r.opened.allProviders < 2 ? ['the filter panel did not open in view with the 3 result models and every provider: ' + JSON.stringify(r.opened)] : []),
  ...(r.opened.secs < 6 || r.opened.secsOpen !== 0 || !r.focusedHeading ? ['the filter sections did not all start closed with the first heading focused: ' + JSON.stringify([r.opened.secs, r.opened.secsOpen, r.focusedHeading])] : []),
  ...(r.allOpen.secsOpen !== r.allOpen.secs ? ['a click on a section heading did not open it: ' + JSON.stringify(r.allOpen)] : []),
  ...(r.reopened.secsOpen !== r.reopened.secs - 1 || !r.refsClosed ? ['the reopened panel did not keep the opened and closed sections: ' + JSON.stringify([r.reopened.secs, r.reopened.secsOpen, r.refsClosed])] : []),
  ...(r.model.lit !== 'model' || r.provider.lit !== 'provider' ? ['a set filter did not light its section heading: ' + JSON.stringify([r.model.lit, r.provider.lit])] : []),
  ...(r.model.batches !== 4 || !r.model.on ? ['the model filter did not keep only gpt2 or light the funnel: ' + JSON.stringify(r.model)] : []),
  ...(!r.polled.open || r.polled.checked !== 'gpt2' || r.polled.batches !== 4 ? ['a poll closed the panel or lost the model tick: ' + JSON.stringify(r.polled)] : []),
  ...(r.video.batches !== 4 ? ['the Videos filter did not keep only the video batches: ' + r.video.batches] : []),
  ...(r.provider.batches !== 8 ? ['the BFL provider filter did not keep only its batches: ' + r.provider.batches] : []),
  ...(r.today.batches !== 4 || !r.rangeHidden ? ['the Today filter did not combine with the provider filter, or showed the range days: ' + r.today.batches] : []),
  ...(r.searched.batches !== 2 ? ['the filters did not combine with the search: ' + r.searched.batches] : []),
  ...(r.escaped.open || r.escaped.expanded !== 'false' || !r.escaped.on || r.escaped.batches !== 4 ? ['Esc did not close the panel while keeping the filters: ' + JSON.stringify(r.escaped)] : []),
  ...(!r.reopened.open || !r.reopened.checked.includes('bfl') ? ['the reopened panel lost the set filters: ' + JSON.stringify(r.reopened)] : []),
  ...(r.cleared.on || r.cleared.batches !== 12 ? ['Clear filters did not bring back every result: ' + JSON.stringify(r.cleared)] : []),
  ...(!r.opened.reset || !r.opened.reset.disabled || r.opened.reset.right > 16 || r.opened.reset.top > 16 || !r.opened.reset.besideHeading || r.opened.reset.clears !== 1
    || r.model.reset?.disabled !== false || r.cleared.reset?.disabled !== true ? ['the reset button is not alone at the panel\'s top right beside the first heading, or not disabled exactly while no filter is set: ' + JSON.stringify([r.opened.reset, r.model.reset, r.cleared.reset])] : []),
  ...(r.outside.open ? ['a click outside did not close the panel'] : []),
  ...(r.opened.aspects < 4 || r.opened.aspectIcons !== r.opened.aspects || !/^1k,(.*,)?4k/.test(r.opened.resolutions) ? ['the panel did not list the aspect ratios with their shapes and the resolutions in size order: ' + JSON.stringify(r.opened)] : []),
  ...(r.portrait.batches !== 6 || r.tall.batches !== 3 || r.askedTall !== '?aspect=9%3A16&shape=portrait' ? ['the shape and aspect ratio filters did not keep the portrait and 9:16 results: ' + JSON.stringify([r.portrait.batches, r.tall.batches, r.askedTall])] : []),
  ...(r.withRefs.batches !== 4 || r.refs4k.batches !== 2 || r.noRefs4k.batches !== 4 || r.askedRefs4k !== '?resolution=4k&refs=with' ? ['the reference image and resolution filters did not narrow the results: ' + JSON.stringify([r.withRefs.batches, r.refs4k.batches, r.noRefs4k.batches, r.askedRefs4k])] : []),
  ...(r.allImgs !== 6 || r.faves.batches !== 3 || r.faves.imgs !== 3 || r.faves.lit !== 'fave' || r.askedFaves !== '?fave=only' ? ['the Faves filter did not keep only the fave images: ' + JSON.stringify([r.allImgs, r.faves.batches, r.faves.imgs, r.faves.lit, r.askedFaves])] : []),
  ...(r.askedProvider !== '?provider=bfl' || !/^\?provider=bfl&after=\d+$/.test(r.askedToday || '') || r.askedCleared !== '' ? ['the filters were not sent to the server to search the whole history: ' + JSON.stringify([r.askedProvider, r.askedToday, r.askedCleared])] : []),
];
// Filters batch 3: a click on a batch's prompt shows that prompt's batches across models; the saved prompts search draws up the results.
async function reportSamePrompt(page, shotDir) {
  const now = Math.floor(Date.now() / 1000);
  const rows = [['gpt2', 'shared fox prompt'], ['bfl-flux2-pro', 'shared fox prompt'], ['bfl-flux3-video', 'shared  fox prompt '], ['gpt2', 'other owl prompt'],
    ['gpt2', 'third crane'], ['seedream5-pro', 'fourth stork']];
  const fake = rows.map(([model, prompt], i) => ({ id: `sp${i}`, model, created: now - 60 * i, accepted_generations: 1, prompt, aspect: '5:4', resolution: '1k', refs: 0, settings: {format: i % 2 ? 'jpeg' : 'png', options: {quality: 'low'}},
    jobs: [{ id: `spj${i}`, status: 'done', files: [] }] }));
  const saved = [{ id: 'ps1', text: 'shared fox prompt', kind: 'image' }, { id: 'ps2', text: 'other owl prompt', kind: 'image' }, { id: 'ps3', text: 'never made heron', kind: 'image' }];
  fake[5].settings.options = {prompt_optimization_mode: 'standard'};
  const asked = [];
  await page.route(BATCHES_URL, r => { asked.push(new URL(r.request().url()).search); r.fulfill({ contentType: 'application/json', body: JSON.stringify(fake) }); });
  const before = await page.evaluate(sp => { const was = { prompts: state.allPrompts, prompt: document.getElementById('prompt').value }; setPrompts(sp); return was; }, saved);
  await page.evaluate(() => poll()); await page.waitForTimeout(300);
  const look = () => page.evaluate(() => ({ batches: document.querySelectorAll('#out .batch').length, on: document.getElementById('rfilterbtn').classList.contains('on'),
    search: document.getElementById('rsearchq').value, searchOpen: document.getElementById('rsearch').classList.contains('open'),
    psearch: document.getElementById('psearch').value, listOpen: document.getElementById('plist').style.display === 'block',
    active: document.querySelector('#prows .prow.active')?.dataset.pid || '' }));
  const settle = async () => { await page.waitForTimeout(400); return look(); };
  const r = { start: await look() };
  const modelName = '#out [data-bid=sp0] .bh b';
  await page.hover(modelName);
  r.modelHover = await page.$eval(modelName, el => {
    const pop = el.querySelector('[role=tooltip]'), prompt = el.closest('.bh').querySelector('.prompt-wrap .prompt-popover');
    const before = el.getBoundingClientRect(), box = pop.getBoundingClientRect(), style = getComputedStyle(pop), other = getComputedStyle(prompt);
    const text = document.createRange(); text.selectNodeContents(pop);
    const compact = Math.abs(box.width - text.getBoundingClientRect().width - 26) < 2;
    const beside = Math.abs(box.left - before.left) < 2 && Math.abs(box.top - before.bottom) < 2;
    pop.style.display = 'none'; const after = el.getBoundingClientRect(); pop.style.display = '';
    return {title: pop.textContent, compact, beside, aligned: style.textAlign === 'left', sameSize: before.width === after.width && before.height === after.height,
      styled: style.display === 'block' && ['fontSize','fontWeight','lineHeight','padding','backgroundColor','borderRadius'].every(k => style[k] === other[k]), native: el.hasAttribute('title')};
  });
  if (shotDir) await page.screenshot({ path: path.join(shotDir, 'model-settings.png') });
  await page.mouse.move(1300, 850);
  await page.focus(modelName);
  r.modelFocus = await page.$eval(modelName, el => {
    const box = el.querySelector('[role=tooltip]').getBoundingClientRect(), rect = el.getBoundingClientRect();
    return box.width > 0 && Math.abs(box.left - rect.left) < 2;
  });
  await page.hover('#out [data-bid=sp5] .bh b');
  r.seedreamSettings = await page.$eval('#out [data-bid=sp5] .bh [role=tooltip]', el => ({text: el.textContent, visible: getComputedStyle(el).display === 'block'}));
  await page.click('#out [data-bid=sp0] .bh .p'); r.same = await settle(); r.askedSame = asked.at(-1);
  await page.click('#rfilterbtn'); await page.waitForTimeout(150);
  r.panel = await page.evaluate(() => { const x = document.querySelector('#rfilters .rf-prompt [data-rf=prompt]'); return { shown: !!x, checked: !!x?.checked,
    first: document.querySelector('#rfilters details')?.classList.contains('rf-prompt') }; });
  if (shotDir) await page.screenshot({ path: path.join(shotDir, 'same-prompt.png'), clip: { x: 700, y: 0, width: 700, height: 600 } });
  await page.evaluate(() => document.querySelector('#rfilters [data-rf=prompt]').click()); r.unticked = await settle();
  await page.keyboard.press('Escape');
  await page.click('#out [data-bid=sp3] .bh .p'); r.other = await settle();
  await page.focus('#out [data-bid=sp3] .bh .p'); await page.keyboard.press('Enter'); r.otherAgain = await settle();
  // the saved prompts search
  await page.click('#pbtn'); await page.waitForTimeout(100);
  await page.type('#psearch', 'fox'); r.typed = await settle(); r.askedTyped = asked.at(-1);
  await page.fill('#psearch', 'prompt'); r.wider = await settle();
  await page.hover('#prows [data-pid=ps2]'); r.hovered = await settle(); r.askedHovered = asked.at(-1);
  await page.mouse.move(1300, 850); r.left = await settle();
  await page.focus('#psearch'); await page.keyboard.press('ArrowDown'); r.arrowed = await settle();
  await page.keyboard.press('ArrowUp'); r.arrowedBack = await settle();
  await page.keyboard.press('Escape'); r.closed = await settle(); r.askedClosed = asked.at(-1);
  await page.click('#pbtn'); await page.waitForTimeout(100);
  await page.type('#psearch', 'heron'); r.never = await settle();
  await page.hover('#prows [data-pid=ps3]'); r.neverHovered = await settle();
  await page.click('#prows [data-pid=ps3] span'); r.picked = await settle();
  r.pickedPrompt = await page.evaluate(() => document.getElementById('prompt').value);
  await page.evaluate(b => { setPrompts(b.prompts); const t = document.getElementById('prompt'); t.value = b.prompt; t.dispatchEvent(new Event('input', { bubbles: true })); }, before);
  await page.unroute(BATCHES_URL); await page.evaluate(() => poll()); await page.waitForTimeout(300);
  return r;
}
const samePromptFailures = r => [
  ...(r.seedreamSettings.text !== '1k 5:4' || !r.seedreamSettings.visible ? ['Seedream 5 settings popup includes prompt optimization or file format: ' + JSON.stringify(r.seedreamSettings)] : []),
  ...(r.modelHover.title !== 'low 1k 5:4' || !r.modelHover.sameSize || !r.modelHover.compact || !r.modelHover.beside || !r.modelHover.aligned || !r.modelFocus || !r.modelHover.styled || r.modelHover.native ? ['Model settings hover or header size: ' + JSON.stringify(r.modelHover)] : []),
  ...(r.start.batches !== 6 || r.start.on ? ['the Same prompt check did not start with all 6 results: ' + JSON.stringify(r.start)] : []),
  ...(r.same.batches !== 3 || !r.same.on || r.askedSame !== '?prompt=shared+fox+prompt' ? ['a click on a prompt did not show that prompt\'s 3 batches across models: ' + JSON.stringify([r.same, r.askedSame])] : []),
  ...(!r.panel.shown || !r.panel.checked || !r.panel.first ? ['the filter panel did not show the Same prompt filter first and ticked: ' + JSON.stringify(r.panel)] : []),
  ...(r.unticked.batches !== 6 || r.unticked.on ? ['unticking Same prompt did not bring back every result: ' + JSON.stringify(r.unticked)] : []),
  ...(r.other.batches !== 1 || r.otherAgain.batches !== 6 ? ['a second click (Enter) on the same prompt did not bring back every result: ' + JSON.stringify([r.other, r.otherAgain])] : []),
  ...(r.typed.batches !== 3 || r.typed.search !== 'fox' || !r.typed.searchOpen || r.askedTyped !== '?q=fox' ? ['typing in the saved prompts search did not filter the results through the title bar search: ' + JSON.stringify([r.typed, r.askedTyped])] : []),
  ...(r.wider.batches !== 4 ? ['the saved prompts search words did not filter the results: ' + JSON.stringify(r.wider)] : []),
  ...(r.hovered.batches !== 1 || r.askedHovered !== '?q=prompt&prompt=other+owl+prompt' || r.left.batches !== 4 ? ['hovering a saved prompt did not narrow the results to its batches, or leaving did not undo it: ' + JSON.stringify([r.hovered, r.askedHovered, r.left])] : []),
  ...(r.arrowed.batches !== 3 || r.arrowed.active !== 'ps1' || r.arrowedBack.batches !== 4 || r.arrowedBack.active ? ['arrowing to a saved prompt did not narrow the results: ' + JSON.stringify([r.arrowed, r.arrowedBack])] : []),
  ...(r.closed.listOpen || r.closed.batches !== 6 || r.closed.search || r.closed.searchOpen || r.closed.psearch || r.askedClosed !== '' ? ['closing the saved prompts list did not put every result back and empty both searches: ' + JSON.stringify([r.closed, r.askedClosed])] : []),
  ...(r.never.batches !== 0 || r.neverHovered.batches !== 0 ? ['a saved prompt never generated drew up results: ' + JSON.stringify([r.never, r.neverHovered])] : []),
  ...(r.picked.listOpen || r.picked.batches !== 6 || r.picked.psearch || r.picked.search || r.pickedPrompt !== 'never made heron' ? ['picking a saved prompt did not put every result back: ' + JSON.stringify([r.picked, r.pickedPrompt])] : []),
];
/** ⤓ Export .txt: a click asks for the first output's name; dropped on a result of its batch, for that result's; dropped on another batch's result, nothing. */
async function reportExportDrag(page) {
  const now = Math.floor(Date.now() / 1000);
  const fake = [['ex0', ['/x/ex0-1.png', '/x/ex0-2.png']], ['ex1', ['/x/ex1-1.png']]].map(([id, files], i) => ({ id, model: 'gpt2', created: now - 60 * i,
    accepted_generations: files.length, prompt: 'export ' + id, aspect: '1:1', resolution: '1k', refs: 0,
    jobs: files.map((f, k) => ({ id: `${id}j${k}`, index: k, status: 'done', files: [f] })) }));
  const asked = [];
  await page.route(BATCHES_URL, r => r.fulfill({ contentType: 'application/json', body: JSON.stringify(fake) }));
  await page.route('**/api/export-info', r => { asked.push(JSON.parse(r.request().postData())); r.fulfill({ contentType: 'application/json', body: JSON.stringify({ path: '/x/saved.txt' }) }); });
  await page.evaluate(() => poll()); await page.waitForTimeout(300);
  const btn = '#out [data-export=ex0]', tile = f => `#out .tile:has(img[data-full="${encodeURIComponent(f)}"])`;
  const r = { draggable: await page.$eval(btn, b => b.draggable && b.getAttribute('role') === 'button') };
  r.size = await page.evaluate(() => [document.querySelector('#out [data-export=ex0]'), document.querySelector('#out [data-draft=ex0]')]
    .map(b => { const x = b.getBoundingClientRect(), c = getComputedStyle(b); return [Math.round(x.height * 10) / 10, c.fontSize, c.paddingTop, c.paddingLeft]; }));
  await page.click(btn); await page.waitForTimeout(200); r.click = asked.at(-1); r.label = await page.textContent(btn);
  await page.dragAndDrop(btn, tile('/x/ex0-2.png')); await page.waitForTimeout(200); r.dropped = asked.at(-1);
  await page.dragAndDrop(btn, tile('/x/ex1-1.png')); await page.waitForTimeout(200); r.other = asked.length;
  r.over = await page.evaluate(() => document.querySelectorAll('#out .tile.over').length);
  // A real mouse drag: the hint shown from hovering the chip stays hidden over the drop target until the drag ends.
  const hint = () => page.evaluate(() => !document.querySelector('.mc-tooltip')?.hidden);
  const at = async sel => { const b = await page.$eval(sel, e => { const r = e.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }); return b; };
  await page.locator(tile('/x/ex0-1.png')).scrollIntoViewIfNeeded(); await page.locator(btn).scrollIntoViewIfNeeded();
  const [bx, by] = await at(btn), [tx, ty] = await at(tile('/x/ex0-1.png'));
  await page.mouse.move(1, 1); await page.mouse.click(1, 1); await page.waitForTimeout(150);
  await page.mouse.move(bx, by); await page.waitForTimeout(800); r.hoverHint = await hint();
  await page.mouse.down(); await page.mouse.move(bx + 10, by + 10, { steps: 3 }); await page.mouse.move(tx, ty, { steps: 10 });
  // Some browsers send pointer events mid-drag; replay the pointer crossing another control and then the chip.
  for (const sel of ['#out [data-draft=ex0]', btn]) await page.$eval(sel, b => b.dispatchEvent(new PointerEvent('pointerover', { bubbles: true })));
  await page.waitForTimeout(800); r.dragHint = await hint();
  await page.mouse.up(); await page.waitForTimeout(200); asked.pop();
  await page.mouse.move(1, 1); await page.mouse.click(1, 1);
  await page.focus(btn); await page.keyboard.press('Enter'); await page.waitForTimeout(200); r.key = asked.at(-1); r.count = asked.length;
  await page.unroute('**/api/export-info'); await page.unroute(BATCHES_URL); await page.evaluate(() => poll()); await page.waitForTimeout(300);
  return r;
}
const exportDragFailures = r => [
  ...(!r.draggable ? ['Export .txt is not a draggable button'] : []),
  ...(JSON.stringify(r.size[0]) !== JSON.stringify(r.size[1]) ? ['Export .txt is not the size of Reopen settings (height, font size, padding): ' + JSON.stringify(r.size)] : []),
  ...(JSON.stringify(r.click) !== '{"batch":"ex0"}' || !r.label.includes('✓') ? ['a click on Export .txt did not ask for the first output\'s name: ' + JSON.stringify(r)] : []),
  ...(JSON.stringify(r.dropped) !== '{"batch":"ex0","file":"/x/ex0-2.png"}' ? ['Export .txt dropped on a result did not name the .txt after it: ' + JSON.stringify(r)] : []),
  ...(r.other !== 2 || r.over ? ['Export .txt dropped on another batch\'s result saved a .txt or left a lit tile: ' + JSON.stringify(r)] : []),
  ...(!r.hoverHint || r.dragHint ? ['Export .txt showed its hint while dragged over a result (or no hint on hover): ' + JSON.stringify([r.hoverHint, r.dragHint])] : []),
  ...(JSON.stringify(r.key) !== '{"batch":"ex0"}' || r.count !== 3 ? ['Enter on Export .txt did not save the .txt: ' + JSON.stringify(r)] : []),
];
/** ☆ fave star: shown on hover, a click asks to make a fave with on:true; a fave's ★ (from the job's faves record, not the name) shows
 *  without hover and asks to undo; videos have one too, under their Copy button. In the result viewer * toggles the fave of the result
 *  on screen, and its corner star follows it. The Options fave mark is saved, and the stars' tooltips follow it. */
async function reportFave(page) {
  const now = Math.floor(Date.now() / 1000);
  let files = ['/x/fv-1.png', '/x/fv-2 +++.png', '/x/fv-3.mp4', '/x/fv-4 +++.png'], faves = { '/x/fv-2 +++.png': ' +++' };
  const fake = () => [{ id: 'fv', model: 'gpt2', created: now, accepted_generations: 4, prompt: 'fave check', aspect: '1:1', resolution: '1k', refs: 0,
    jobs: files.map((f, k) => ({ id: `fvj${k}`, index: k, status: 'done', files: [f], faves: f in faves ? { [f]: faves[f] } : {} })) }];
  const asked = [];
  await page.route(BATCHES_URL, r => r.fulfill({ contentType: 'application/json', body: JSON.stringify(fake()) }));
  await page.route('**/api/fave', r => { const q = JSON.parse(r.request().postData()); asked.push(q);
    const path = q.on ? q.file.replace(/\.(png|mp4)$/, ' +++.$1') : q.file.replace(/ \+\+\+\.(png|mp4)$/, '.$1'); files = files.map(f => f === q.file ? path : f);
    delete faves[q.file]; if (q.on) faves[path] = ' +++';
    r.fulfill({ contentType: 'application/json', body: JSON.stringify({ path }) }); });
  await page.evaluate(() => poll()); await page.waitForTimeout(300);
  const star = f => `#out [data-fave="${encodeURIComponent(f)}"]`;
  const look = sel => page.$eval(sel, b => ({ text: b.textContent, opacity: getComputedStyle(b).opacity, pressed: b.getAttribute('aria-pressed') }));
  const r = { stars: await page.$$eval('#out [data-fave]', x => x.length), plain: await look(star('/x/fv-1.png')), fave: await look(star('/x/fv-2 +++.png')),
    named: await look(star('/x/fv-4 +++.png')) };
  await page.hover(`#out .tile:has([data-fave="${encodeURIComponent('/x/fv-1.png')}"])`); r.hovered = await look(star('/x/fv-1.png'));
  await page.click(star('/x/fv-1.png')); await page.waitForTimeout(400); r.click = asked.at(-1);
  r.after = await page.$$eval('#out [data-fave].on', x => x.map(b => decodeURIComponent(b.dataset.fave)).sort());
  await page.click(star('/x/fv-2 +++.png')); await page.waitForTimeout(400); r.unclick = asked.at(-1);
  r.top = await page.$eval(star('/x/fv-1 +++.png'), b => Math.round(b.getBoundingClientRect().top - b.closest('.tile').getBoundingClientRect().top));
  const tip = f => page.$eval(star(f), b => b.dataset.tooltip);
  r.tips = [await tip('/x/fv-1 +++.png'), await tip('/x/fv-2.png')];
  // Options → Fave mark: saved through /api/options; the plain image's tooltip follows it, a fave's keeps its own mark
  const options = [];
  await page.route('**/api/options', r2 => { const q = JSON.parse(r2.request().postData()); options.push(q);
    r2.fulfill({ contentType: 'application/json', body: JSON.stringify({ fave_mark: q.fave_mark.trim() ? q.fave_mark : '' }) }); });
  r.markShown = await page.$eval('#favemark', x => x.value);
  for (const mark of ['_pick', '  ']) {
    await page.$eval('#favemark', (x, v) => { x.value = v; x.dispatchEvent(new Event('change')); }, mark); await page.waitForTimeout(300);
    r.tips.push(await tip('/x/fv-2.png'), await tip('/x/fv-1 +++.png'));
  }
  r.options = [...options]; r.markAfter = await page.$eval('#favemark', x => x.value);
  await page.$eval('#favemark', x => { x.value = ' +++'; x.dispatchEvent(new Event('change')); }); await page.waitForTimeout(200);
  await page.unroute('**/api/options');
  // the video's star sits under its Copy button, clear of the Frame and Copy row; a click makes the video a fave
  r.vidTop = await page.$eval(star('/x/fv-3.mp4'), b => { const c = b.closest('.tile').querySelector('[data-copy]').getBoundingClientRect();
    return Math.round(b.getBoundingClientRect().top - c.bottom); });
  await page.hover(`#out .tile:has([data-fave="${encodeURIComponent('/x/fv-3.mp4')}"])`); r.vidHovered = await look(star('/x/fv-3.mp4'));
  await page.click(star('/x/fv-3.mp4')); await page.waitForTimeout(400); r.vidClick = asked.at(-1); r.vidAfter = await look(star('/x/fv-3 +++.mp4'));
  // the viewer: * marks the image on screen and its corner star lights; * again unmarks it; the video keeps its place as it is renamed
  await page.click(`#out img[data-full="${encodeURIComponent('/x/fv-2.png')}"]`); await page.waitForTimeout(500);
  const lb = () => page.$eval('#lbfave', b => ({ text: b.textContent, pressed: b.getAttribute('aria-pressed'), hidden: b.hidden,
    top: Math.round(b.getBoundingClientRect().top), file: decodeURIComponent(document.getElementById('lbimg').dataset.file) }));
  r.lb = [await lb()];
  await page.keyboard.press('*'); await page.waitForTimeout(400); r.lbKey = asked.at(-1); r.lb.push(await lb());
  await page.keyboard.press('ArrowRight'); await page.keyboard.press('ArrowLeft'); await page.waitForTimeout(200); r.lb.push(await lb());
  await page.keyboard.press('*'); await page.waitForTimeout(400); r.lbKey2 = asked.at(-1); r.lb.push(await lb());
  // stepping right after * while the results refresh is still on its way keeps the viewing order: the neighbour, not the first result
  let release; const held = new Promise(ok => { release = ok; });
  const hold = async r2 => { await held; r2.fulfill({ contentType: 'application/json', body: JSON.stringify(fake()) }).catch(() => {}); };
  await page.route(BATCHES_URL, hold);
  await page.keyboard.press('*'); await page.waitForTimeout(300); r.lbRace = [asked.at(-1)];
  await page.keyboard.press('ArrowRight'); await page.waitForTimeout(100); r.lbRace.push((await lb()).file);
  await page.keyboard.press('ArrowLeft'); await page.waitForTimeout(100); r.lbRace.push((await lb()).file);
  release(); await page.unroute(BATCHES_URL, hold); await page.evaluate(() => poll()); await page.waitForTimeout(300);
  await page.keyboard.press('*'); await page.waitForTimeout(400);   // unmarked again for the click below
  await page.click('#lbfave'); await page.waitForTimeout(400); r.lbClick = asked.at(-1); r.lbOpen = await page.$eval('#lb', x => x.style.display);
  await page.keyboard.press('Escape'); await page.waitForTimeout(200);
  await page.unroute('**/api/fave'); await page.unroute(BATCHES_URL); await page.evaluate(() => poll()); await page.waitForTimeout(300);
  return r;
}
// Failed tiles reuse the result copy action, with matching dimensions at the bottom right.
async function reportFailedCopy(page) {
  const prompt = 'A blue cube, no blue, a red cube';
  const fake = [{id: 'failed-copy', model: 'gpt2', created: Date.now() / 1000, prompt, aspect: '1:1',
    jobs: [{id: 'fc-done', status: 'done', files: ['/x/copy.png']},
      {id: 'fc-retry', status: 'failed', error: 'Request failed', files: []},
      {id: 'fc-resume', status: 'failed', error: 'Request interrupted', resumable: true, files: []}]}];
  await page.route(BATCHES_URL, r => r.fulfill({contentType: 'application/json', body: JSON.stringify(fake)}));
  await page.evaluate(() => poll());
  await page.waitForSelector('#out .bad [data-copy]');
  await page.context().grantPermissions(['clipboard-read', 'clipboard-write']);
  const dimensions = await page.$$eval('#out [data-copy]', buttons => buttons.map(b => {
    const box = b.getBoundingClientRect(), tile = b.closest('.tile').getBoundingClientRect();
    return {width: box.width, height: box.height, right: tile.right - box.right, bottom: tile.bottom - box.bottom};
  }));
  const hints = await page.$$eval('#out [data-copy]', buttons => buttons.map(b => b.dataset.tooltip));
  const copied = [];
  for (const retry of ['fc-retry', 'fc-resume']) {
    await page.click(`#out .bad:has([data-retry="${retry}"]) [data-copy]`);
    copied.push(await page.evaluate(() => navigator.clipboard.readText()));
  }
  const labels = await page.$$eval('#out [data-retry]', buttons => buttons.map(b => b.textContent).sort());
  await page.unroute(BATCHES_URL); await page.evaluate(() => poll());
  return {copied: copied.every(p => p === prompt), dimensions, labels, hints};
}
const failedCopyFailures = r => [
  ...(r.hints.some(hint => hint !== 'Copy prompt to clipboard') ? ['Result copy hint: ' + JSON.stringify(r.hints)] : []),
  ...(!r.copied || r.labels.join() !== 'Resume,Retry' ? ['Failed result prompt copy or retry/resume labels failed: ' + JSON.stringify(r)] : []),
  ...(r.dimensions.length !== 3 || r.dimensions.some(d => d.width !== r.dimensions[0].width || d.height !== r.dimensions[0].height || Math.abs(d.right - 7) > 1 || Math.abs(d.bottom - 7) > 1)
    ? ['Failed result copy button differs in size or bottom-right placement: ' + JSON.stringify(r)] : []),
];
// A mocked running batch: a job due in 42 s counts down on its tile, one past due counts up with "+", one without
// history shows no countdown; the countdown ticks in place, so a poll does not rebuild the batch.
async function reportCountdown(page) {
  const now = Date.now() / 1000;
  const fake = [{ id: 'cd', model: 'gpt2', created: now - 60, accepted_generations: 3, prompt: 'countdown check', aspect: '1:1', resolution: '1k', refs: 0,
    jobs: [{ id: 'cdj0', index: 0, status: 'running', files: [], due: Math.round(now + 42) },
      { id: 'cdj1', index: 1, status: 'running', files: [], due: Math.round(now - 8) },
      { id: 'cdj2', index: 2, status: 'running', files: [], due: null }] }];
  await page.route(BATCHES_URL, r => r.fulfill({ contentType: 'application/json', body: JSON.stringify(fake) }));
  await page.evaluate(() => poll()); await page.waitForTimeout(300);
  const read = () => page.$$eval('#out .eta', x => x.map(e => e.textContent));
  const r = { first: await read(), running: await page.$$eval('#out .tile', x => x.filter(t => t.textContent.includes('running')).length) };
  await page.evaluate(() => { document.querySelector('#out .eta').dataset.mark = '1'; });
  await page.waitForTimeout(2200); await page.evaluate(() => poll()); await page.waitForTimeout(300);
  r.later = await read(); r.kept = await page.$$eval('#out .eta[data-mark]', x => x.length);
  r.text = await page.$eval('#out [data-bid="cd"]', b => b.textContent);
  await page.unroute(BATCHES_URL); await page.evaluate(() => poll()); await page.waitForTimeout(300);
  return r;
}
const secs = t => { const m = /^\+?(\d+):(\d\d)$/.exec(t || ''); return m ? +m[1] * 60 + +m[2] : NaN; };
const countdownFailures = r => [
  ...(r.running !== 3 || r.first.length !== 2 ? ['the countdown is not on exactly the running tiles with a due time: ' + JSON.stringify(r)] : []),
  // tiles run newest job first: [overdue, due in 42 s]; the due times are whole seconds, so allow one either way
  ...(!/^\+0:0[789]$/.test(r.first[0]) || !/^0:4[123]$/.test(r.first[1]) ? ['the countdown does not read +0:08 and 0:42: ' + JSON.stringify(r)] : []),
  ...(!(secs(r.later[0]) > secs(r.first[0])) || !r.later[0].startsWith('+') || !(secs(r.later[1]) < secs(r.first[1])) ? ['the countdown does not tick: ' + JSON.stringify(r)] : []),
  ...(r.kept !== 1 ? ['a poll rebuilt the running batch, resetting its countdown'] : []),
  ...(/~|estimat/i.test(r.text) ? ['the running tile hedges its countdown: ' + r.text] : []),
];
const faveFailures = r => [
  ...(r.stars !== 4 ? ['the fave star is not on each image and video: ' + JSON.stringify(r)] : []),
  ...(r.vidTop < 2 || r.vidTop > 8 || r.vidHovered.opacity !== '1' ? ['the video\'s star is not just under its Copy button, shown on hover: ' + JSON.stringify(r)] : []),
  ...(JSON.stringify(r.vidClick) !== '{"file":"/x/fv-3.mp4","on":true}' || r.vidAfter.text !== '★' ? ['a click on a video\'s ☆ did not make it a fave: ' + JSON.stringify(r)] : []),
  ...(r.lb[0].hidden || r.lb[0].text !== '☆' || r.lb[0].top < 8 ? ['the viewer\'s star is missing or flush with the top edge: ' + JSON.stringify(r.lb)] : []),
  ...(JSON.stringify(r.lbKey) !== '{"file":"/x/fv-2.png","on":true}' || r.lb[1].text !== '★' || r.lb[1].pressed !== 'true' || r.lb[1].file !== '/x/fv-2 +++.png'
    ? ['* in the viewer did not make the image on screen a fave: ' + JSON.stringify([r.lbKey, r.lb])] : []),
  ...(r.lb[2].text !== '★' || r.lb[2].file !== '/x/fv-2 +++.png' ? ['stepping away and back lost the renamed fave in the viewer: ' + JSON.stringify(r.lb)] : []),
  ...(JSON.stringify(r.lbRace) !== JSON.stringify([{ file: '/x/fv-2.png', on: true }, '/x/fv-1 +++.png', '/x/fv-2 +++.png'])
    ? ['stepping right after * (before the results refreshed) lost the viewing order: ' + JSON.stringify(r.lbRace)] : []),
  ...(JSON.stringify(r.lbKey2) !== '{"file":"/x/fv-2 +++.png","on":false}' || r.lb[3].text !== '☆' ? ['* on a fave in the viewer did not unmark it: ' + JSON.stringify([r.lbKey2, r.lb])] : []),
  ...(JSON.stringify(r.lbClick) !== '{"file":"/x/fv-2.png","on":true}' || r.lbOpen !== 'flex' ? ['a click on the viewer\'s star did not mark the fave, or closed the viewer: ' + JSON.stringify(r)] : []),
  ...(r.named.text !== '☆' || r.named.pressed !== 'false' ? ['a " +++" file name alone showed as a fave: ' + JSON.stringify(r.named)] : []),
  ...(r.markShown !== ' +++' || JSON.stringify(r.options) !== '[{"fave_mark":"_pick"},{"fave_mark":"  "}]' || r.markAfter !== '' ? ['the Fave mark option did not save: ' + JSON.stringify(r)] : []),
  ...(JSON.stringify(r.tips) !== JSON.stringify(['Fave. Click to remove +++ from the file name.', 'Mark as a fave: adds +++ to the file name',
    'Mark as a fave: adds _pick to the file name', 'Fave. Click to remove +++ from the file name.', 'Mark as a fave', 'Fave. Click to remove +++ from the file name.'])
    ? ['the star tooltips do not follow the fave mark: ' + JSON.stringify(r.tips)] : []),
  ...(r.plain.text !== '☆' || r.plain.opacity !== '0' || r.plain.pressed !== 'false' || r.hovered.opacity !== '1' ? ['a plain image\'s ☆ is not hidden until hover: ' + JSON.stringify(r)] : []),
  ...(r.fave.text !== '★' || r.fave.opacity !== '1' || r.fave.pressed !== 'true' ? ['a fave\'s ★ does not show without hover: ' + JSON.stringify(r)] : []),
  ...(JSON.stringify(r.click) !== '{"file":"/x/fv-1.png","on":true}' || JSON.stringify(r.after) !== '["/x/fv-1 +++.png","/x/fv-2 +++.png"]' ? ['a click on ☆ did not make the image a fave: ' + JSON.stringify(r)] : []),
  ...(JSON.stringify(r.unclick) !== '{"file":"/x/fv-2 +++.png","on":false}' ? ['a click on ★ did not unmark the fave: ' + JSON.stringify(r)] : []),
  ...(r.top !== 7 ? ['the star is not at the tile\'s top corner: ' + JSON.stringify(r)] : []),
];
// Normal 3D regression: one tiny local glTF, one edit, close/reopen. The full editor matrix is opt-in.
async function report3dViewer(page, shotDir) {
  const start = Date.now(), r = { lazy: await page.locator('#viewer3d iframe').count() === 0 };
  const prompt = await page.locator('#prompt').inputValue();
  await page.click('#open3d');
  const frame = await page.locator('#viewer3d iframe').elementHandle().then(el => el.contentFrame());
  await frame.waitForFunction(() => !!document.getElementById('hiddenInput')?.onchange, null, { polling: 50, timeout: 10000 });
  // No detailed floor/shadow rendering is needed for this local geometry check.
  await frame.evaluate(() => {
    for (const id of ['floorToggle', 'contactToggle', 'shadowToggle']) {
      const el = document.getElementById(id); el.checked = false; el.dispatchEvent(new Event('change'));
    }
  });
  const bin = Buffer.alloc(36); [-1, -1, 0, 1, -1, 0, 0, 1, 0].forEach((v, i) => bin.writeFloatLE(v, i * 4));
  const gltf = { asset: { version: '2.0' }, scene: 0, scenes: [{ nodes: [0] }], nodes: [{ mesh: 0 }],
    meshes: [{ primitives: [{ attributes: { POSITION: 0 } }] }], buffers: [{ uri: 'triangle.bin', byteLength: 36 }],
    bufferViews: [{ buffer: 0, byteLength: 36 }], accessors: [{ bufferView: 0, componentType: 5126, count: 3, type: 'VEC3', min: [-1, -1, 0], max: [1, 1, 0] }] };
  await frame.locator('#hiddenInput').setInputFiles([
    { name: 'triangle.gltf', mimeType: 'model/gltf+json', buffer: Buffer.from(JSON.stringify(gltf)) },
    { name: 'triangle.bin', mimeType: 'application/octet-stream', buffer: bin }]);
  await frame.waitForFunction(() => document.getElementById('dropzone').classList.contains('loaded'), null, { polling: 50, timeout: 5000 });
  await frame.hover('#stereoMode');
  await frame.locator('.mc-tooltip').waitFor({state: 'visible'});
  r.tooltips = await frame.evaluate(() => {
    const tip = document.querySelector('.mc-tooltip'), control = document.getElementById('stereoMode');
    return tip && !tip.hidden && tip.textContent === control.dataset.tooltip && !document.querySelector('[title]')
      ? [] : ['3D viewer tooltip or native title bubble'];
  });
  r.loaded = await frame.locator('#rMesh').textContent() === '1';
  r.tooltips.push(...await checkFullscreenEnter(frame));
  await frame.locator('#mtX').evaluate(el => { el.value = '75'; el.dispatchEvent(new Event('input', { bubbles: true })); });
  r.edited = await frame.locator('#mtXv').textContent() === '0.75';
  if (shotDir) { fs.mkdirSync(shotDir, { recursive: true }); await page.screenshot({ path: path.join(shotDir, 'viewer3d.png') }); }
  await page.click('#close3d'); r.closed = await page.locator('#viewer3d').evaluate(el => !el.open);
  await page.click('#open3d'); r.retained = await frame.locator('#mtXv').textContent() === '0.75';
  await page.click('#close3d'); r.promptKept = await page.locator('#prompt').inputValue() === prompt;
  r.ms = Date.now() - start;
  return r;
}
const viewer3dFailures = r => [...(r.tooltips || []), ...Object.entries(r).filter(([key, value]) => key !== 'ms' && !value).map(([key]) => '3D regression failed: ' + key)];

// Generated path: tiny mocked glTF + companion, STL, navigation and N1 picker.
// No provider request, real history changes or Generate click.
async function report3dResults(page) {
  const r = {}, bin = Buffer.alloc(36);
  [-1,-1,0,1,-1,0,0,1,0].forEach((v,i)=>bin.writeFloatLE(v,i*4));
  const gltf = {asset:{version:'2.0'},scene:0,scenes:[{nodes:[0]}],nodes:[{mesh:0}],
    meshes:[{primitives:[{attributes:{POSITION:0}}]}],buffers:[{uri:'result.bin',byteLength:36}],
    bufferViews:[{buffer:0,byteLength:36}],accessors:[{bufferView:0,componentType:5126,count:3,type:'VEC3',min:[-1,-1,0],max:[1,1,0]}]};
  const stl = Buffer.from('solid t\nfacet normal 0 0 1\nouter loop\nvertex -1 -1 0\nvertex 1 -1 0\nvertex 0 1 0\nendloop\nendfacet\nendsolid t');
  const files = {'/mesh-test/result.gltf':Buffer.from(JSON.stringify(gltf)), '/mesh-test/result.bin':bin, '/mesh-test/result.stl':stl};
  await page.route('**/file?*', route => {
    const file = new URL(route.request().url()).searchParams.get('p');
    return files[file] ? route.fulfill({body:files[file],contentType:'application/octet-stream'}) : route.continue();
  });
  try {
    await page.evaluate(() => {
      window.meshTestSaved = {batches:state.batches,filters:state.filters,fetch:window.fetch};cancel('poll');
      window.fetch = (url,opts) => String(url).startsWith('/api/batches') ? Promise.resolve(new Response('[]')) : window.meshTestSaved.fetch(url,opts);
      commit({filters:Core.NO_FILTERS});
      render([{id:'mesh-test',model:'meshy-t2.5-text-to-3d',kind:'3d',prompt:'A wooden chair',created:1,
        jobs:[{id:'mesh-test-job',index:0,status:'done',error:null,files:['/mesh-test/result.gltf','/mesh-test/result.stl','/mesh-test/result.bin']}]}]);
    });
    r.tiles = await page.locator('[data-model-result]').count() === 2 && await page.locator('#out img').count() === 0;
    await page.locator('[data-model-result]').filter({hasText:'result.gltf'}).click();
    const frame = await page.locator('#viewer3d iframe').elementHandle().then(el => el.contentFrame());
    await frame.waitForFunction(() => document.getElementById('fileName').textContent === 'result.gltf' && document.getElementById('status').textContent.includes('All linked files resolved'),null,{timeout:5000});
    r.companions = await frame.locator('#rMesh').textContent() === '1';
    await frame.locator('#mtX').evaluate(el=>{el.value='25';el.dispatchEvent(new Event('input',{bubbles:true}));});
    const first = await page.locator('#prev3d').isDisabled();
    await page.click(first ? '#next3d' : '#prev3d');
    await frame.waitForFunction(() => document.getElementById('fileName').textContent === 'result.stl' && document.getElementById('status').textContent.includes('All linked files resolved'),null,{timeout:5000});
    r.stl = await frame.locator('#rMesh').textContent() === '1';
    await frame.locator('canvas').first().focus();await page.keyboard.press(first ? 'ArrowLeft' : 'ArrowRight');
    await frame.waitForFunction(() => document.getElementById('fileName').textContent === 'result.gltf',null,{timeout:5000});
    r.navigation = await frame.locator('#mtXv').textContent() === '0.25';
    await page.click('#close3d');await page.evaluate(selectInPage,['meshy-n1-retexture',null]);
    await page.route('**/api/model-source',route=>{r.uploaded=route.request().postDataBuffer().equals(stl);return route.fulfill({json:{file:'/mesh-test/result.stl'}});});
    const chooser = page.waitForEvent('filechooser');await page.click('[data-pick-model]');
    await (await chooser).setFiles({name:'result.stl',mimeType:'application/octet-stream',buffer:stl});
    await page.waitForFunction(()=>document.querySelector('[data-model-source]').value==='/mesh-test/result.stl');
    r.source = await page.locator('[data-model-source]').inputValue() === '/mesh-test/result.stl';
    r.front = await page.locator('#slots .prime').count() === 1 && await page.locator('#slots .slot').count() === 4;
    await page.unroute('**/api/model-source');
  } finally {
    await page.unroute('**/file?*');
    await page.evaluate(()=>{const saved=window.meshTestSaved;window.fetch=saved.fetch;commit({filters:saved.filters});render(saved.batches);selectInPage(['gpt2',null]);poll();delete window.meshTestSaved;});
  }
  return r;
}

// Optional detailed checks. Run only with --3d-extended; synthetic local geometry, no provider calls.
async function report3dViewerExtended(page, shotDir) {
  await page.evaluate(() => cancel('poll'));
  await page.addInitScript(() => {
    window.viewerDraws = 0;
    for (const name of ['drawElements', 'drawArrays']) {
      const original = WebGL2RenderingContext.prototype[name];
      WebGL2RenderingContext.prototype[name] = function(...args) { window.viewerDraws++; return original.apply(this, args); };
    }
  });
  const r = { lazy: await page.locator('#viewer3d iframe').count() === 0 };
  const original = await page.evaluate(() => ({ prompt: document.getElementById('prompt').value, results: document.getElementById('out').innerHTML }));
  await page.click('#open3d');
  const frame = await page.locator('#viewer3d iframe').elementHandle().then(el => el.contentFrame());
  try { await frame.waitForFunction(() => !!document.getElementById('hiddenInput')?.onchange, null, { polling: 100 }); }
  catch (err) {
    console.error('3D initialization:', await frame.evaluate(() => ({ url: location.href, ready: document.readyState, visible: document.visibilityState,
      handler: typeof document.getElementById('hiddenInput')?.onchange, canvas: !!document.querySelector('canvas'), vendor: !!window.__SB_V })),
      await page.locator('#viewer3d').evaluate(el => ({ open: el.open, height: el.offsetHeight })));
    throw err;
  }
  console.log('3D check: editor initialized');
  // Local geometry checks do not need the subdivided floor or its shadow passes.
  // Turn them off through the normal controls to keep software-rendered CI responsive.
  await frame.evaluate(() => {
    for (const id of ['floorToggle', 'contactToggle', 'shadowToggle']) {
      const el = document.getElementById(id); el.checked = false; el.dispatchEvent(new Event('change'));
    }
  });
  r.open = await page.locator('#viewer3d').evaluate(el => el.open);
  r.clearOfEdge = await page.locator('#close3d').evaluate(el => el.getBoundingClientRect().top >= 14);
  const file = (name, text) => ({ name, mimeType: 'application/octet-stream', buffer: Buffer.from(text) });
  const obj = 'mtllib sample.mtl\no sample\nv -1 -1 0\nv 1 -1 0\nv 0 1 0\nvt 0 0\nvt 1 0\nvt 0.5 1\nusemtl teal\nf 1/1 2/2 3/3\n';
  const png = await frame.evaluate(() => { const c = document.createElement('canvas'); c.width = c.height = 2;
    const ctx = c.getContext('2d'); ctx.fillStyle = 'teal'; ctx.fillRect(0, 0, 2, 2); return c.toDataURL().split(',')[1]; });
  await frame.locator('#hiddenInput').setInputFiles([file('sample.obj', obj), file('sample.mtl', 'newmtl teal\nKd 1 1 1\nmap_Kd swatch.png\n'),
    { name: 'swatch.png', mimeType: 'image/png', buffer: Buffer.from(png, 'base64') }]);
  await frame.waitForFunction(() => document.getElementById('dropzone').classList.contains('loaded'));
  console.log('3D check: local OBJ loaded');
  r.obj = await frame.locator('#rMesh').textContent();
  r.texture = await frame.locator('#status').textContent();
  const input = (id, value) => frame.locator('#' + id).evaluate((el, value) => { el.value = value; el.dispatchEvent(new Event('input', { bubbles: true })); }, value);
  await input('mtX', '75'); r.transform = await frame.locator('#mtXv').textContent();
  await frame.click('[data-tab="pg-mat"]'); await input('rough', '23'); r.material = await frame.locator('#roughVal').textContent();
  await frame.click('[data-tab="pg-maps"]'); await frame.selectOption('#mapChannel', 'albedo');
  await frame.locator('#paintToggle').evaluate(el => { el.checked = true; el.dispatchEvent(new Event('change')); });
  r.paint = await frame.locator('#app canvas').evaluate(el => el.style.cursor === 'crosshair');
  await frame.click('[data-tab="pg-decals"]'); r.decals = await frame.locator('#decalLoadBtn').isVisible();
  await frame.locator('#sbsToggle').evaluate(el => { el.checked = true; el.dispatchEvent(new Event('change')); });
  await frame.selectOption('#stereoMode', 'anaglyph'); r.stereo = await frame.locator('#anaItem').isVisible();
  console.log('3D check: transform, material, paint and stereo controls exercised');
  const download = page.waitForEvent('download'); await frame.click('#savePresetBtn', { noWaitAfter: true });
  const saved = await download; r.saved = saved.suggestedFilename(); console.log('3D check: setup download received');
  await input('rough', '80'); await frame.locator('#presetInput').setInputFiles(await saved.path());
  await frame.waitForFunction(() => document.getElementById('roughVal').textContent === '0.23'); r.loaded = await frame.locator('#roughVal').textContent();
  // A separate .bin exercises linked-file resolution from a blob URL.
  const bin = Buffer.alloc(36); [-1, -1, 0, 1, -1, 0, 0, 1, 0].forEach((v, i) => bin.writeFloatLE(v, i * 4));
  const gltf = { asset: { version: '2.0' }, scene: 0, scenes: [{ nodes: [0] }], nodes: [{ mesh: 0 }],
    meshes: [{ primitives: [{ attributes: { POSITION: 0 } }] }], buffers: [{ uri: 'triangle.bin', byteLength: 36 }],
    bufferViews: [{ buffer: 0, byteLength: 36 }], accessors: [{ bufferView: 0, componentType: 5126, count: 3, type: 'VEC3', min: [-1, -1, 0], max: [1, 1, 0] }] };
  await frame.locator('#hiddenInput').setInputFiles([file('triangle.gltf', JSON.stringify(gltf)), { name: 'triangle.bin', mimeType: 'application/octet-stream', buffer: bin }]);
  await frame.waitForFunction(() => document.getElementById('modelSwitch').options.length === 2);
  console.log('3D check: linked glTF loaded');
  r.linked = await frame.locator('#status').textContent();
  await frame.selectOption('#modelSwitch', '0'); r.switched = await frame.locator('#mtXv').textContent();
  await frame.click('[data-tab="pg-model"]');
  if (shotDir) { fs.mkdirSync(shotDir, { recursive: true }); await page.screenshot({ path: path.join(shotDir, 'viewer3d.png') }); }
  await frame.click('#fsBtn'); await frame.waitForFunction(() => !!document.fullscreenElement);
  r.fullscreen = await page.evaluate(() => !!document.fullscreenElement);
  await frame.evaluate(() => document.exitFullscreen()); await frame.waitForFunction(() => !document.fullscreenElement);
  await frame.locator('#app canvas').focus(); await page.keyboard.press('Escape');
  await page.waitForFunction(() => !document.getElementById('viewer3d').open);
  const draws = await frame.evaluate(() => window.viewerDraws); await page.waitForTimeout(200);
  r.paused = await frame.evaluate(n => window.viewerDraws === n, draws);
  r.untouched = await page.evaluate(before => document.getElementById('prompt').value === before.prompt, original);
  await page.click('#open3d'); r.retained = await frame.locator('#mtXv').textContent();
  await page.waitForTimeout(150); r.resumed = await frame.evaluate(n => window.viewerDraws > n, draws);
  await page.click('#close3d'); r.closed = await page.locator('#viewer3d').evaluate(el => !el.open);
  await page.evaluate(() => poll());
  return r;
}
const viewer3dExtendedFailures = r => [
  ...(!r.lazy || !r.open || !r.clearOfEdge || !r.closed ? ['3D viewer opening/closing or top-edge clearance failed: ' + JSON.stringify(r)] : []),
  ...(r.obj !== '1' || !r.texture.includes('All linked files resolved') || !r.linked.includes('All linked files resolved') ? ['3D viewer did not load local OBJ/glTF and companion files: ' + JSON.stringify(r)] : []),
  ...(r.transform !== '0.75' || r.material !== '0.23' || !r.paint || !r.decals || !r.stereo ? ['3D editing/stereo controls failed: ' + JSON.stringify(r)] : []),
  ...(r.saved !== 'stereo-bench-setup.json' || r.loaded !== '0.23' ? ['3D setup save/load failed: ' + JSON.stringify(r)] : []),
  ...(r.switched !== '0.75' || r.retained !== '0.75' || !r.paused || !r.resumed || !r.untouched || !r.fullscreen ? ['3D scene persistence, rendering pause or host state failed: ' + JSON.stringify(r)] : []),
];
// Main document tooltip behavior; the small 3D check verifies the shared script inside its iframe.
async function reportTooltips(page, selector) {
  const failures = [];
  const check = (ok, why) => { if (!ok) failures.push('Tooltips: ' + why); };
  const before = await page.$eval(selector, el => { const r = el.getBoundingClientRect(); return [r.width, r.height]; });
  const keyboard = page.keyboard || page.page().keyboard;
  // Results can put another tooltip-bearing control at any fixed page coordinate.
  // Give the pointer a known neutral surface without relying on the user's history.
  await page.evaluate(() => {
    const rest = document.createElement('div'); rest.id = 'tooltip-pointer-rest';
    rest.style.cssText = 'position:fixed;right:0;bottom:0;width:16px;height:16px;z-index:2147483646';
    document.body.append(rest);
    // Reproduce a result action beneath the old (1200, 850) parking coordinate.
    const background = document.createElement('div'); background.id = 'tooltip-background-control';
    background.dataset.tooltip = 'Background result action';
    background.style.cssText = 'position:fixed;left:1190px;top:840px;width:20px;height:20px;z-index:2147483646';
    document.body.append(background);
  });
  const blank = () => page.hover('#tooltip-pointer-rest');
  await page.evaluate(selectInPage, ['gpt2', null]);
  // Mouse and application focus must not leave the prompt's hint following the pointer around.
  await page.click('#prompt');
  await blank(); await page.waitForTimeout(700);
  check(await page.locator('.mc-tooltip').isHidden(), 'clicked prompt stays quiet away from pointer');
  await page.$eval('#prompt', el => { el.blur(); el.focus(); });
  await page.waitForTimeout(700);
  check(await page.locator('.mc-tooltip').isHidden(), 'application focus stays quiet');
  await page.hover(selector); await page.waitForTimeout(200);
  check(await page.locator('.mc-tooltip').isHidden(), 'brief hover stays quiet');
  await blank(); await page.waitForTimeout(700);
  check(await page.locator('.mc-tooltip').isHidden(), 'leaving cancels pending hover');
  await page.hover(selector);
  await page.locator('.mc-tooltip').waitFor({state: 'visible'});
  check(await page.locator('.mc-tooltip').isVisible(), selector + ' hover');
  const shown = await page.$eval(selector, el => {
    const r = el.getBoundingClientRect(), tip = document.querySelector('.mc-tooltip'), s = getComputedStyle(tip);
    return {size: [r.width, r.height], text: tip.textContent, expected: el.dataset.tooltip,
      described: el.getAttribute('aria-describedby')?.includes(tip.id), radius: s.borderRadius, padding: s.padding,
      lineHeight: s.lineHeight, titles: document.querySelectorAll('[title]:not(iframe)').length};
  });
  check(JSON.stringify(before) === JSON.stringify(shown.size), 'control dimensions changed');
  check(shown.text === shown.expected && shown.described, 'hover text or accessible description');
  check(shown.radius === '6px' && shown.padding === '12px' && shown.lineHeight === '21px', 'popup appearance');
  check(shown.titles === 0, 'native title bubbles remain');
  const controlBox = await page.locator(selector).boundingBox();
  await page.mouse.move(controlBox.x + 4, controlBox.y + 4);
  check(await page.locator('.mc-tooltip').isHidden(), 'movement within control dismisses hint');
  await blank(); await page.waitForTimeout(150);
  await page.hover(selector); await page.locator('.mc-tooltip').waitFor({state: 'visible'});
  await keyboard.press('Escape');
  check(await page.locator('.mc-tooltip').isHidden(), 'Escape dismissal');
  await blank(); await page.waitForTimeout(700);
  check(await page.locator('.mc-tooltip').isHidden(), 'leaving does not revive focused prompt hint');
  // Real keyboard navigation, rather than a focus() call after a mouse interaction.
  await page.focus(selector);
  await keyboard.press('Shift+Tab'); await keyboard.press('Tab');
  check(await page.locator('.mc-tooltip').isVisible(), 'keyboard focus');
  await page.$eval(selector, el => { el.dataset.originalTip = el.dataset.tooltip; el.dataset.tooltip = 'Updated tooltip'; });
  await page.waitForTimeout(50);
  check(await page.locator('.mc-tooltip').textContent() === 'Updated tooltip', 'dynamic wording');
  await page.hover('#prompt'); await page.locator('.mc-tooltip').waitFor({state: 'visible'});
  await page.waitForTimeout(6200);
  check(await page.locator('.mc-tooltip').isHidden(), 'stationary hint expires');
  await page.waitForTimeout(700);
  check(await page.locator('.mc-tooltip').isHidden(), 'expired hint stays dismissed');
  await blank(); await page.waitForTimeout(150);
  await page.hover('#prompt'); await page.locator('.mc-tooltip').waitFor({state: 'visible'});
  const promptBox = await page.locator('#prompt').boundingBox();
  await page.mouse.move(promptBox.x + 12, promptBox.y + 12);
  check(await page.locator('.mc-tooltip').isHidden(), 'movement inside prompt dismisses hint');
  check(!(await page.$eval('#prompt', el => el.getAttribute('aria-describedby')?.includes('mc-tooltip'))), 'movement clears prompt description');
  await page.waitForTimeout(700);
  check(await page.locator('.mc-tooltip').isHidden(), 'dismissed prompt hint stays quiet inside field');
  await blank(); await page.waitForTimeout(150);
  await page.hover('#prompt'); await page.locator('.mc-tooltip').waitFor({state: 'visible'});
  await blank(); await page.waitForTimeout(700);
  check(await page.locator('.mc-tooltip').isHidden(), 'leaving does not restore keyboard-focused hint');
  await page.click('#prompt'); await keyboard.type('Neutral tooltip check');
  await page.waitForTimeout(700);
  check(await page.locator('.mc-tooltip').isHidden(), 'clicking and typing keep prompt hint dismissed');
  await keyboard.press('Tab'); await keyboard.press('Shift+Tab');
  check(await page.locator('.mc-tooltip').isVisible(), 'keyboard navigation to prompt shows hint');
  await keyboard.type(' text');
  check(await page.locator('.mc-tooltip').isHidden(), 'typing dismisses keyboard hint');
  await page.$eval('#prompt', el => { el.value = ''; el.blur(); });
  await page.$eval(selector, el => { el.dataset.tooltip = el.dataset.originalTip; delete el.dataset.originalTip; el.blur(); });
  await page.evaluate(() => {
    const fixture = document.createElement('div'); fixture.id = 'tooltip-fixture';
    fixture.style.cssText = 'position:fixed;right:0;bottom:0;z-index:2147483646';
    fixture.innerHTML = '<button disabled data-tooltip="Edge tooltip">Edge</button><select aria-label="Tooltip test"><option data-tooltip="First description">First</option><option data-tooltip="Second description">Second</option></select>';
    document.body.append(fixture);
  });
  await page.hover('#tooltip-fixture button');
  await page.locator('.mc-tooltip').waitFor({state: 'visible'});
  const edge = await page.locator('.mc-tooltip').evaluate(el => { const r = el.getBoundingClientRect(); return !el.hidden && r.left >= 16 && r.top >= 16 && r.right <= innerWidth - 15 && r.bottom <= innerHeight - 15; });
  check(edge, 'disabled control or viewport edges');
  await page.hover('.mc-tooltip'); await page.waitForTimeout(150);
  check(await page.locator('.mc-tooltip').isVisible(), 'moving onto tooltip');
  await keyboard.press('Tab');
  await page.focus('#tooltip-fixture select');
  check(await page.locator('.mc-tooltip').textContent() === 'First description', 'native select description');
  await page.selectOption('#tooltip-fixture select', {index: 1});
  check(await page.locator('.mc-tooltip').textContent() === 'Second description', 'selected option description update');
  await page.evaluate(() => document.getElementById('tooltip-fixture').remove());
  await page.waitForTimeout(50);
  check(await page.locator('.mc-tooltip').isHidden(), 'removed owner dismissal');
  await page.evaluate(() => {
    const dialog = document.createElement('dialog'); dialog.id = 'tooltip-modal-fixture';
    dialog.innerHTML = '<button data-tooltip="Modal tooltip">Modal</button>'; document.body.append(dialog); dialog.showModal();
  });
  await page.hover('#tooltip-modal-fixture button');
  await page.locator('.mc-tooltip').waitFor({state: 'visible'});
  check(await page.locator('.mc-tooltip').evaluate(el => !el.hidden && el.parentElement.id === 'tooltip-modal-fixture'), 'modal dialog layer');
  await page.evaluate(() => { const dialog = document.getElementById('tooltip-modal-fixture'); dialog.close(); dialog.remove(); });
  await page.evaluate(() => {
    document.getElementById('tooltip-pointer-rest').remove();
    document.getElementById('tooltip-background-control').remove();
  });
  return failures;
}

// Inspect every UI colour, including hidden panels and pseudo-elements. Colour inputs
// represent editor data; media must keep their pixels and have no theme filter ancestors.
async function reportMonochrome(target) {
  return target.evaluate(() => {
    const failures = [], seen = new Set(), fixtures = [];
    // Cover results and references even when the isolated server has no history.
    for (const [selector, markup] of [
      ['#out', '<div class="tile"><img><video></video><canvas></canvas></div>'],
      ['#slots', '<div class="slot prime"><div class="drop"><img></div></div>'],
    ]) {
      const parent = document.querySelector(selector);
      if (!parent) continue;
      const fixture = document.createElement('div');
      fixture.hidden = true; fixture.innerHTML = markup;
      parent.appendChild(fixture); fixtures.push(fixture);
    }
    const properties = ['color','backgroundColor','backgroundImage','borderTopColor','borderRightColor',
      'borderBottomColor','borderLeftColor','outlineColor','boxShadow','textShadow','accentColor','caretColor','fill','stroke'];
    function inspect(el, pseudo) {
      const style = getComputedStyle(el, pseudo);
      for (const property of properties) {
        for (const match of style[property]?.matchAll(/rgba?\(([^)]+)\)/g) || []) {
          const [r,g,b] = match[1].split(/[, /]+/).map(Number);
          if (r !== g || g !== b) seen.add(`${el.id || el.tagName}${pseudo || ''} ${property}: ${match[0]}`);
        }
      }
    }
    for (const el of document.querySelectorAll('*')) {
      if (!el.matches('input[type=color]')) { inspect(el); inspect(el, '::before'); inspect(el, '::after'); }
      if (el.matches('img,video,canvas,input[type=color]')) {
        for (let parent = el; parent; parent = parent.parentElement) {
          if (getComputedStyle(parent).filter !== 'none') failures.push('monochrome filters content: ' + (el.id || el.tagName));
        }
      }
    }
    const selection = getComputedStyle(document.body, '::selection');
    if (selection.backgroundColor !== 'rgb(238, 238, 238)' || selection.color !== 'rgb(16, 16, 16)') failures.push('monochrome text selection');
    if (getComputedStyle(document.documentElement).accentColor !== 'rgb(238, 238, 238)') failures.push('monochrome native accent');
    fixtures.forEach(el => el.remove());
    return failures.concat([...seen].map(value => 'monochrome coloured UI: ' + value));
  });
}

// The retro skins keep one phosphor hue: every UI colour, including hidden panels and
// pseudo-elements, must be a palette colour or black. They also carry their own type and
// texture, which reduced motion switches off.
async function reportCrt(target, palette) {
  return target.evaluate(palette => {
    const failures = [], seen = new Set(), fixtures = [];
    // Cover results and references even when the isolated server has no history.
    for (const [selector, markup] of [
      ['#out', '<div class="tile"><img><video></video><canvas></canvas></div>'],
      ['#slots', '<div class="slot prime"><div class="drop"><img></div></div>'],
    ]) {
      const parent = document.querySelector(selector);
      if (!parent) continue;
      const fixture = document.createElement('div');
      fixture.hidden = true; fixture.innerHTML = markup;
      parent.appendChild(fixture); fixtures.push(fixture);
    }
    // The allowed colours are pinned here rather than read back from the page's own variables,
    // so an edit that moves a variable off the hue fails instead of widening its own allowlist.
    const allowed = new Set(['0,0,0']);
    for (const hex of palette) allowed.add(hex.slice(1).match(/../g).map(n => parseInt(n, 16)).join(','));
    const properties = ['color','backgroundColor','backgroundImage','borderTopColor','borderRightColor',
      'borderBottomColor','borderLeftColor','outlineColor','boxShadow','textShadow','accentColor','caretColor','fill','stroke'];
    function inspect(el, pseudo) {
      const style = getComputedStyle(el, pseudo);
      for (const property of properties) {
        for (const match of style[property]?.matchAll(/rgba?\(([^)]+)\)/g) || []) {
          const [r,g,b] = match[1].split(/[, /]+/).map(Number);
          // Neutral chrome is shared by every skin; only a colour with a hue of its own can
          // break a single-hue screen, and that colour must be one of this theme's own.
          if (r === g && g === b) continue;
          if (!allowed.has(`${r},${g},${b}`)) seen.add(`${el.id || el.tagName}${pseudo || ''} ${property}: ${match[0]}`);
        }
      }
    }
    for (const el of document.querySelectorAll('*')) {
      // A native slider paints its track from the colour scheme and its thumb from
      // accent-color, which is scanned here like any other property, so the browser's
      // default form-control `color` never reaches the screen.
      if (!el.matches('input[type=color],input[type=range]')) { inspect(el); inspect(el, '::before'); inspect(el, '::after'); }
      if (el.matches('img,video,canvas,input[type=color]')) {
        for (let parent = el; parent; parent = parent.parentElement) {
          if (getComputedStyle(parent).filter !== 'none') failures.push('retro filters content: ' + (el.id || el.tagName));
        }
      }
    }
    // The viewer's 9.5px subheadings are its smallest text, so they need 4.5:1 on their
    // own panel once any opacity is folded into the colour.
    const luminance = rgb => rgb.map(v => { v /= 255; return v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; })
      .reduce((n, v, i) => n + v * [.2126, .7152, .0722][i], 0);
    for (const el of document.querySelectorAll('.subhead')) {
      const style = getComputedStyle(el);
      const parts = style.color.match(/\d+/g);
      if (!parts) continue;
      let background = [0, 0, 0];
      for (let node = el; node; node = node.parentElement) {
        const fill = getComputedStyle(node).backgroundColor.match(/rgba?\(([^)]+)\)/);
        if (!fill) continue;
        const channels = fill[1].split(/[, /]+/).map(Number);
        if (channels.length > 3 && channels[3] === 0) continue;
        background = channels.slice(0, 3); break;
      }
      const alpha = Math.min(1, Math.max(0, parseFloat(style.opacity) || 1));
      const ink = parts.slice(0, 3).map(Number).map((v, i) => v * alpha + background[i] * (1 - alpha));
      const high = Math.max(luminance(ink), luminance(background)), low = Math.min(luminance(ink), luminance(background));
      const ratio = (high + .05) / (low + .05);
      if (ratio < 4.5) failures.push(`retro viewer subhead contrast ${ratio.toFixed(2)}:1`);
    }
    if (!getComputedStyle(document.body).fontFamily.startsWith('ui-monospace')) failures.push('retro page font is not monospace');
    const sidebar = document.querySelector('#left');
    if (sidebar && getComputedStyle(sidebar).backgroundImage === 'none') failures.push('retro sidebar scanlines');
    const heading = document.querySelector('label.h,#reftoggle,.phead,.tabs button.on');
    if (heading && getComputedStyle(heading).textShadow === 'none') failures.push('retro heading glow');
    fixtures.forEach(el => el.remove());
    return failures.concat([...seen].map(value => 'retro coloured UI: ' + value));
  }, palette);
}

// The scanlines and phosphor glow are decoration, so reduced motion must remove them.
async function reportCrtReducedMotion(page) {
  await page.emulateMedia({reducedMotion:'reduce'});
  const failures = await page.evaluate(() => {
    const failures = [], sidebar = document.querySelector('#left');
    if (sidebar && getComputedStyle(sidebar).backgroundImage !== 'none') failures.push('retro scanlines with reduced motion');
    for (const el of document.querySelectorAll('label.h,#reftoggle'))
      if (getComputedStyle(el).textShadow !== 'none') failures.push('retro heading glow with reduced motion');
    return failures;
  });
  await page.emulateMedia({reducedMotion:'no-preference'});
  return failures;
}

// Exercise the real native theme menu in its own page so model fixtures stay independent.
async function reportThemes(browser, cfg) {
  const context = await browser.newContext({viewport:{width:1400,height:900}});
  // The init script belongs on the context: this check opens extra tabs of its own, and an
  // undismissed announcement on any of them covers the control the next step clicks.
  await quietAnnouncements(context);
  const page = await context.newPage(), failures = [];
  page.on('pageerror', e => failures.push('theme page error: ' + String(e)));
  try {
    const headingColours = {
      teal:'#2ea9bf', purple:'#b49aef', sage:'#a5bfa1', midnight:'#8ac5ff', amber:'#d0ad75',
      olive:'#b3bc84', aubergine:'#bbbfc6', monochrome:'#eeeeee', espresso:'#cfaa8e',
      storm:'#a9cbe6', abyss:'#9fdcc8', galactic:'#ed86d5', garnet:'#f28d82', claret:'#e8a59a',
      scarlet:'#dcc58a', crimson:'#dcc58a', cardinal:'#ffdc8a', oxblood:'#ffd88a',
      crtgreen:'#66ff66', crtamber:'#ffc94d',
    };
    // Every colour the retro skins may paint, pinned here and checked against the rendered page.
    const crtPalettes = {
      crtgreen: ['#000000','#071507','#0a1f0a','#0f2a0f','#276127','#33ff33','#1fae1f','#66ff66',
        '#154415','#8aff8a','#55f455','#71f671','#1da81d','#10300f'],
      crtamber: ['#000000','#150e00','#1f1500','#2a1d00','#614409','#ffb000','#c78a00','#ffc94d',
        '#473100','#ffd57d','#ffbf2b','#ffca55','#b37d00','#3a2800'],
    };
    // The focus ring follows --accent, so it is compared as the rendered rgb string;
    // headingColours holds hex values for the contrast helper above.
    const retroFocus = { crtgreen: 'rgb(102, 255, 102)', crtamber: 'rgb(255, 201, 77)' };
    // Read actual headings in both documents; small text needs 4.5:1 on its surfaces.
    const headings = (doc, selector, expected) => doc.locator(selector).evaluateAll((els, hex) => {
      const rgb = hex.match(/\w\w/g).map(n => parseInt(n,16));
      const expected = `rgb(${rgb.join(', ')})`, style = getComputedStyle;
      const lum = rgb => rgb.map(v => {v/=255; return v<=.04045?v/12.92:((v+.055)/1.055)**2.4;})
        .reduce((n,v,i) => n+v*[.2126,.7152,.0722][i],0);
      const colour = lum(rgb);
      return els.map(el => {
        const s = style(el), surfaces = ['--bg','--sidebar','--panel','--panel2','--panel-2'];
        const probe = document.createElement('span'); el.append(probe);
        const contrast = surfaces.map(name => {
          probe.style.color = `var(${name}, var(--bg))`;
          const bg = lum(style(probe).color.match(/[\d.]+/g).slice(0,3).map(Number));
          return (Math.max(colour,bg)+.05)/(Math.min(colour,bg)+.05);
        });
        probe.remove();
        const r = el.getBoundingClientRect();
        return {colour:s.color === expected, contrast:Math.min(...contrast),
          size:[r.width,r.height,s.fontSize,s.lineHeight,s.padding,s.margin,s.letterSpacing]};
      });
    }, expected);
    for (const [theme, surface, tooltip, dialog] of [
      ['teal', 'rgb(9, 18, 22)', 'rgb(24, 45, 52)', 'rgb(16, 33, 39)'],
      ['purple', 'rgb(16, 13, 25)', 'rgb(44, 35, 64)', 'rgb(32, 25, 46)'],
      ['sage', 'rgb(21, 24, 23)', 'rgb(46, 56, 49)', 'rgb(35, 42, 37)'],
      ['midnight', 'rgb(16, 23, 34)', 'rgb(41, 56, 77)', 'rgb(29, 41, 59)'],
      ['amber', 'rgb(26, 24, 22)', 'rgb(56, 50, 43)', 'rgb(43, 39, 34)'],
      ['olive', 'rgb(16, 18, 16)', 'rgb(46, 51, 39)', 'rgb(33, 37, 29)'],
      ['aubergine', 'rgb(23, 18, 28)', 'rgb(56, 46, 66)', 'rgb(42, 34, 51)'],
      ['monochrome', 'rgb(16, 16, 16)', 'rgb(48, 48, 48)', 'rgb(34, 34, 34)'],
      ['espresso', 'rgb(25, 19, 16)', 'rgb(61, 46, 38)', 'rgb(46, 35, 29)'],
      ['storm', 'rgb(18, 21, 24)', 'rgb(43, 50, 58)', 'rgb(32, 37, 43)'],
      ['abyss', 'rgb(6, 13, 14)', 'rgb(21, 41, 43)', 'rgb(14, 28, 30)'],
      ['galactic', 'rgb(19, 13, 32)', 'rgb(51, 34, 77)', 'rgb(38, 24, 59)'],
      ['garnet', 'rgb(28, 16, 18)', 'rgb(67, 41, 46)', 'rgb(51, 30, 34)'],
      ['claret', 'rgb(16, 11, 15)', 'rgb(50, 33, 41)', 'rgb(35, 23, 30)'],
      ['scarlet', 'rgb(17, 18, 20)', 'rgb(43, 47, 52)', 'rgb(31, 34, 38)'],
      ['crimson', 'rgb(15, 20, 26)', 'rgb(40, 50, 63)', 'rgb(28, 36, 46)'],
      ['cardinal', 'rgb(92, 10, 18)', 'rgb(146, 26, 38)', 'rgb(122, 17, 28)'],
      ['oxblood', 'rgb(61, 7, 13)', 'rgb(108, 18, 32)', 'rgb(86, 12, 21)'],
      ['crtgreen', 'rgb(0, 0, 0)', 'rgb(15, 42, 15)', 'rgb(10, 31, 10)'],
      ['crtamber', 'rgb(0, 0, 0)', 'rgb(42, 29, 0)', 'rgb(31, 21, 0)'],
    ]) {
      const retro = theme === 'crtgreen' || theme === 'crtamber';
      await page.goto(cfg.url);
      await page.waitForFunction(() => document.getElementById('gear')?.onclick);
      await page.click('#gear');
      await expandSections(page, 'options-preferences');
      const dimensions = () => page.locator('#theme').evaluate(el => {
        const r = el.getBoundingClientRect(); return [r.width, r.height];
      });
      const before = await dimensions();
      const versionBox = () => page.locator('#version').evaluate(el => {
        const r = el.getBoundingClientRect(); return [r.x, r.y, r.width, r.height];
      });
      const versionBefore = await versionBox();
      const headingBefore = await headings(page, 'label.h,#reftoggle', headingColours[theme]);
      await page.selectOption('#theme', theme);
      const headingAfter = await headings(page, 'label.h,#reftoggle', headingColours[theme]);
      if (!headingAfter.length || headingAfter.some(h => !h.colour || h.contrast < 4.5)) failures.push(theme + ' heading colour or contrast');
      // The retro skins set their own type on purpose, so their text metrics are not
      // compared against the shared sans-serif skin; the reload check below keeps them stable.
      if (!retro && JSON.stringify(headingBefore.map(h => h.size)) !== JSON.stringify(headingAfter.map(h => h.size))) failures.push(theme + ' heading dimensions');
      const versionAccent = await page.locator('#version').evaluate(el => {
        const probe = document.createElement('span');
        probe.style.color = 'var(--accent)'; el.append(probe);
        const matches = getComputedStyle(el).color === getComputedStyle(probe).color;
        probe.remove(); return matches;
      });
      if (!versionAccent) failures.push(theme + ' version accent');
      if (!retro && JSON.stringify(versionBefore) !== JSON.stringify(await versionBox())) failures.push(theme + ' version size or position');
      if (await page.locator('body').evaluate(el => getComputedStyle(el).backgroundColor) !== surface) failures.push(theme + ' page surface');
      const panel = await page.locator('#modal .box').evaluate(el => getComputedStyle(el).backgroundColor);
      if (panel !== dialog) failures.push(theme + ' options dialog');
      if (theme === 'monochrome') {
        failures.push(...await reportMonochrome(page));
        await page.focus('#theme');
        if (await page.locator('#theme').evaluate(el => getComputedStyle(el).outlineColor) !== 'rgb(238, 238, 238)') failures.push('monochrome focus');
      }
      if (retro) {
        failures.push(...await reportCrt(page, crtPalettes[theme]));
        failures.push(...await reportCrtReducedMotion(page));
        await page.focus('#theme');
        if (await page.locator('#theme').evaluate(el => getComputedStyle(el).outlineColor) !== retroFocus[theme]) failures.push(theme + ' focus');
      }
      if (JSON.stringify(before) !== JSON.stringify(await dimensions())) failures.push('theme changed control size');
      if (cfg.shotDir) {
        fs.mkdirSync(cfg.shotDir, {recursive:true});
        await page.locator('#theme').scrollIntoViewIfNeeded();
        await page.screenshot({path:path.join(cfg.shotDir,theme + '-options.png')});
      }
      await page.reload();
      await page.waitForFunction(() => document.getElementById('gear')?.onclick);
      // The gear works before the model list arrives; the theme checks below select gpt2 and read its chips.
      await page.waitForFunction(() => state.server.models && Object.keys(state.server.models).length);
      if (await page.locator('html').getAttribute('data-theme') !== theme) failures.push('theme not saved across reload');
      if (theme === 'galactic') {
        await page.evaluate(selectInPage, ['gpt2', null]);
        const colours = await page.evaluate(() => {
          const style = el => getComputedStyle(el);
          return [style(document.querySelector('#go')).borderTopColor,
            style(document.querySelector('label.h')).color,
            style(document.querySelector('#aspects .chip.on')).borderTopColor,
            style(document.querySelector('#cheaperflag')).color,
            style(document.documentElement).getPropertyValue('--warn').trim()];
        });
        if (colours.join('|') !== 'rgb(101, 220, 232)|rgb(237, 134, 213)|rgb(237, 134, 213)|rgb(237, 134, 213)|#ed86d5') failures.push('galactic cyan actions and magenta secondary accents');
        if (cfg.shotDir) await page.screenshot({path:path.join(cfg.shotDir,'galactic-panel.png')});
      }
      if (theme === 'garnet' || theme === 'claret' || theme === 'scarlet' || theme === 'crimson' || theme === 'cardinal' || theme === 'oxblood' || retro) {
        const [accent, fill, text] = {
          garnet: ['rgb(242, 141, 130)', 'rgb(130, 56, 62)', 'rgb(245, 237, 223)'],
          claret: ['rgb(232, 165, 154)', 'rgb(109, 53, 73)', 'rgb(243, 238, 232)'],
          scarlet: ['rgb(255, 59, 48)', 'rgb(163, 32, 42)', 'rgb(241, 241, 238)'],
          crimson: ['rgb(255, 47, 64)', 'rgb(176, 28, 51)', 'rgb(238, 241, 245)'],
          cardinal: ['rgb(255, 64, 64)', 'rgb(212, 24, 42)', 'rgb(255, 244, 242)'],
          oxblood: ['rgb(255, 82, 72)', 'rgb(179, 25, 42)', 'rgb(249, 235, 230)'],
          crtgreen: ['rgb(102, 255, 102)', 'rgb(21, 68, 21)', 'rgb(51, 255, 51)'],
          crtamber: ['rgb(255, 201, 77)', 'rgb(71, 49, 0)', 'rgb(255, 176, 0)'],
        }[theme];
        await page.evaluate(selectInPage, ['gpt2', null]);
        const chip = await page.locator('#aspects .chip:not(.on)').first().elementHandle();
        const chipSize = await chip.evaluate(el => [el.offsetWidth, el.offsetHeight]);
        await chip.click();
        const selected = await chip.evaluate(el => {
          const s = getComputedStyle(el);
          return [s.backgroundColor, s.borderTopColor, s.color, el.offsetWidth, el.offsetHeight];
        });
        if (selected.slice(0, 3).join('|') !== [fill, accent, text].join('|')) failures.push(theme + ' selected aspect colours');
        if (JSON.stringify(chipSize) !== JSON.stringify(selected.slice(3))) failures.push(theme + ' selection changed control size');
        await page.focus('#prompt');
        if (await page.locator('#prompt').evaluate(el => getComputedStyle(el).outlineColor) !== accent) failures.push(theme + ' focus');
        await page.hover('#go');
        const hover = await page.locator('#go').evaluate(el => {
          const s = getComputedStyle(el); return [s.backgroundColor, s.color];
        });
        if (hover.join('|') !== [accent, surface].join('|')) failures.push(theme + ' primary hover contrast');
        if (cfg.shotDir) await page.screenshot({path:path.join(cfg.shotDir,theme + '-panel.png')});
        // Generate sits below the fold: return to the top before testing a hover tooltip.
        // Scrolling intentionally dismisses hints, including one whose show timer just started.
        await page.mouse.move(600, 150);
        await page.locator('#left').evaluate(el => { el.scrollTop = 0; });
        await page.waitForTimeout(150);
      }
      if (theme === 'midnight') {
        await page.evaluate(selectInPage, ['gpt2', null]);
        const chip = await page.locator('#aspects .chip:not(.on)').first().elementHandle();
        const inspect = () => chip.evaluate(el => {
          const r = el.getBoundingClientRect(), s = getComputedStyle(el);
          return {size:[r.width,r.height], fill:s.backgroundColor, border:s.borderTopColor, text:s.color};
        });
        const off = await inspect();
        await chip.click();
        const on = await inspect();
        if (on.fill !== 'rgb(40, 102, 156)' || on.border !== 'rgb(138, 197, 255)' || on.text !== 'rgb(234, 240, 248)') failures.push('midnight selected aspect colours');
        if (off.fill !== 'rgb(41, 56, 77)' || JSON.stringify(off.size) !== JSON.stringify(on.size)) failures.push('midnight aspect selection changed size or unselected fill');
        const selection = await page.evaluate(() => {
          const s = getComputedStyle(document.body, '::selection');
          return [s.backgroundColor, s.color];
        });
        if (selection.join() !== 'rgb(138, 197, 255),rgb(16, 23, 34)') failures.push('midnight text selection');
        if (cfg.shotDir) await page.screenshot({path:path.join(cfg.shotDir,'midnight-selection.png')});
      }
      await page.hover('#gear');
      await page.locator('.mc-tooltip').waitFor({state:'visible'});
      if (await page.locator('.mc-tooltip').evaluate(el => getComputedStyle(el).backgroundColor) !== tooltip) failures.push(theme + ' page tooltip');
      await page.click('#open3d');
      const frame = await page.locator('#viewer3d iframe').elementHandle().then(el => el.contentFrame());
      // The viewer can pause animation frames; observe theme state on a timer.
      await frame.waitForFunction(expected => document.documentElement?.dataset.theme === expected, theme, {polling:50});
      if (await frame.locator('body').evaluate(el => getComputedStyle(el).backgroundColor) !== (theme === 'teal' ? 'rgb(11, 14, 19)' : surface)) failures.push(theme + ' viewer surface');
      const viewerHeadings = await headings(frame, '.phead,.tabs button.on', theme === 'teal' ? '#35d0e6' : headingColours[theme]);
      if (!viewerHeadings.length || viewerHeadings.some(h => !h.colour || h.contrast < 4.5)) failures.push(theme + ' viewer heading colour or contrast');
      // Use a real hover to check the viewer's shared tooltip skin.
      await frame.locator('#pickFiles').evaluate(el => { el.dataset.tooltip = 'Choose files'; });
      await frame.locator('#pickFiles').hover();
      await frame.locator('.mc-tooltip').waitFor({state:'visible'});
      if (await frame.locator('.mc-tooltip').evaluate(el => getComputedStyle(el).backgroundColor) !== tooltip) failures.push(theme + ' viewer tooltip');
      if (theme === 'monochrome') failures.push(...await reportMonochrome(frame));
      if (retro) failures.push(...await reportCrt(frame, crtPalettes[theme]));
      if (cfg.shotDir) await page.screenshot({path:path.join(cfg.shotDir,theme + '-viewer.png')});
      const editorColours = () => frame.locator('input[type=color]').evaluateAll(els => els.map(el => [el.id, el.value]));
      const beforeColours = await editorColours();
      // Switch from another tab: both the existing page and its loaded frame must follow.
      const tab = await page.context().newPage();
      await tab.goto(cfg.url);
      await tab.waitForFunction(() => document.getElementById('gear')?.onclick);
      await tab.click('#gear');
      await expandSections(tab, 'options-preferences');
      await tab.selectOption('#theme', 'teal');
      await page.waitForFunction(() => document.documentElement.dataset.theme === 'teal');
      await frame.waitForFunction(() => document.documentElement?.dataset.theme === 'teal', null, {polling:50});
      const viewerAfter = await headings(frame, '.phead,.tabs button.on', '#35d0e6');
      if (!retro && JSON.stringify(viewerHeadings.map(h => h.size)) !== JSON.stringify(viewerAfter.map(h => h.size))) failures.push(theme + ' viewer heading dimensions');
      if (await page.locator('body').evaluate(el => getComputedStyle(el).backgroundColor) !== 'rgb(9, 18, 22)') failures.push('original teal not restored');
      if (JSON.stringify(beforeColours) !== JSON.stringify(await editorColours())) failures.push('theme changed editor colour data');
      await tab.close();
    }
    await page.goto(cfg.url);
    await page.waitForFunction(() => document.getElementById('gear')?.onclick);
    await page.click('#gear');
    await expandSections(page, 'options-preferences');
    await page.check('#randomtheme');
    await page.selectOption('#theme', 'purple');
    await page.reload();
    await page.waitForFunction(() => document.getElementById('gear')?.onclick);
    await page.click('#gear');
    await expandSections(page, 'options-preferences');
    if (!await page.isChecked('#randomtheme')) failures.push('random theme preference not saved');
    if (await page.locator('html').getAttribute('data-theme') !== 'purple') failures.push('random theme changed on reload');
    await page.keyboard.press('Escape');
    await page.selectOption('#model', 'gpt2');
    await page.fill('#prompt', 'A ceramic bowl on a table');
    await page.click('#open3d');
    const frame = await page.locator('#viewer3d iframe').elementHandle().then(el => el.contentFrame());
    await frame.waitForFunction(() => document.documentElement?.dataset.theme === 'purple', null, {polling:50});
    const tab = await context.newPage();
    await tab.goto(cfg.url);
    await tab.waitForFunction(() => document.getElementById('gear')?.onclick);
    await tab.click('#gear');
    await expandSections(tab, 'options-preferences');
    // Both already-open tabs receive the new startup ID through real polling.
    await page.evaluate(() => { window.themeDraws = 0; Math.random = () => { window.themeDraws++; return 0.15; }; });
    await tab.evaluate(() => { window.themeDraws = 0; Math.random = () => { window.themeDraws++; return 0.15; }; });
    let startup = 'next-start';
    await context.route('**/api/batches*', async route => {
      const response = await route.fetch();
      await route.fulfill({response, headers:{...response.headers(), 'x-mondocraft-startup':startup}});
    });
    await Promise.all([page.evaluate(() => poll()), tab.evaluate(() => poll())]);
    await page.waitForFunction(() => document.documentElement.dataset.theme === 'midnight');
    await frame.waitForFunction(() => document.documentElement?.dataset.theme === 'midnight', null, {polling:50});
    await tab.waitForFunction(() => document.documentElement.dataset.theme === 'midnight');
    await Promise.all([page.evaluate(() => poll()), tab.evaluate(() => poll())]);
    const draws = await page.evaluate(() => window.themeDraws) + await tab.evaluate(() => window.themeDraws);
    if (draws !== 1) failures.push('startup theme chosen more than once: ' + draws);
    if (await page.inputValue('#prompt') !== 'A ceramic bowl on a table') failures.push('startup theme lost page state');
    if (await page.locator('#viewer3d iframe').elementHandle().then(el => el.contentFrame()) !== frame) failures.push('startup theme replaced loaded viewer');
    await tab.uncheck('#randomtheme');
    await tab.selectOption('#theme', 'midnight');
    await frame.waitForFunction(() => document.documentElement?.dataset.theme === 'midnight', null, {polling:50});
    await page.evaluate(() => document.getElementById('viewer3d').close());
    await page.click('#gear');
    await expandSections(page, 'options-preferences');
    await page.waitForFunction(() => !document.getElementById('randomtheme').checked);
    startup = 'disabled-start';
    await Promise.all([page.evaluate(() => poll()), tab.evaluate(() => poll())]);
    if (await page.locator('html').getAttribute('data-theme') !== 'midnight') failures.push('disabled random theme changed during polling');
    await tab.close();
    await page.reload();
    await page.waitForFunction(() => document.getElementById('gear')?.onclick);
    if (await page.locator('html').getAttribute('data-theme') !== 'midnight') failures.push('disabled random theme changed manual choice');
    // A browser may expose Web Locks but reject the request. Polling must still apply the theme.
    await page.click('#gear');
    await expandSections(page, 'options-preferences');
    await page.check('#randomtheme');
    await page.evaluate(() => {
      navigator.locks.request = () => Promise.reject(new DOMException('Access denied', 'SecurityError'));
      Math.random = () => 0.99;
    });
    startup = 'refused-lock-start';
    await page.evaluate(() => poll());
    await page.waitForFunction(() => document.documentElement.dataset.theme === 'crtamber');
    if (await page.inputValue('#theme') !== 'crtamber') failures.push('refused browser lock left theme selector unchanged');
    // Plain HTTP network origins have no Web Locks. Re-enter an existing tab with a stalled poll.
    await page.keyboard.press('Escape');
    await page.fill('#prompt', 'A ceramic bowl on a table');
    await page.evaluate(() => {
      Object.defineProperty(navigator, 'locks', {value:undefined, configurable:true});
      Math.random = () => 0.15;
      const fetch = window.fetch;
      let stall = true;
      window.fetch = (url, init) => {
        if (stall && String(url).startsWith('/api/batches')) {
          stall = false;
          return new Promise((_resolve, reject) => init.signal.addEventListener('abort', () => {
            window.stalledPollAborted = true;
            reject(new DOMException('Aborted', 'AbortError'));
          }));
        }
        return fetch(url, init);
      };
      poll();
    });
    startup = 'network-restart';
    await page.evaluate(() => window.dispatchEvent(new Event('focus')));
    await page.waitForFunction(() => window.stalledPollAborted && document.documentElement.dataset.theme === 'midnight');
    if (await page.inputValue('#prompt') !== 'A ceramic bowl on a table') failures.push('foreground reconnect lost page state');


  } finally { await context.close(); }
  return failures;
}

async function reportNovemberModels(page) {
  const failures = [];
  const dates = {
    'minimax-h3-image-highspeed': 'WaveSpeed · Released November 10, 2026',
    'magi-2': 'WaveSpeed · Released November 24, 2026',
    ...Object.fromEntries(['ranking', 'podcast', 'interview', 'talking'].map(variant =>
      ['copycat-' + variant, 'WaveSpeed · Released November 23, 2026'])),
    'ideogram46': 'WaveSpeed · Released November 19, 2026',
    'fal-ideogram46': 'fal · Released November 19, 2026',
    'fal-ideogram46-edit': 'fal · Released November 19, 2026',
    'fal-kling4-long': 'fal · Released November 17, 2026',
    'mai-image27': 'WaveSpeed · Released November 17, 2026',
    'mai-image27-flash': 'WaveSpeed · Released November 17, 2026',
    'bria-rmbg3': 'WaveSpeed · Released November 16, 2026',
    'video-merger': 'WaveSpeed · Released November 20, 2026',
    'kling-image4-edit': 'WaveSpeed · Released November 18, 2026',
    'kling-image4-set': 'WaveSpeed · Released November 18, 2026',
  };
  if (!await page.locator('#modal').isVisible()) await page.click('#gear');
  for (const [key, expected] of Object.entries(dates)) {
    const row = page.locator(`[data-model-visible="${key}"]`).locator('..');
    await row.scrollIntoViewIfNeeded();
    await page.mouse.move(1390, 890);
    await page.waitForTimeout(150);
    await row.hover();
    await page.waitForFunction(text => {
      const tip = document.querySelector('.mc-tooltip');
      return tip?.textContent === text && !!tip.getClientRects().length;
    }, expected);
  }
  await page.click('#close');
  failures.push(...await page.evaluate(() => {
    const failures = [], $ = id => document.getElementById(id);
    const choose = (id, v) => { $(id).value = v; $(id).dispatchEvent(new Event('change', {bubbles:true})); };
    const visible = id => !!$(id).getClientRects().length;
    const quote = () => Core.quoteRequest(state.server, readForm(), state.refs, state.aspect);
    for (const [key, model] of Object.entries(state.server.models)) {
      if (!Core.isV(model)) continue;
      $('count').value = '8';
      selectInPage([key, null]);
      if ($('count').value !== '1') failures.push(key + ': built-in video count must be one');
    }
    const defaults = state.server.model_defaults;
    try {
      setServer({model_defaults: {...defaults, 'magi-2': {count: 3}}});
      selectInPage(['magi-2', null]);
      if ($('count').value !== '3') failures.push('MAGI-2 must restore an explicitly saved count');
    } finally {
      setServer({model_defaults: defaults});
    }
    clearSlots(); selectInPage(['minimax-h3-image-highspeed', null]);
    if (quote().body?.resolution !== '1k' || quote().body?.format !== 'png' || quote().body?.reference_count !== 0)
      failures.push('H3 Image Highspeed text defaults');
    fillSlotUrl(0);
    if (quote().body?.resolution !== '1k' || quote().body?.format !== 'png' || quote().body?.reference_count !== 1)
      failures.push('H3 Image Highspeed edit defaults');
    for (const variant of ['ranking', 'podcast', 'interview', 'talking']) {
      clearSlots(); selectInPage(['copycat-' + variant, null]);
      fillSlotUrl(0);
      const body = quote().body;
      const input = name => document.querySelector(`[data-api-input="${name}"]`);
      if (body?.duration !== 15 || body?.resolution !== '480p' || body?.aspect !== '9:16'
          || body?.ref_mode !== 'text' || body?.reference_count !== 1 || !body?.options.captions
          || input('script')?.tagName !== 'TEXTAREA' || !input('presenter_audio') || !input('background_music'))
        failures.push('Copycat defaults or shared inputs: ' + variant);
      if (!!input('guest_image') !== ['podcast', 'interview'].includes(variant)
          || !!$('opt_b_roll') !== (variant === 'podcast')
          || !!input('tier_labels') !== (variant === 'ranking'))
        failures.push('Copycat variant inputs: ' + variant);
    }
    clearSlots(); selectInPage(['magi-2', null]);
    if (!visible('rmode') || quote().body?.ref_mode !== 'text' || quote().body?.duration !== 5
        || !quote().body?.options.generate_audio || visible('resbox')) failures.push('MAGI-2 text defaults');
    choose('rmode', 'frames');
    if (!quote().error || state.aspect !== 'auto' || document.querySelector('[data-a="21:9"]'))
      failures.push('MAGI-2 first frame and aspect rules');
    fillSlotUrl(0); fillSlotUrl(1);
    if (quote().body?.reference_count !== 2) failures.push('MAGI-2 end frame');
    clearSlots(); choose('rmode', 'refs');
    const audio = document.querySelector('[data-api-input="audios"]');
    if (!audio || !quote().error) failures.push('MAGI-2 reference controls');
    else {
      audio.value = '["https://example.com/reference.mp3"]';
      if (quote().body?.ref_mode !== 'refs' || quote().body?.reference_count !== 0
          || quote().body?.api_inputs.audios?.length !== 1) failures.push('MAGI-2 audio-only references');
    }
    for (const key of ['mai-image27', 'mai-image27-flash']) {
      clearSlots(); selectInPage([key, null]);
      if (!visible('resbox')) failures.push(key + ': missing text resolution');
      fillSlotUrl(0);
      if (visible('resbox') || quote().body?.aspect !== 'auto') failures.push(key + ': edit sizing');
    }
    clearSlots(); selectInPage(['kling-image4-edit', null]);
    if (!quote().error) failures.push('Kling Image 4.0 Edit must require one input image');
    fillSlotUrl(0);
    const edit = quote().body;
    if (edit?.resolution !== '2k' || edit.format !== 'png' || edit.options.num_images !== '1' || edit.reference_count !== 1)
      failures.push('Kling Image 4.0 Edit quote defaults');
    clearSlots(); selectInPage(['kling-image4-set', null]);
    const set = quote().body;
    if (set?.resolution !== '2k' || set.format !== 'png' || set.options.num_images !== '4' || set.reference_count !== 0)
      failures.push('Kling Image 4.0 Image Set quote defaults');
    choose('res', '8k'); choose('opt_num_images', '10'); fillSlotUrl(0);
    const largerSet = quote().body;
    if (largerSet?.resolution !== '8k' || largerSet.options.num_images !== '10' || largerSet.reference_count !== 1)
      failures.push('Kling Image 4.0 Image Set larger quote settings');
    clearSlots(); selectInPage(['bria-rmbg3', null]);
    if (visible('promptbox') || !quote().error) failures.push('Bria prompt and source requirement');
    fillSlotUrl(0);
    if (quote().body?.reference_count !== 1) failures.push('Bria source input');
    clearSlots(); selectInPage(['fal-kling4-long', null]);
    if (!visible('opt_style_image_url') || visible('refbox')) failures.push('Kling webpage inputs');
    choose('opt_skill', 'ecommerce');
    if (visible('opt_style_image_url') || !visible('opt_length') || !visible('refbox')) failures.push('Kling ecommerce inputs');
    choose('opt_skill', 'webpage');
    if (quote().body?.reference_count !== 0) failures.push('Kling webpage image count');
    selectInPage(['fal-ideogram46-edit', null]);
    fillSlotUrl(0);
    choose('opt_edit_precision', 'high');
    if (visible('opt_background') || !visible('opt_context_window_box') || visible('resbox')) failures.push('fal Ideogram precise edit controls');
    clearSlots(); selectInPage(['ideogram46', null]);
    if ($('res').value !== '2k' || quote().body?.resolution !== '2k') failures.push('Ideogram 4.6 default tier');
    choose('opt_quality', 'very_low');
    if ([...$('res').options].some(o => o.value === '4k')) failures.push('Ideogram very low offers 4K');
    selectInPage(['video-merger', 'edit']);
    if (visible('promptbox') || visible('durbox') || visible('refbox') || !quote().error) failures.push('Video Merger controls');
    const videos = ['https://example.com/3.mp4', 'https://example.com/1.mp4'];
    $('merger-videos').value = videos.join('\n');
    choose('opt_transition', 'none');
    if (visible('opt_transition_duration') || JSON.stringify(quote().body?.api_inputs.videos) !== JSON.stringify(videos))
      failures.push('Video Merger order and cut controls');
    return failures;
  }));
  const uploadOrder = [];
  await page.route('**/api/merger-media', async route => {
    const name = route.request().headers()['x-file-name'];
    uploadOrder.push(name);
    await route.fulfill({json:{url:'https://example.com/' + name}});
  });
  try {
    const chosen = page.waitForEvent('filechooser');
    await page.locator('[data-pick-merger-media="video"]').click();
    await (await chosen).setFiles(['local-z.mp4', 'local-a.mp4'].map(name => ({
      name, mimeType:'video/mp4', buffer:Buffer.from('local test fixture'),
    })));
    await page.waitForFunction(() => document.getElementById('merger-videos').value.endsWith('local-a.mp4'));
    if (uploadOrder.join(',') !== 'local-z.mp4,local-a.mp4') failures.push('Video Merger local upload order');
  } finally {
    await page.unroute('**/api/merger-media');
  }
  return failures;
}

/** Exercise the real Options hover popup and new model defaults without submitting any generation. */
async function reportSeedream55(page) {
  const failures = [];
  if (!await page.locator('#modal').isVisible()) await page.click('#gear');
  for (const key of ['fal-seedream55', 'fal-seedream55-edit', 'fal-seedream55-layers']) {
    const row = page.locator(`[data-model-visible="${key}"]`).locator('..');
    await row.scrollIntoViewIfNeeded();
    await page.mouse.move(1390, 890);
    await page.waitForTimeout(150);
    await row.hover();
    await page.locator('.mc-tooltip').waitFor({state:'visible'});
    const text = await page.locator('.mc-tooltip').textContent();
    if (text !== 'fal · Released November 9, 2026') failures.push(key + ': rendered release popup ' + text);
  }
  await page.click('#close');
  const defaults = await page.evaluate(() => ['fal-seedream55', 'fal-seedream55-edit', 'fal-seedream55-layers'].map(key => {
    clearSlots(); selectInPage([key, null]);
    const $ = id => document.getElementById(id), m = state.server.models[key];
    const missing = Core.quoteRequest(state.server, readForm(), state.refs, state.aspect).error;
    if (m.needs_image) fillSlotUrl(0);
    const request = Core.quoteRequest(state.server, readForm(), state.refs, state.aspect).body;
    const result = Core.batchSettings(state.server.models, {model:key, resolution:'2k', aspect:'1:1', settings:{format:'png'}});
    return {key, format:$('fmt').value, resolution:$('res').value, missing, request, result,
      watermark:$('opt_watermark').checked, safety:$('opt_enable_safety_checker').checked,
      optional:$('promptlabel').textContent, max:$('opt_max_images')?.max};
  }));
  for (const d of defaults) {
    const layers = d.key.endsWith('layers'), edit = d.key.endsWith('edit');
    if (d.format !== 'png' || d.resolution !== (layers ? '1.5k' : '2k') || d.watermark || !d.safety)
      failures.push(d.key + ': defaults ' + JSON.stringify(d));
    if (!!d.missing !== (layers || edit) || d.request.reference_count !== (layers || edit ? 1 : 0))
      failures.push(d.key + ': quote references');
    if (layers && (d.max !== '100' || d.optional !== 'Prompt (optional)' || d.request.options.max_images !== '30'))
      failures.push(d.key + ': layer settings');
    if (d.result !== '2k 1:1') failures.push(d.key + ': result popup exposes output format');
  }
  await page.evaluate(() => {clearSlots(); selectInPage(['gpt2', null]);});
  return failures;
}

/** WaveSpeed FLUX 3.1 Video References: with no image the panel shows the text endpoint, and the reference
    video/audio boxes only render once the refs endpoint is active. Fill one slot and confirm videos and audios
    appear. fal FLUX 3.1 Video References has no such boxes, so this check is WaveSpeed-only. */
async function reportFlux31VideoRefs(page) {
  const failures = [];
  await page.evaluate(() => { clearSlots(); selectInPage(['flux31-video', 'refs']); });
  await page.evaluate(() => { fillSlotUrl(0); });
  // The boxes re-render once the image is in place; wait for them rather than assume the re-render is synchronous.
  let after = [];
  try {
    await page.waitForFunction(() => document.querySelector('[data-api-input="videos"]'), null, { timeout: 5000 });
    after = await page.evaluate(() => [...document.querySelectorAll('[data-api-input]')].map(e => e.dataset.apiInput));
  } catch (e) { /* leave after empty so the assertion below reports the failure */ }
  // Compare as a set: the refs endpoint lists its fields alphabetically, so the boxes render audios before videos.
  if (after.slice().sort().join() !== 'audios,videos') failures.push('FLUX 3.1 Video refs with an image: ' + after.join() + ' (expected the videos and audios boxes)');
  await page.evaluate(clearSlots);
  return failures;
}

/** Muse Video 2 References: the reference audio box belongs to the reference endpoint, so it appears once an image is
    in the slots, and the quote then carries the image, the clip and no resolution. */
async function reportMuseVideo2Refs(page) {
  const failures = [];
  await page.evaluate(() => { clearSlots(); selectInPage(['muse-video2', 'refs']); fillSlotUrl(0); });
  try {
    await page.waitForFunction(() => document.querySelector('[data-api-input="reference_audios"]'), null, { timeout: 5000 });
    const body = await page.evaluate(() => {
      document.querySelector('[data-api-input="reference_audios"]').value = '["https://example.com/voice.mp3"]';
      return Core.quoteRequest(state.server, readForm(), state.refs, state.aspect).body;
    });
    if (body?.ref_mode !== 'refs' || body.reference_count !== 1 || body.resolution
        || body.api_inputs.reference_audios?.length !== 1) failures.push('Muse Video 2 reference quote: ' + JSON.stringify(body));
  } catch (e) { failures.push('Muse Video 2 refs with an image: no reference audio box'); }
  await page.evaluate(clearSlots);
  return failures;
}

/** Vidu Q4's ref_edit mode: with one reference image in the slots the panel shows the video-reference box, the
    3–16 s duration box and the aspect picker (its own endpoint, not the source-following Edit mode). */
async function reportViduQ4RefEdit(page) {
  const failures = [];
  await page.evaluate(() => { clearSlots(); selectInPage(['vidu-q4', 'ref_edit']); });
  await page.evaluate(() => { fillSlotUrl(0); });
  let inputs = [], duration = null;
  try {
    await page.waitForFunction(() => document.querySelector('[data-api-input="videos"]'), null, { timeout: 5000 });
    inputs = await page.evaluate(() => [...document.querySelectorAll('[data-api-input]')].map(e => e.dataset.apiInput));
    duration = await page.evaluate(() => document.getElementById('durlabel').textContent);
  } catch (e) { /* leave the values empty so the assertions below report the failure */ }
  if (inputs.join() !== 'videos') failures.push('Vidu Q4 ref_edit with an image: ' + inputs.join() + ' (expected the videos box)');
  if (duration !== 'Duration (3–16 s)') failures.push('Vidu Q4 ref_edit duration: ' + duration);
  await page.evaluate(clearSlots);
  return failures;
}

/** Prompt counts follow typing, pasted Unicode text, saved/remixed prompts and restored browser state. */
async function checkPromptCount(page) {
  await page.evaluate(selectInPage, ['gpt2', null]);
  const size = await page.locator('#prompt').boundingBox();
  const expectCount = async text => {
    const actual = await page.textContent('#promptcount');
    if (actual !== text) throw new Error(`Prompt character count: expected ${text}, got ${actual}`);
  };
  await page.fill('#prompt', ''); await expectCount('0 characters');
  await page.locator('#prompt').pressSequentially('A'); await expectCount('1 character');
  await page.fill('#prompt', 'A 🐈\n文'); await expectCount('5 characters');
  await page.evaluate(() => usePrompt('A ceramic bowl')); await expectCount('14 characters');
  await page.reload();
  await page.waitForFunction(() => state.server.models && Object.keys(state.server.models).length);
  await expectCount('14 characters');
  const after = await page.locator('#prompt').boundingBox();
  if (size.width !== after.width || size.height !== after.height) throw new Error('Prompt count changed textarea size');
  // The trash can left of the count empties the box, can be undone with Ctrl+Z, and is disabled while the box is empty.
  const clear = page.locator('#promptclear'), countBox = await page.locator('#promptcount').boundingBox();
  const clearBox = await clear.boundingBox();
  if (Math.abs(clearBox.y + clearBox.height / 2 - (countBox.y + countBox.height / 2)) > 2 || clearBox.x > size.x + 4)
    throw new Error('Prompt clear button is not at the left of the character count row');
  if (await clear.textContent()) throw new Error('Prompt clear button shows text');
  await clear.click(); await expectCount('0 characters');
  if (await page.evaluate(() => localStorage.getItem('prompt')) !== '') throw new Error('Prompt clear did not save the empty box');
  if (!await clear.isDisabled()) throw new Error('Prompt clear button stays enabled on an empty box');
  await page.keyboard.press('Control+z'); await expectCount('14 characters');
  await page.fill('#prompt', ''); await expectCount('0 characters');
  console.log('Prompt character count: typing, Unicode paste, prompt replacement, restore, unchanged textarea size and trash-can clear passed');
}

async function run(cfg, browser) {
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  await quietAnnouncements(page);
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await page.goto(cfg.url);
  await page.waitForFunction(() => state.server.models && Object.keys(state.server.models).length, null, { timeout: 30000 });
  await checkPromptCount(page);
  // page.evaluate sends one function at a time; the helpers the others call are added to the page here
  await page.addScriptTag({ content: [selectInPage, fillSlotUrl, clearSlots].map(String).join('\n') });
  // The state reply can take two seconds or more; a fixed wait read an empty model list.
  await page.waitForFunction(() => state.server.models && Object.keys(state.server.models).length, null, { timeout: 30000 });
  await page.waitForTimeout(500);
  const report = await page.evaluate(reportCases, CASES);
  console.log(JSON.stringify(report, null, 1));
  const tooltips = await reportTooltips(page, '#gear');
  console.log('Tooltips:', JSON.stringify(tooltips));
  const groups = await page.evaluate(reportGroups);
  console.log('NSFW group:', JSON.stringify(groups));
  const picker = await page.evaluate(reportPicker);
  console.log('Options picker:', JSON.stringify(picker));
  const seedream55 = await reportSeedream55(page);
  seedream55.push(...seedream55Failures(report));
  const flux31Refs = await reportFlux31VideoRefs(page);
  const viduQ4RefEdit = await reportViduQ4RefEdit(page);
  const museRefs = await reportMuseVideo2Refs(page);
  console.log('fal Seedream 5.5 controls and release popups:', JSON.stringify(seedream55));
  console.log('FLUX 3.1 Video reference inputs:', JSON.stringify(flux31Refs));
  console.log('Vidu Q4 ref_edit inputs:', JSON.stringify(viduQ4RefEdit));
  console.log('Muse Video 2 reference inputs:', JSON.stringify(museRefs));
  const balanceRows = {};
  for (const [i, model] of ['gpt2', 'bfl-flux3-video', 'gpt2'].entries()) {
    await page.evaluate(selectInPage, [model, null]);
    balanceRows[`${i + 1}. ${model} at once`] = await page.evaluate(balanceProviders);   // its balance is still being checked
    await page.waitForTimeout(2000);
    balanceRows[`${i + 1}. ${model} after checking`] = await page.evaluate(balanceProviders);
  }
  console.log('Balance lines:', JSON.stringify(balanceRows));
  const cheaper = await page.evaluate(reportCheaper);
  console.log('Cheaper versions:', JSON.stringify(cheaper));
  const tags = await page.evaluate(reportTags);
  console.log('Prompt tags:', JSON.stringify(tags));
  const refClear = await page.evaluate(reportRefClear);
  console.log('Reference trash can:', JSON.stringify(refClear));
  if (cfg.shotDir) { fs.mkdirSync(cfg.shotDir, { recursive: true });
    for (const closed of [true, false]) {
      await page.evaluate(c => { clearSlots(); fillSlotUrl(0); document.getElementById('refbox').classList.toggle('closed', c); }, closed);
      await page.locator('#refbox').screenshot({ path: path.join(cfg.shotDir, `refclear-${closed ? 'closed' : 'open'}.png`) });
    }
    await page.evaluate(clearSlots); }
  // Switching to a provider without a key opens Options. Close it through its normal control.
  console.log('Options after cheaper switch:', await page.locator('#modal').isVisible());
  if (await page.locator('#modal').isVisible()) await page.locator('#close').click();
  await page.locator('#modal').waitFor({ state: 'hidden' });
  const slotDrag = await reportSlotDrag(page);
  console.log('Slot drag:', JSON.stringify(slotDrag));
  const aspectDrag = await reportAspectDrag(page);
  console.log('Aspect drag:', JSON.stringify(aspectDrag));
  if (cfg.shotDir) {
    fs.mkdirSync(cfg.shotDir, { recursive: true });
    await page.evaluate(() => { selectInPage(['gpt2', null]); fillSlotUrl(0);
      const t = document.getElementById('prompt'); t.value = 'a cat like @image1 on the sofa from @image 2, in the style of a\nwatercolour'; t.dispatchEvent(new Event('input', { bubbles: true })); });
    await page.locator('#promptwrap').screenshot({ path: path.join(cfg.shotDir, 'prompt-tags.png') });
    await page.evaluate(clearSlots);
  }
  const priceOf = async choice => {
    await page.evaluate(selectInPage, choice);
    await page.evaluate(() => { const c = document.getElementById('count'); c.value = '1'; c.dispatchEvent(new Event('change', { bubbles: true })); });
    await page.waitForTimeout(1500);
    return page.evaluate(() => document.getElementById('go').textContent);
  };
  const price = { video: await priceOf(['bfl-flux3-video', 'frames']), image: await priceOf(['bfl-flux2-pro', null]) };
  console.log('FLUX 2 Pro button:', price.image, '· FLUX 3 Video button:', price.video);
  const multiAspect = await reportMultiAspect(page);
  console.log('Several aspect ratios:', JSON.stringify(multiAspect));
  const framePicker = await reportFramePicker(page);
  console.log('Frame picker:', JSON.stringify(framePicker));
  const optionsSections = [...seedream55, ...await reportOptionsSections(page, cfg.shotDir), ...await reportApiUrls(page)];
  console.log("Options sections:", JSON.stringify(optionsSections));
  const browse = await reportBrowse(page);
  const workspaces = await reportWorkspaces(page);
  console.log("Workspaces:", JSON.stringify(workspaces));
  const promptTransfer = await reportPromptTransfer(page, cfg.shotDir); optionsSections.push(...promptTransfer);
  console.log('Prompt transfer:', JSON.stringify(promptTransfer));
  const backup = await reportBackup(page);
  console.log('Backup:', JSON.stringify(backup));
  const workspaceExport = await reportWorkspaceExport(page);
  console.log('Workspace export:', JSON.stringify(workspaceExport));
  const workspaceImport = await reportWorkspaceImport(cfg, browser);
  console.log('Workspace import:', JSON.stringify(workspaceImport));
  const promptViewer = await reportPromptViewer(page, cfg.shotDir);
  console.log('Saved prompts viewer:', JSON.stringify(promptViewer));
  const registeredTest = await reportRegisteredTest(cfg, browser);
  console.log('Registered Test workspace:', JSON.stringify(registeredTest));
  console.log('Browse:', JSON.stringify(browse));
  const version = await reportVersion(page);
  console.log('Version label:', JSON.stringify(version));
  const remix = await reportRemix(page);
  const rejectRemix = await reportRejectRemix(page);
  console.log('Remix styles:', JSON.stringify(remix));
  console.log('Reject remix:', JSON.stringify(rejectRemix));
  const remixWarmup = await reportRemixWarmup(page);
  console.log('Remix warm-up:', JSON.stringify(remixWarmup));
  const remixLoadWarmup = await reportRemixLoadWarmup(browser, cfg);
  console.log('Remix warm-up at page load:', JSON.stringify(remixLoadWarmup));
  const viewer = await reportViewer(page);
  console.log('Result viewer:', JSON.stringify(viewer));
  const viewer3d = await report3dViewer(page, cfg.shotDir);
  console.log('3D viewer and editor:', JSON.stringify(viewer3d));
  const meshResults = await report3dResults(page);
  console.log('3D generated results:', JSON.stringify(meshResults));
  if (cfg.shotDir) fs.mkdirSync(cfg.shotDir, { recursive: true });
  const titleBar = await reportTitleBar(page, cfg.shotDir);
  const resultPages = await reportResultPages(page);
  console.log('Title bar:', JSON.stringify(titleBar));
  const filters = await reportFilters(page, cfg.shotDir);
  console.log('Results filters:', JSON.stringify(filters));
  const samePrompt = await reportSamePrompt(page, cfg.shotDir);
  console.log('Same prompt and saved prompts search:', JSON.stringify(samePrompt));
  const exportDrag = await reportExportDrag(page);
  const fave = await reportFave(page);
  const failedCopy = await reportFailedCopy(page);
  console.log('Failed result copy:', JSON.stringify(failedCopy));
  const countdown = await reportCountdown(page);
  console.log('Arrival countdown:', JSON.stringify(countdown));
  console.log('Export .txt drag:', JSON.stringify(exportDrag));
  const devMode = await reportDevMode(page, cfg.shotDir);
  console.log('Developer mode:', JSON.stringify(devMode));
  if (cfg.shotDir) {
    fs.mkdirSync(cfg.shotDir, { recursive: true }); await page.screenshot({ path: path.join(cfg.shotDir, 'online.png') });
    await page.evaluate(() => { document.getElementById('gear').click(); document.querySelector('[data-model-visible="flux2-klein"]').scrollIntoView(); });
    await page.screenshot({ path: path.join(cfg.shotDir, 'options.png') });
    await page.evaluate(() => document.getElementById('close').click());
    await page.evaluate(selectInPage, ['nano-banana2', null]);   // widest ratio range, 8:1 to 1:8
    await page.locator('#aspectbox').screenshot({ path: path.join(cfg.shotDir, 'aspects.png') });
    await page.evaluate(selectInPage, ['flux3-klein', null]);   // the cheaper-provider line and flag
    await page.locator('#left').screenshot({ path: path.join(cfg.shotDir, 'cheaper.png') });
    await page.evaluate(() => { const left = document.getElementById('left'); left.scrollTop = left.scrollHeight; });
    await page.screenshot({ path: path.join(cfg.shotDir, 'version.png'), clip: { x: 0, y: 600, width: 420, height: 300 } });
  }
  if (cfg.dumpFile) {
    fs.writeFileSync(cfg.dumpFile, JSON.stringify(await dumpPage(page), null, 1));
    console.log('DOM snapshots written to', cfg.dumpFile);
  }
  return { page, errors, failures: [...optionsSections, ...tooltips, ...caseFailures(report), ...ltxFailures(report), ...meshyFailures(report), ...new3dFailures(report), ...seedreamUsFailures(report), ...bflVideoFailures(report), ...bflFlux31VideoFailures(report), ...flux31VideoFailures(report), ...flux31Refs, ...viduQ4Failures(report), ...museVideo2Failures(report), ...kling45Failures(report), ...pixverse7Failures(report), ...viduQ4RefEdit, ...museRefs, ...bflFlux31Failures(report), ...flux31Failures(report), ...nb3Failures(report), ...wsNb3Failures(report), ...groupFailures(groups), ...pickerFailures(picker), ...priceFailures(price), ...multiAspectFailures(multiAspect), ...tagFailures(tags), ...refClearFailures(refClear), ...slotDragFailures(slotDrag), ...aspectDragFailures(aspectDrag), ...balanceRowFailures(balanceRows), ...cheaperFailures(cheaper), ...versionFailures(version), ...browseFailures(browse), ...workspaceFailures(workspaces), ...backupFailures(backup), ...workspaceExportFailures(workspaceExport), ...workspaceImportFailures(workspaceImport), ...promptViewerFailures(promptViewer), ...registeredTestFailures(registeredTest), ...framePickerFailures(framePicker), ...remixFailures(remix), ...rejectRemixFailures(rejectRemix), ...remixWarmupFailures(remixWarmup), ...remixLoadWarmupFailures(remixLoadWarmup), ...viewerFailures(viewer), ...viewer3dFailures(viewer3d), ...viewer3dFailures(meshResults), ...titleBarFailures(titleBar), ...resultPagesFailures(resultPages), ...filterFailures(filters), ...samePromptFailures(samePrompt), ...exportDragFailures(exportDrag), ...faveFailures(fave), ...failedCopyFailures(failedCopy), ...countdownFailures(countdown), ...devModeFailures(devMode)] };
}
async function reportFavicon(browser, cfg) {
  const page = await browser.newPage();
  await quietAnnouncements(page);
  try {
    await page.goto(cfg.url);
    const icon = await page.locator('link[rel="icon"]').getAttribute('href');
    const response = await page.request.get(new URL(icon, cfg.url).href);
    const bytes = await response.body();
    if (response.status() !== 200 || response.headers()['content-type'] !== 'image/vnd.microsoft.icon'
        || !bytes.equals(fs.readFileSync(path.join(ROOT, 'favicon.ico')))) return ['Favicon response differs from the bundled icon'];
    const size = await page.evaluate(async href => {
      const image = new Image(); image.src = href; await image.decode();
      return [image.naturalWidth, image.naturalHeight];
    }, icon);
    console.log('Favicon:', JSON.stringify({href: icon, decodedSize: size}));
    return size[0] === 48 && size[1] === 48 ? [] : ['Browser could not decode the 48px favicon'];
  } finally { await page.close(); }
}

/** Real TLS uses only the synthetic CA SPKI; all ordinary certificate checks remain
 * enabled outside that exact test CA. Python separately verifies trust/IP/protocol. */
async function runHttps(cfg, env, chromium) {
  const assert = require('node:assert/strict'), {execFileSync} = require('child_process');
  const python = require('./python_runtime').findPython(ROOT), tlsPort = cfg.port + 1;
  if (await isUp(cfg.url)) throw new Error('Fixture local port already occupied.');
  const prepared = JSON.parse(execFileSync(python.file, [...python.args, 'tools/https_fixture.py', 'prepare', String(tlsPort)], {cwd:ROOT, encoding:'utf8'}));
  let child;
  const start = () => {
    child = spawn(python.file, [...python.args, 'tools/https_fixture.py', 'serve', String(cfg.port)],
      {cwd:ROOT, stdio:['pipe','pipe','pipe'], env:{...process.env, MONDOCRAFT_NO_CHECK:'1'}});
    child.stderr.on('data', b => process.stderr.write(b));
    return child;
  };
  const stop = async () => { const current = child; if (!current || current.exitCode !== null) return;
    await new Promise(resolve => { current.once('exit', resolve); current.kill('SIGINT'); }); };
  process.on('exit', () => child?.kill());
  start();
  const browser = await chromium.launch({executablePath:findChrome(env), args:[`--ignore-certificate-errors-spki-list=${prepared.spki}`]});
  const context = await browser.newContext(), failures = [];
  await quietAnnouncements(context);
  try {
    await waitUp(cfg.url, true);
    const local = route => fetch(cfg.url + route);
    const net = async () => (await local('api/network')).json();
    for (let i=0; i<100 && !(await net()).url; i++) await new Promise(r=>setTimeout(r,100));
    assert.ok((await net()).url.startsWith('https://'));
    const cert = await local('api/network/certificate');
    assert.equal(cert.status,200); const publicCert = await cert.text();
    assert.ok(publicCert.includes('BEGIN CERTIFICATE')); assert.ok(!publicCert.includes('PRIVATE KEY'));
    const page = await context.newPage(), mixed = [];
    page.on('request', r => {if(r.url().startsWith('http://')) mixed.push(r.url());});
    page.on('pageerror', e => failures.push(String(e)));
    const tlsUrl = `https://127.0.0.1:${tlsPort}/`;
    await page.goto(tlsUrl);
    await page.locator('#pairing').waitFor({state:'visible'});
    assert.equal(await page.evaluate(async()=> (await fetch('/api/network/certificate')).status),401);
    await page.fill('#paircode',(await net()).code);
    await Promise.all([page.waitForNavigation({waitUntil:'load'}), page.click('#pairbtn')]);
    await page.waitForFunction(()=>state.server.models && Object.keys(state.server.models).length);
    const cookie = (await context.cookies()).find(c=>c.name==='__Host-mondocraft_device');
    assert.ok(cookie && cookie.secure && cookie.httpOnly && cookie.sameSite==='Strict' && cookie.path==='/');
    for (const route of ['certificate','', 'certificate/reset']) {
      const status = await page.evaluate(async route => (await fetch('/api/network'+(route?'/'+route:''),
        route.endsWith('reset')?{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'}:{})).status, route);
      assert.equal(status,403);
    }
    await page.fill('#prompt','A neutral blue triangle on a white table');
    await page.selectOption('#model','gpt2');
    await page.selectOption('#count','3');
    await page.selectOption('#res','2k');
    const small = await report3dViewer(page); assert.deepEqual(viewer3dFailures(small),[]);
    const frame = page.frames().find(f=>f!==page.mainFrame());
    const retained = async () => {
      assert.equal(await page.locator('#prompt').inputValue(),'A neutral blue triangle on a white table');
      assert.equal(await page.locator('#model').inputValue(),'gpt2');
      assert.equal(await page.locator('#count').inputValue(),'3');
      assert.equal(await page.locator('#res').inputValue(),'2k');
      assert.equal(await frame.locator('#rMesh').textContent(),'1');
      assert.equal(await frame.locator('#mtXv').textContent(),'0.75');
    };
    const recovered = async () => {
      await page.waitForFunction(()=>!document.body.classList.contains('offline'),null,{timeout:30000});
      assert.equal(await page.evaluate(async()=> (await fetch('/api/state')).status),200);
      await retained();
    };
    await stop();
    await page.waitForFunction(()=>document.body.classList.contains('offline'),null,{timeout:30000});
    start(); await waitUp(cfg.url,true); await recovered();
    const toggle = async on => fetch(cfg.url+'api/network',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({on})});
    await toggle(false);
    await page.waitForFunction(()=>document.body.classList.contains('offline'),null,{timeout:30000});
    await toggle(true); await recovered();
    const renewal = new Promise((resolve,reject)=>{ let data=''; const timer=setTimeout(()=>reject(new Error('Renewal timed out')),15000);
      const read=b=>{data+=b; if(data.includes('"renewed"')) {child.stdout.off('data',read); clearTimeout(timer); resolve(data);}};
      child.stdout.on('data',read); });
    child.stdin.write('renew\n'); assert.ok((await renewal).includes('"renewed": true'));
    await recovered();
    const devices=(await net()).devices; assert.equal(devices.length,1);
    await fetch(cfg.url+'api/network/remove',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:devices[0].id})});
    assert.equal(await page.evaluate(async()=> (await fetch('/api/state')).status),401);
    assert.deepEqual(mixed,[]);
    console.log('Real HTTPS: pairing, cookie flags, local-only gates, restart, toggle, renewal, prompt/settings/viewer retention, revocation, mixed-content check passed.');
    return failures;
  } finally {await context.close(); await browser.close(); await stop();}
}

async function main(cfg, env) {
  const { chromium } = require(findPlaywrightCore(env));
  if (cfg.https) return runHttps(cfg, env, chromium);
  if (await isUp(cfg.url)) throw new Error(`Port ${cfg.port} is already in use: set PORT.`);
  const server = startServer(cfg.port);
  await waitUp(cfg.url, true);
  const pending = await fetch(cfg.url + 'api/model-updates').then(r => r.json()).then(j => j.pending || [], () => []);
  if (pending.length) console.log('New models dialog pending in the app (hidden from this check; copy it to TODO.md and dismiss it):\n'
    + pending.map(m => `  ${m.provider || 'WaveSpeed'} ${m.id} ${m.type || ''}`).join('\n'));
  const browser = await chromium.launch({ executablePath: findChrome(env) });
  try {
    const faviconFailures = await reportFavicon(browser, cfg);
    if (faviconFailures.length) return faviconFailures;
    if (cfg.onlyWorkspaceImport) {
      const result = await reportWorkspaceImport(cfg, browser);
      console.log('Workspace import:', JSON.stringify(result));
      return workspaceImportFailures(result);
    }
    if (cfg.onlyThemes) {
      const failures = await reportThemes(browser, cfg);
      console.log('Colour themes:', JSON.stringify(failures));
      return failures;
    }
    if (cfg.onlyModels || cfg.onlyViewer || cfg.onlyTransfer || cfg.only3d || cfg.extended3d || cfg.onlyApiUrls) {
      const page = await browser.newPage({ viewport: { width: 1400, height: 900 } }), errors = [];
      await quietAnnouncements(page); page.on('pageerror', e => { errors.push(String(e)); console.error('Page error:', String(e)); });
      page.on('console', m => { if (m.type() === 'error') console.error('Browser error:', m.text()); });
      await page.goto(cfg.url); await page.waitForFunction(() => state.server.models && Object.keys(state.server.models).length);
      await page.addScriptTag({content:[selectInPage,fillSlotUrl,clearSlots].map(String).join('\n')});
      if (cfg.onlyApiUrls) {
        const failures = await reportApiUrls(page);
        console.log('Custom API URL saves:', JSON.stringify(failures));
        return [...failures, ...errors];
      }
      if (cfg.onlyModels) {
        const report = await page.evaluate(reportCases, CASES), picker = await page.evaluate(reportPicker);
        const seedream = await reportSeedream55(page);
        const november = await reportNovemberModels(page);
        const flux31Refs = await reportFlux31VideoRefs(page);
        const viduQ4RefEdit = await reportViduQ4RefEdit(page);
        const museRefs = await reportMuseVideo2Refs(page);
        console.log('Model controls:', JSON.stringify(report));
        console.log('Options picker:', JSON.stringify(picker));
        console.log('fal Seedream 5.5 controls and rendered release popups:', JSON.stringify(seedream));
        console.log('November models, media inputs and rendered release popups:', JSON.stringify(november));
        console.log('FLUX 3.1 Video reference inputs:', JSON.stringify(flux31Refs));
        console.log('Vidu Q4 ref_edit inputs:', JSON.stringify(viduQ4RefEdit));
        console.log('Muse Video 2 reference inputs:', JSON.stringify(museRefs));
        return [...caseFailures(report), ...ltxFailures(report), ...meshyFailures(report), ...new3dFailures(report), ...seedreamUsFailures(report), ...seedream55Failures(report), ...bflFlux31VideoFailures(report), ...flux31VideoFailures(report), ...viduQ4Failures(report), ...museVideo2Failures(report), ...kling45Failures(report), ...pixverse7Failures(report), ...bflFlux31Failures(report), ...flux31Failures(report), ...nb3Failures(report), ...wsNb3Failures(report),
          ...pickerFailures(picker), ...seedream, ...november, ...flux31Refs, ...viduQ4RefEdit, ...museRefs, ...errors];
      }
      if (cfg.onlyTransfer) {
        const failures = await reportPromptTransfer(page, cfg.shotDir);
        console.log('Prompt transfer:', JSON.stringify(failures));
        return [...failures, ...errors];
      }
      if (cfg.onlyViewer) {
        const report = await reportViewer(page);
        console.log('Result viewer:', JSON.stringify(report));
        return [...viewerFailures(report), ...errors];
      }
      const report = await (cfg.extended3d ? report3dViewerExtended : report3dViewer)(page, cfg.shotDir);
      console.log('3D viewer and editor:', JSON.stringify(report));
      const results = cfg.extended3d ? {} : await report3dResults(page);
      console.log('3D generated results:', JSON.stringify(results));
      return [...(cfg.extended3d ? viewer3dExtendedFailures : viewer3dFailures)(report), ...viewer3dFailures(results), ...errors];
    }
    const themes = await reportThemes(browser, cfg);
    console.log('Colour themes:', JSON.stringify(themes));
    const online = await run(cfg, browser);
    online.failures.push(...themes);
    online.failures.push(...await runLanguages(cfg, browser));
    online.failures.push(...await runNetwork(cfg, browser));
    online.failures.push(...await runPromptScroll(cfg, chromium, findChrome(env)));
    const offline = cfg.offline ? await offlineRun(online.page, cfg, server) : { failures: [], server };
    offline.server.kill();
    return [...online.failures, ...offline.failures, ...online.errors.map(e => 'page error: ' + e)];
  } finally {
    await browser.close();
    server.kill();
  }
}

if (require.main === module) {
  main(parseArgs(process.argv.slice(2), process.env), process.env).then(failures => {
    if (failures.length) { console.error('FAILED:\n' + failures.join('\n')); process.exit(1); }
    console.log('UI check passed.');
  }, e => { console.error(e); process.exit(1); });
}
module.exports = { parseArgs, caseFailures, bflVideoFailures, bflFlux31VideoFailures, groupFailures, pickerFailures, priceFailures, cheaperFailures, offlineFailures, versionFailures, browseFailures, workspaceFailures, backupFailures, registeredTestFailures, networkFailures, languageFailures, promptScrollFailures, maskVolatile };
