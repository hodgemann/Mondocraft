"""The WaveSpeed 3D additions: schemas, named-view slots, defaults and free price quotes. No network.

Run: .venv/bin/python -m unittest tests.test_ws_3d
"""
import unittest
from unittest.mock import patch

import server
from providers import wavespeed as ws

TRIPO_I23D = 'tripo3d-v2.5-image-to-3d'
TRIPO_MULTI = 'tripo3d-v2.5-multiview-to-3d'
TRIPO_H35_I23D = 'tripo3d-h3.5-image-to-3d'
TRIPO_H35_MULTI = 'tripo3d-h3.5-multiview-to-3d'
TRIPO_H35_T23D = 'tripo3d-h3.5-text-to-3d'
SEED3D = 'bytedance-seed3d-3.0-image-to-3d'
IDOL = 'wavespeed-ai-idol-image-to-3d'
HUNYUAN_T23D = 'wavespeed-ai-hunyuan-3d-v3.6-text-to-3d'
HUNYUAN_I23D = 'wavespeed-ai-hunyuan-3d-v3.6-image-to-3d'
NEW_KEYS = [TRIPO_I23D, TRIPO_MULTI, TRIPO_H35_I23D, TRIPO_H35_MULTI, TRIPO_H35_T23D,
            SEED3D, IDOL, HUNYUAN_T23D, HUNYUAN_I23D]
URL = 'https://example.com/view.png'


class Ws3dTests(unittest.TestCase):
    def params(self, key, **extra):
        return {'model': key, 'prompt': 'A wooden chair', 'count': 1, 'refs': [], 'options': {}, **extra}

    def payload(self, key, images, **extra):
        _, body = ws.build_payload(self.params(key, **extra), images, 0, ws.MODELS)
        return body

    def test_metadata_and_cheapest_best_defaults(self):
        released = {TRIPO_I23D: '2025-01-23', TRIPO_MULTI: '2025-01-23', SEED3D: None,
                    IDOL: '2026-11-16', HUNYUAN_T23D: '2026-11-27', HUNYUAN_I23D: '2026-11-27',
                    TRIPO_H35_I23D: '2026-11-25', TRIPO_H35_MULTI: '2026-11-25', TRIPO_H35_T23D: '2026-11-25'}
        base = {TRIPO_I23D: 0.324, TRIPO_MULTI: 0.324, SEED3D: 0.70, IDOL: 0.05,
                HUNYUAN_T23D: 3.00, HUNYUAN_I23D: 2.10,
                TRIPO_H35_I23D: 0.48, TRIPO_H35_MULTI: 0.48, TRIPO_H35_T23D: 0.48}
        for key in NEW_KEYS:
            m = ws.MODELS[key]
            self.assertEqual(m['kind'], '3d')
            self.assertEqual(m.get('released'), released[key])
            self.assertEqual(m['base_price'], base[key])
            self.assertTrue(m['remote_price'])
            self.assertFalse(m.get('default_visible'))
            self.assertNotIn(key, server.DEFAULT_VISIBLE_MODELS)
            self.assertNotIn('enable_content_filter', [o['key'] for o in m['options']])
        defaults = {o['key']: o['default'] for o in ws.MODELS[TRIPO_I23D]['options']}
        self.assertEqual(defaults['texture_version'], 'v3.5-20260815')
        self.assertEqual(defaults['texture_quality'], 'standard')
        self.assertTrue(defaults['pbr'])
        self.assertEqual({o['key']: o['default'] for o in ws.MODELS[SEED3D]['options']}['geometry_quality'], 'low')
        for key in (HUNYUAN_T23D, HUNYUAN_I23D):
            d = {o['key']: o['default'] for o in ws.MODELS[key]['options']}
            self.assertEqual(d['texture_resolution'], '8k')   # same price as 4k, verified by free quote
            self.assertTrue(d['enable_pbr'])                  # free, verified by free quote
            self.assertEqual(d['generate_type'], 'Normal')
        # Tripo H3.5: its schema defaults are already the cheapest tier, so nothing is overridden.
        # Free quotes 2026-12-04: standard geometry + standard textures $0.48; detailed geometry $0.66;
        # detailed textures $0.60; extreme (8K) textures $0.72; separate parts $0.72.
        for key in (TRIPO_H35_I23D, TRIPO_H35_MULTI, TRIPO_H35_T23D):
            d = {o['key']: o['default'] for o in ws.MODELS[key]['options']}
            self.assertEqual(d['geometry_quality'], 'standard')
            self.assertEqual(d['texture_quality'], 'standard')   # 'fast' costs the same and is the lesser setting
            self.assertTrue(d['texture'])
            self.assertTrue(d['pbr'])                            # free, verified by free quote
            self.assertFalse(d['generate_parts'])

    def test_every_schema_field_is_offered_as_an_option(self):
        handled = {'prompt', 'seed', 'negative_prompt', 'model'}
        for key in NEW_KEYS:
            m = ws.MODELS[key]
            uploads = {n for n, prop in m['mesh_schema'].items()
                       if prop.get('x-ui-component') in ('uploader', 'uploaders')}
            offered = {o['key'] for o in m['options']}
            self.assertEqual(set(m['mesh_schema']) - handled - uploads, offered, key)

    def test_single_image_models_send_the_image_field(self):
        for key in (TRIPO_I23D, TRIPO_H35_I23D, IDOL):
            body = self.payload(key, [URL])
            self.assertEqual(body['image'], URL)
            self.assertNotIn('enable_content_filter', body)

    def test_text_to_3d_takes_a_prompt_and_no_references(self):
        for key, defaults in ((HUNYUAN_T23D, {'texture_resolution': '8k', 'enable_pbr': True}),
                              (TRIPO_H35_T23D, {'texture_quality': 'standard', 'pbr': True})):
            m = ws.MODELS[key]
            self.assertEqual(m['max_refs'], 0)
            self.assertFalse(m['needs_image'])
            body = self.payload(key, [])
            self.assertEqual(body['prompt'], 'A wooden chair')
            for name, value in defaults.items():
                self.assertEqual(body[name], value)
            with self.assertRaises(ws.ProviderError):
                self.payload(key, [URL])

    def test_h35_text_to_3d_sends_its_negative_prompt_and_seeds(self):
        params = self.params(TRIPO_H35_T23D, negative='blurry',
                             options={'image_seed': 7, 'model_seed': 11, 'texture_seed': 13})
        _, body = ws.build_payload(params, [], 0, ws.MODELS)
        self.assertEqual(body['negative_prompt'], 'blurry')
        self.assertEqual((body['image_seed'], body['model_seed'], body['texture_seed']), (7, 11, 13))
        _, body = ws.build_payload(self.params(TRIPO_H35_T23D), [], 0, ws.MODELS)
        self.assertNotIn('negative_prompt', body)     # empty, so not sent
        self.assertNotIn('image_seed', body)          # empty by default, so not sent
        self.assertNotIn('model_seed', body)

    def test_named_views_keep_their_own_slot_across_a_gap(self):
        # front (slot 0) + top (slot 4) only: the top URL must land in the top field, not shift into back/left.
        refs = [{'slot': 0}, {'slot': 4}]
        body = self.payload(SEED3D, [URL, URL + '?top'], refs=refs)
        self.assertEqual(body['front_image'], URL)
        self.assertEqual(body['top_image'], URL + '?top')
        self.assertNotIn('back_image', body)
        body = self.payload(HUNYUAN_I23D, [URL, URL + '?top'], refs=refs)
        self.assertEqual(body['image'], URL)
        self.assertEqual(body['top_image'], URL + '?top')
        self.assertNotIn('back_image', body)

    def test_named_views_without_slots_fill_from_the_front(self):
        body = self.payload(SEED3D, [URL, URL + '?back'])
        self.assertEqual(body['front_image'], URL)
        self.assertEqual(body['back_image'], URL + '?back')

    def test_multiview_needs_two_views_in_slot_order(self):
        for key in (TRIPO_MULTI, TRIPO_H35_MULTI):
            with self.subTest(key=key), self.assertRaises(ws.ProviderError):
                self.payload(key, [URL])                      # below minItems 2
            with self.subTest(key=key), self.assertRaises(ws.ProviderError):
                self.payload(key, [URL, URL], refs=[{'slot': 0}, {'slot': 2}])   # gap
            body = self.payload(key, [URL, URL + '?left'])
            self.assertEqual(body['images'], [URL, URL + '?left'])
            body = self.payload(key, [URL] * 4, refs=[{'slot': i} for i in range(4)])
            self.assertEqual(len(body['images']), 4)

    def test_invalid_options_fail_before_submission(self):
        cases = [(HUNYUAN_I23D, {'face_count': 2000001}), (HUNYUAN_I23D, {'face_count': 999}),
                 (HUNYUAN_I23D, {'face_count': 1000.5}), (HUNYUAN_I23D, {'generate_type': 'bad'}),
                 (HUNYUAN_I23D, {'enable_pbr': 'yes'}), (SEED3D, {'geometry_quality': 'ultra-high'}),
                 (IDOL, {'num_gaussians': 10}), (TRIPO_I23D, {'texture_quality': 'mega'}),
                 (TRIPO_H35_I23D, {'face_limit': 4999}), (TRIPO_H35_I23D, {'face_limit': 5000001}),
                 (TRIPO_H35_I23D, {'geometry_quality': 'ultra'}), (TRIPO_H35_I23D, {'pbr': 'yes'}),
                 (TRIPO_H35_MULTI, {'texture_quality': 'mega'})]
        for key, options in cases:
            n = max(1, ws.MODELS[key].get('min_refs', 0))
            with self.subTest(key=key, options=options), patch.object(ws, 'submit') as submit:
                with self.assertRaises((ValueError, ws.ProviderError)):
                    server.start_batch(self.params(key, options=options,
                                                   refs=[{'slot': i, 'url': URL} for i in range(n)]))
                submit.assert_not_called()

    def test_free_quote_sends_the_defaults(self):
        with patch.object(server, 'get_key', return_value='key'), \
                patch.object(ws, 'quote_price', return_value=(2.1, 2.1)) as quote:
            for key in NEW_KEYS:
                m = ws.MODELS[key]
                n = max(1 if m['needs_image'] else 0, m.get('min_refs', 0))
                result = server.estimate_cost(key, None, {}, n, 1, aspect='auto')
                body = quote.call_args.args[3]
                self.assertEqual(quote.call_args.args[2], m['t2i'])
                self.assertFalse(set(m['mesh_required']) - set(body))
                self.assertNotIn('enable_content_filter', body)
                self.assertEqual(result['total_after_discount_usd'], 2.1)
        # the text-to-3d quote carries no reference image
        with patch.object(server, 'get_key', return_value='key'), \
                patch.object(ws, 'quote_price', return_value=(3.0, 3.0)) as quote:
            server.estimate_cost(HUNYUAN_T23D, None, {}, 0, 1, aspect='auto')
            body = quote.call_args.args[3]
            self.assertEqual(body['prompt'], 'Price quote')
            self.assertNotIn('image', body)


if __name__ == '__main__':
    unittest.main()