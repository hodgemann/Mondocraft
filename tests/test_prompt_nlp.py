"""Natural language remix style tests (prompt_nlp). No API calls or media generation.

They use the small English model (en_core_web_sm) when it is installed, and skip when spaCy is missing.
The Kindred test needs word vectors and runs in a subprocess with en_core_web_lg or en_core_web_md."""
import importlib.util
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

if importlib.util.find_spec("en_core_web_sm"):
    os.environ.setdefault("MONDOCRAFT_SPACY_MODEL", "en_core_web_sm")

import prompt_nlp
import prompt_remix
import server

HAVE_NLP = prompt_nlp.model_name() is not None
VECTOR_MODEL = next((m for m in ("en_core_web_lg", "en_core_web_md") if importlib.util.find_spec(m)), None)

FRAME = "in a soft watercolor style with warm practical lighting, no text, no words."
PROMPTS = [
    f"A red fox sleeps under an old oak tree beside a frozen river at dawn, {FRAME}",
    f"A grey owl watches a quiet harbor full of fishing boats from a broken mast, {FRAME}",
    f"Two tiny robots repair a brass telescope on a crowded rooftop garden at night, {FRAME}",
    f"A sleepy dragon guards a pile of golden teacups inside a mossy cave, {FRAME}",
    f"An elderly sailor (extremely detailed:1.4) paints a striped lighthouse without copyright infringement, {FRAME}",
]


def corpus(sources=PROMPTS, counted=None):
    families = prompt_remix.prompt_families([prompt_remix.prompt_words(s) for s in sources])
    return prompt_nlp.corpus(sources, families, counted)


class ArticleTests(unittest.TestCase):
    def test_article_suits_the_next_word(self):
        for word, article in (("owl", "an"), ("unicorn", "a"), ("hour", "an"), ("robot", "a"), ("European", "a"),
                              ("elderly", "an"), ("one", "a")):
            self.assertEqual(prompt_nlp._article(word), article, word)

    def test_bracket_groups_mark_weighting_syntax(self):
        text = "a cat (extremely detailed:1.4) and (a hat) [blue]"
        self.assertEqual([(text[s:e], w) for s, e, w in prompt_nlp._bracket_groups(text)],
                         [("(extremely detailed:1.4)", True), ("(a hat)", False), ("[blue]", False)])


@unittest.skipUnless(HAVE_NLP, "spaCy and an English model are not installed")
class StyleTests(unittest.TestCase):
    def test_shared_phrases_are_frame_and_rare_ones_are_ideas(self):
        cp = corpus()
        self.assertIn("soft watercolor style", cp.frame_phrases)
        fox = {c.key for c in cp.ideas[0]}
        self.assertIn("red fox", fox)
        self.assertFalse(fox & cp.frame_phrases)
        guards = {c.key for ideas in cp.ideas for c in ideas}
        self.assertNotIn("copyright infringement", guards)   # "without …" keeps its place
        self.assertNotIn("text", guards)

    def test_each_style_makes_new_drafts_that_keep_guards_and_prompt_syntax(self):
        cp = corpus()
        for style in ("swap", "crossover", "restage", "mutate", "metamorph", "chimera", "fractal", "portal",
                      "kaleidoscope", "fever"):
            drafts = prompt_nlp.search(cp, style, [0] * len(PROMPTS), random.Random(4), 6)
            self.assertTrue(drafts, style)
            for draft, (a, b) in drafts:
                self.assertNotIn(draft, PROMPTS)
                self.assertIn(a, PROMPTS)
                self.assertIn(b, PROMPTS)
                self.assertTrue(draft.endswith("no text, no words."), (style, draft))
                self.assertIn("soft watercolor style", draft)
                self.assertTrue(cp.is_new(draft), (style, draft))
                self.assertEqual(draft.count("detailed"), draft.count("(extremely detailed:1.4)"), draft)
                self.assertEqual(draft.count("("), draft.count(")"))
                self.assertLessEqual(prompt_nlp._repeats(draft), 0)

    def test_cast_swap_replaces_a_subject_with_the_other_prompts_subject(self):
        cp = corpus(PROMPTS[:2])
        draft = prompt_nlp.swap(cp, 0, 1, random.Random(1))
        self.assertTrue(draft.startswith("A grey owl sleeps under an old oak tree"), draft)

    def test_crossover_joins_the_two_subjects(self):
        cp = corpus(PROMPTS[:2])
        draft = prompt_nlp.crossover(cp, 0, 1, random.Random(1))
        self.assertRegex(draft, r"^A red fox (with|alongside) a grey owl sleeps under an old oak tree")

    def test_restage_moves_ideas_into_the_other_scene(self):
        cp = corpus(PROMPTS[:2])
        draft = prompt_nlp.restage(cp, 0, 1, random.Random(2))
        self.assertIn("watches", draft)          # B's wording
        self.assertIn("red fox", draft)          # A's subject in B's subject place
        self.assertNotIn("grey owl", draft)

    def test_mutate_gives_ideas_the_other_prompts_descriptive_words(self):
        cp = corpus([PROMPTS[0], PROMPTS[3]])
        draft = prompt_nlp.mutate(cp, 0, 1, random.Random(3))
        self.assertTrue({"sleepy", "golden", "mossy"} & set(draft.split()), draft)
        self.assertIn("fox", draft)

    def test_hyphenated_words_and_titles_are_left_whole(self):
        doc = prompt_nlp.parse(["A mid-century robot reads The Book Of Sand beside a lamp."])[0]
        texts = [c.span.text for c in prompt_nlp._phrases(doc)]
        self.assertNotIn("century robot", texts)
        self.assertFalse([t for t in texts if "Book" in t or "Sand" in t], texts)

    def test_a_frame_change_alone_is_not_new(self):
        cp = corpus()
        reframed = PROMPTS[0].replace("in a soft watercolor style", "in a bright watercolor style")
        self.assertFalse(cp.is_new(reframed))
        self.assertTrue(cp.is_new(PROMPTS[0].replace("A red fox", "A grey owl")))

    def test_seeded_search_is_reproducible(self):
        cp = corpus()
        runs = [prompt_nlp.search(cp, "swap", [0] * len(PROMPTS), random.Random(9), 3) for _ in range(2)]
        self.assertEqual(runs[0], runs[1])

    def test_prompts_from_one_family_are_never_paired(self):
        twins = [PROMPTS[0], PROMPTS[0].replace("at dawn", "at dusk")]
        self.assertEqual(prompt_nlp.search(corpus(twins), "swap", [0, 0], random.Random(1), 3), [])


@unittest.skipUnless(HAVE_NLP, "spaCy and an English model are not installed")
class DreamStyleTests(unittest.TestCase):
    def test_plural(self):
        for word, plural in (("robot", "robots"), ("cactus", "cacti"), ("box", "boxes"), ("city", "cities"),
                             ("toy", "toys"), ("wolf", "wolves"), ("Fireman", "Firemen"), ("human", "humans"),
                             ("church", "churches"), ("sheep", "sheep")):
            self.assertEqual(prompt_nlp._plural(word), plural)

    def test_metamorphosis_shows_the_subject_turning_into_the_other_prompts_thing(self):
        cp = corpus(PROMPTS[:2])
        draft = prompt_nlp.metamorph(cp, 0, 1, random.Random(1))
        self.assertRegex(draft, r"^A red fox, [a-z ]+ into a grey owl, sleeps under an old oak tree")

    def test_an_aside_follows_the_weight_of_its_phrase(self):
        cp = corpus([PROMPTS[4], PROMPTS[0]])
        draft = prompt_nlp.metamorph(cp, 0, 1, random.Random(1))
        self.assertTrue(draft.startswith("An elderly sailor (extremely detailed:1.4), "), draft)
        self.assertRegex(draft, r"into a red fox, paints")

    def test_chimera_fuses_two_things_into_a_hybrid(self):
        cp = corpus([PROMPTS[2], PROMPTS[1]])
        drafts = [prompt_nlp.chimera(cp, 0, 1, random.Random(seed)) for seed in range(6)]
        for draft in filter(None, drafts):
            hybrid = re.search(r"(\w+)-(\w+) hybrids?\b", draft)
            self.assertTrue(hybrid, draft)
            self.assertTrue({"owl", "harbor", "boat", "mast"} & set(hybrid.groups()), draft)
        self.assertIn("Two tiny robot-owl hybrids repair", " ".join(filter(None, drafts)) + " ".join(
            filter(None, [prompt_nlp.chimera(cp, 0, 1, random.Random(s)) for s in range(6, 40)])))

    def test_fractal_builds_the_subject_from_tiny_copies(self):
        cp = corpus([PROMPTS[0], PROMPTS[3]])
        draft = prompt_nlp.fractal(cp, 0, 1, random.Random(2))
        self.assertRegex(draft, r"^A red fox, [a-z ]+ (sleepy dragons|piles|golden teacups|mossy caves), sleeps")

    def test_portal_opens_onto_the_other_prompts_thing_with_its_details(self):
        cp = corpus([PROMPTS[0], PROMPTS[1]])
        drafts = [prompt_nlp.portal(cp, 0, 1, random.Random(seed)) for seed in range(30)]
        self.assertTrue(any("quiet harbor full of fishing boats" in d for d in drafts if d), drafts)
        for draft in filter(None, drafts):
            self.assertTrue(draft.startswith("A red fox sleeps "), draft)   # the subject stays; a place opens

    def test_portal_carries_a_participle_with_its_ending(self):
        doc = prompt_nlp.parse(["A cathedral made of ice melting into a lake, no reflections."])[0]
        ice = next(c for c in prompt_nlp._phrases(doc) if c.span.text.startswith("ice"))
        self.assertEqual(prompt_nlp._with_tail(ice), "ice melting into a lake")

    def test_kaleidoscope_draws_on_several_prompts(self):
        cp = corpus()
        for draft, (a, _) in prompt_nlp.search(cp, "kaleidoscope", [0] * len(PROMPTS), random.Random(3), 4):
            donors = {i for i, ideas in enumerate(cp.ideas)
                      if PROMPTS[i] != a and any(c.span.text not in a and c.span.text in draft for c in ideas)}
            self.assertGreaterEqual(len(donors), min(2, len(cp.ideas[PROMPTS.index(a)]) - 1), draft)
            subjects = [c.span.text for c in cp.ideas[PROMPTS.index(a)] if c.role == "subj"]
            self.assertTrue(not subjects or subjects[0] in draft, draft)   # the subject stays

    def test_fever_dream_stacks_styles(self):
        cp = corpus()
        drafts = prompt_nlp.search(cp, "fever", [0] * len(PROMPTS), random.Random(6), 6)
        self.assertTrue(drafts)
        for draft, (a, _) in drafts:
            self.assertNotIn(draft, PROMPTS)
            self.assertGreater(len(set(draft.split()) ^ set(a.split())), 2, draft)

    def test_every_style_has_a_menu_entry(self):
        ui = (Path(__file__).resolve().parent.parent / "ui_core.js").read_text()
        for style in prompt_nlp.STYLES:
            self.assertRegex(ui, rf"\n  {style}: \(\) => \({{label: t\(", style)


@unittest.skipUnless(HAVE_NLP, "spaCy and an English model are not installed")
class EmojiAndLineBreakTests(unittest.TestCase):
    EMOJI_PROMPTS = [
        f"A red fox 🦊 sleeps under an old oak tree 🌳 beside a frozen river at dawn, {FRAME}",
        f"A grey owl 🦉 watches a quiet harbor full of fishing boats from a broken mast, {FRAME}",
        f"A 👩🏽‍🚀 astronaut waters a glowing cactus under 🇯🇵 flags in a desert of broken mirrors, {FRAME}",
    ]

    def test_each_emoji_is_one_token(self):
        doc = prompt_nlp.parse(["A 👩🏽‍🚀 astronaut under 🇯🇵 flags ❤️ and #️⃣ signs"])[0]
        self.assertTrue({"👩🏽‍🚀", "🇯🇵", "❤️", "#️⃣"} <= {t.text for t in doc})

    def test_emoji_after_a_phrase_travel_with_it_and_are_never_split(self):
        cp = corpus(self.EMOJI_PROMPTS)
        self.assertIn("a red fox 🦊", {c.span.text.lower() for c in cp.ideas[0]})
        self.assertEqual(next(c for c in cp.ideas[0] if c.key == "red fox").root.text, "fox")
        for style in ("swap", "crossover", "metamorph", "fractal", "kaleidoscope", "fever"):
            for draft, (a, b) in prompt_nlp.search(cp, style, [0, 0, 0], random.Random(3), 4):
                for whole in ("👩🏽‍🚀", "🇯🇵"):
                    self.assertEqual(draft.count(whole[0]), draft.count(whole), (style, draft))
                if "fox" in draft and "fox" not in a:
                    self.assertIn("fox 🦊", draft)   # a carried fox brings its emoji
        swapped = prompt_nlp.swap(cp, 1, 0, random.Random(1))
        self.assertTrue(swapped.startswith("A red fox 🦊 watches a quiet harbor"), swapped)
        self.assertNotIn("🦉", swapped)              # the replaced owl takes its emoji with it

    def test_articles_and_capitals_look_past_emoji(self):
        self.assertEqual(prompt_nlp._article("🦉 owl"), "an")
        self.assertEqual(prompt_nlp._recase("🦊 red fox", True), "🦊 Red fox")

    def test_a_line_break_ends_a_phrase(self):
        text = prompt_remix.tidy("Subject: a lighthouse keeper on a stormy pier\nStyle: soft watercolor, warm light")
        phrases = [c.span.text for c in prompt_nlp._phrases(prompt_nlp.parse([text])[0])]
        self.assertIn("a stormy pier", phrases)
        self.assertFalse([p for p in phrases if p in ("Subject", "Style")], phrases)   # labels are not ideas

    def test_wrapped_lines_read_as_one_sentence(self):
        text = prompt_remix.tidy("A red fox sleeping\nunder an old oak tree beside\na frozen river")
        phrases = {c.span.text for c in prompt_nlp._phrases(prompt_nlp.parse([text])[0])}
        self.assertTrue({"A red fox", "an old oak tree", "a frozen river"} <= phrases, phrases)

    def test_drafts_keep_line_breaks_and_have_no_length_cap(self):
        long_tail = ", ".join(f"detail number {n} in warm light" for n in range(200))
        sources = [PROMPTS[0].replace(", in a soft", f", {long_tail}.\nIn a soft"), *PROMPTS[1:3]]
        self.assertGreater(len(sources[0]), 5000)
        drafts = prompt_nlp.search(corpus(sources), "swap", [0, 0, 0], random.Random(1), 3, anchor=0)
        self.assertTrue(drafts)
        for draft, _ in drafts:
            self.assertIn("in warm light.\nIn a soft watercolor style", draft)
            self.assertGreater(len(draft), 5000)


@unittest.skipUnless(HAVE_NLP, "spaCy and an English model are not installed")
class ParseCacheTests(unittest.TestCase):
    def test_parsing_other_texts_past_the_limit_keeps_the_retained_sources(self):
        saved = dict(prompt_nlp._retained)
        self.addCleanup(lambda: (prompt_nlp._retained.clear(), prompt_nlp._retained.update(saved)))
        image, video = PROMPTS[:3], [f"Video {n}: a slow pan across a quiet valley full of fog" for n in range(4)]
        anchor = ["A patient tortoise carries a tiny lighthouse across a field of glowing mushrooms"]
        with patch.object(prompt_nlp, "_DOC_CACHE", 2):
            prompt_nlp.retain("image", image)
            prompt_nlp.parse(image)
            prompt_nlp.parse(video)   # past the limit: only texts outside the retained set are evicted
            self.assertTrue(all(t in prompt_nlp._docs for t in image + video))
            prompt_nlp.parse(anchor)
            self.assertTrue(all(t in prompt_nlp._docs for t in image + anchor))
            self.assertFalse(any(t in prompt_nlp._docs for t in video))


@unittest.skipUnless(HAVE_NLP, "spaCy and an English model are not installed")
class ServerRemixStyleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.file = Path(self.tmp.name) / "prompts.json"
        for name, value in (("PROMPTS", self.file), ("PROMPT_SUCCESSES", {}), ("_recent_remixes", {}),
                            ("REMIX_REJECTIONS", Path(self.tmp.name) / "remix_rejections.json"),
                            ("CONFIG", Path(self.tmp.name) / "config.json"),
                            ("PROMPT_KEY", Path(self.tmp.name) / "prompts.key")):
            p = patch.object(server, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.file.write_text(json.dumps([{"id": str(i), "kind": "image", "model": "m", "text": t}
                                         for i, t in enumerate(PROMPTS)]))

    def test_every_offered_style_remixes_and_reports_its_style(self):
        for style in server.remix_styles():
            if style == "splice":
                continue   # these prompts share wording only in their frame; Splice has its own tests
            draft, used, anchored = server.remix_draft("image", random.Random(1), style)
            self.assertFalse(anchored)
            self.assertNotIn(draft, PROMPTS)
            self.assertEqual(used, style) if style != "surprise" else self.assertIn(used, server.remix_styles())

    def test_live_remix_does_not_repeat_recent_drafts(self):
        drafts = [server.remix_draft("image", style="swap")[0] for _ in range(4)]
        self.assertEqual(len(set(drafts)), 4)

    def test_rejected_ideas_are_not_suggested_again(self):
        draft = server.remix_prompt("image", random.Random(2), "swap")
        server.reject_remix("image", draft)
        cp = corpus()
        rejected = cp.idea_set(prompt_nlp.parse([draft])[0])
        for seed in range(15):
            again = server.remix_prompt("image", random.Random(seed), "swap")
            self.assertFalse(cp.idea_set(prompt_nlp.parse([again])[0]) <= rejected)

    def test_prompt_in_the_box_is_one_of_the_two_prompts(self):
        box = "A patient tortoise carries a tiny lighthouse across a field of glowing mushrooms at dusk, " + FRAME
        for style in [s for s in server.remix_styles() if s != "splice"]:
            for seed in range(3):
                draft, used, anchored = server.remix_draft("image", random.Random(seed), style, anchor=box)
                self.assertTrue(anchored)
                self.assertNotIn(draft, PROMPTS + [box])
                self.assertTrue({"tortoise", "lighthouse", "mushrooms"} & set(draft.replace(",", " ").split()),
                                (used, draft))
        self.assertEqual(json.loads(self.file.read_text())[-1]["text"], PROMPTS[-1])   # the box is not saved

    def test_box_prompt_keeps_its_reference_image_tags_and_short_text_is_ignored(self):
        box = "A patient tortoise like @image 1 carries a tiny lighthouse across a field of glowing mushrooms, " + FRAME
        draft, _, anchored = server.remix_draft("image", random.Random(3), "swap", anchor=box)
        self.assertTrue(anchored)
        self.assertIn("@image 1", draft)
        draft, _, anchored = server.remix_draft("image", random.Random(3), "swap", anchor="a tortoise at dusk")
        self.assertFalse(anchored)

    def test_box_prompt_made_of_shared_wording_still_remixes(self):
        box = "Warm practical lighting meets a soft watercolor style, " + FRAME
        self.assertEqual(corpus(PROMPTS + [box], counted=len(PROMPTS)).ideas[-1], [])   # nothing in it is an idea by itself
        for style in ("swap", "crossover", "mutate"):
            draft, _, anchored = server.remix_draft("image", random.Random(1), style, anchor=box)
            self.assertTrue(anchored)
            self.assertNotEqual(" ".join(draft.split()), " ".join(box.split()))
            self.assertTrue(draft.endswith("no text, no words."), draft)

    def test_box_prompt_with_one_idea_still_remixes(self):
        # A Cast swap of a one-idea prompt holds only the borrowed idea; the next remix of it must still work.
        box = "A patient tortoise meets warm practical lighting and a soft watercolor style, " + FRAME
        self.assertEqual(len(corpus(PROMPTS + [box], counted=len(PROMPTS)).ideas[-1]), 1)
        for seed in range(3):
            draft, _, anchored = server.remix_draft("image", random.Random(seed), "swap", anchor=box)
            self.assertTrue(anchored)
            self.assertNotIn("tortoise", draft)
            self.assertTrue(draft.endswith("no text, no words."), draft)

    def test_chained_remix_from_a_remix(self):
        draft = PROMPTS[0]
        for seed in range(4):   # each remix of the box becomes the next box
            draft, _, anchored = server.remix_draft("image", random.Random(seed), "swap", anchor=draft)
            self.assertTrue(anchored)
        self.assertNotIn(draft, PROMPTS)

    def test_styles_without_spacy(self):
        with patch.object(prompt_nlp, "styles", return_value=[]):
            self.assertEqual(server.remix_styles(), ["splice"])
            with self.assertRaisesRegex(ValueError, "spaCy"):
                server.remix_draft("image", random.Random(1), "swap")
        with self.assertRaisesRegex(ValueError, "Unknown"):
            server.remix_draft("image", random.Random(1), "shuffle")

    def test_surprise_is_offered_with_the_language_styles(self):
        styles = server.remix_styles()
        self.assertEqual(styles[0], "splice")
        self.assertEqual(styles[-1], "surprise")
        self.assertEqual("kindred" in styles, prompt_nlp._has_vectors(prompt_nlp.model_name()))


@unittest.skipUnless(HAVE_NLP and VECTOR_MODEL, "no English model with word vectors is installed")
class KindredTests(unittest.TestCase):
    def test_kindred_replaces_things_with_related_things_from_other_prompts(self):
        code = ("import json, random, sys, prompt_nlp, prompt_remix\n"
                "src = json.loads(sys.argv[1])\n"
                "fam = prompt_remix.prompt_families([prompt_remix.prompt_words(s) for s in src])\n"
                "cp = prompt_nlp.corpus(src, fam)\n"
                "print(json.dumps([prompt_nlp.styles(), prompt_nlp.search(cp, 'kindred', [0] * len(src),"
                " random.Random(5), 4)]))\n")
        out = subprocess.check_output([sys.executable, "-c", code, json.dumps(PROMPTS)], text=True,
                                      cwd=Path(__file__).resolve().parent.parent,
                                      env={**os.environ, "MONDOCRAFT_SPACY_MODEL": VECTOR_MODEL})
        styles, drafts = json.loads(out)
        self.assertIn("kindred", styles)
        self.assertTrue(drafts)
        vocabulary = {w.strip(",.()").lower() for p in PROMPTS for w in p.split()}
        for draft, (a, b) in drafts:
            self.assertNotEqual(draft, a)
            self.assertTrue(draft.endswith("no text, no words."))
            new_words = {w.strip(",.()").lower() for w in draft.split()} - {w.strip(",.()").lower() for w in a.split()}
            self.assertTrue(new_words and new_words <= vocabulary, (draft, new_words))


if __name__ == "__main__":
    unittest.main()
