"""Local prompt remix tests. No API calls or media generation."""
import json
import os
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import prompt_remix
import server


class PromptTextTests(unittest.TestCase):
    def test_tidy_joins_wrapped_lines_and_keeps_line_breaks_that_end_a_thought(self):
        self.assertEqual(prompt_remix.tidy("A red fox sleeping\n  under an old   oak,\n\nin the style of\nWes Anderson\n"
                                           "Style: watercolor\nNo text.  "),
                         "A red fox sleeping under an old oak, in the style of Wes Anderson\nStyle: watercolor\nNo text.")
        self.assertEqual(prompt_remix.tidy("A stormy pier\nStyle: soft"), "A stormy pier\nStyle: soft")
        self.assertEqual(prompt_remix.tidy("Elements:\n- a snail\n- a bay"), "Elements:\n- a snail\n- a bay")
        self.assertEqual(prompt_remix.tidy("a fox 🦊\nsleeps"), "a fox 🦊 sleeps")
        self.assertEqual(prompt_remix.tidy(" one  line "), "one line")

    def test_each_emoji_is_one_unit(self):
        text = "A 👩🏽‍🚀 astronaut, cactus🌵 under 🇯🇵 flags ❤️ 🔥🔥 #️⃣ 🏴󠁧󠁢󠁥󠁮󠁧󠁿 → ok"
        self.assertEqual(prompt_remix.EMOJI.findall(text),
                         ["👩🏽‍🚀", "🌵", "🇯🇵", "❤️", "🔥", "🔥", "#️⃣", "🏴󠁧󠁢󠁥󠁮󠁧󠁿"])

    def test_emoji_count_as_words(self):
        self.assertEqual(prompt_remix.prompt_words("a fox🦊, and 🔥🔥 👩🏽‍🚀!"), ["a", "fox🦊", "and", "🔥🔥", "👩🏽‍🚀"])
        fox, owl = (prompt_remix.prompt_words(f"A tiny {e} sleeps under an old oak tree beside a frozen river at dawn")
                    for e in ("🦊", "🦉"))
        self.assertNotEqual(fox, owl)

    def test_splice_keeps_line_breaks_and_whole_prompts(self):
        sources = ["A red fox sleeps under an old oak tree beside a frozen river at dawn\nSoft watercolor style, no text",
                   "A grey owl 🦉 watches quietly beside a frozen river at dawn\nBright neon colors everywhere, no words"]
        found = prompt_remix.search(sources, [0, 0], [(0, 1)], {(0, 1): {(0, 1)}}, random.Random(1), 3)
        self.assertTrue(found)
        for draft, _ in found:
            self.assertEqual(draft.count("\n"), 1, draft)   # the line break stays, between the two lines it ended
            self.assertRegex(draft, r"dawn\n(Soft|Bright)")


def full_families(words):
    """The near-copy grouping recomputed from scratch, as sets of indices."""
    parent = list(range(len(words)))
    feats = [prompt_remix.prompt_features(w) for w in words]
    keys = [" ".join(w) for w in words]

    def root(i):
        while parent[i] != i:
            i = parent[i]
        return i

    for i in range(len(words)):
        for j in range(i):
            a, b = (i, j) if keys[i] < keys[j] else (j, i)
            if keys[i] == keys[j] and words[i] or prompt_remix.near_features(feats[a], feats[b]):
                parent[root(i)] = root(j)
    return grouping([root(i) for i in range(len(words))])


def grouping(ids):
    groups = {}
    for i, fam in enumerate(ids):
        groups.setdefault(fam, set()).add(i)
    return sorted(sorted(g) for g in groups.values())


class FamilyCacheTests(unittest.TestCase):
    A = "a red fox sleeps under an old oak tree beside a frozen river at dawn"
    TAIL = "while seven paper kites circle high above a quiet stone harbor town"
    OTHERS = ["two tiny robots repair a brass telescope on a crowded rooftop garden at night",
              "a sleepy dragon guards a pile of golden teacups inside a mossy cave by the sea",
              "two tiny robots repair a brass telescope on a crowded rooftop garden at midnight",
              "an elderly sailor paints a striped lighthouse on a windy cliff under heavy rain"]

    def setUp(self):
        for store in (prompt_remix._features, prompt_remix._links, prompt_remix._families_cache,
                      prompt_remix._retained_texts):
            saved = dict(store)
            store.clear()
            self.addCleanup(lambda s=store, v=saved: (s.clear(), s.update(v)))
        calls = [0]
        real = prompt_remix.near_features

        def counted(a, b):
            calls[0] += 1
            return real(a, b)

        self.calls = calls
        p = patch.object(prompt_remix, "near_features", counted)
        p.start()
        self.addCleanup(p.stop)

    def check(self, texts):
        words = [prompt_remix.prompt_words(t) for t in texts]
        ids = prompt_remix.prompt_families(words)
        self.assertEqual(grouping(ids), full_families(words))
        self.assertEqual(ids, [min(i for i, f in enumerate(ids) if f == fam) for fam in ids])   # first member's index
        return ids

    def test_incremental_families_equal_a_full_recompute(self):
        bridge = f"{self.A} {self.TAIL}"   # contains A and TAIL, which are not near copies of each other
        texts = [self.A, *self.OTHERS, bridge, self.TAIL]
        ids = self.check(texts)
        self.assertEqual(ids[0], ids[5])
        self.assertEqual(ids[0], ids[6])
        self.assertEqual(ids[1], ids[3])
        self.check(texts[::-1])                               # reorder
        self.check(texts + ["a brass diving bell rests on a sunlit desert dune painted in gouache today"])   # add
        self.check(texts + [self.A + " and"])                 # an anchor joining a family
        split = self.check([t for t in texts if t != bridge])   # removing the bridge splits its family
        self.assertNotEqual(split[0], split[-1])
        self.check(texts[:3])
        self.check(texts + [self.A, "", ""])                  # duplicates; empty texts stay apart
        self.assertEqual(len(prompt_remix._features), len(set(texts)) + 3)   # each text compared once

    def test_a_reorder_or_bump_compares_nothing_and_an_addition_compares_once_per_text(self):
        texts = [self.A, *self.OTHERS, self.TAIL]
        words = [prompt_remix.prompt_words(t) for t in texts]
        prompt_remix.prompt_families(words)
        self.calls[0] = 0
        prompt_remix.prompt_families(words[::-1])
        prompt_remix.prompt_families(words[1:] + words[:1])   # the first prompt used again
        self.assertEqual(self.calls[0], 0)
        prompt_remix.prompt_families(words + [prompt_remix.prompt_words("a quiet new prompt about green glass "
                                                                        "bottles floating over a meadow at noon")])
        self.assertLessEqual(self.calls[0], len(texts))


class PromptRemixTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.file = Path(self.tmp.name) / "prompts.json"
        self.patch = patch.object(server, "PROMPTS", self.file)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        successes = patch.object(server, "PROMPT_SUCCESSES", {})
        successes.start()
        self.addCleanup(successes.stop)
        recent = patch.object(server, "_recent_remixes", {})
        recent.start()
        self.addCleanup(recent.stop)
        rejects = patch.object(server, "REMIX_REJECTIONS", Path(self.tmp.name) / "remix_rejections.json")
        rejects.start()
        self.addCleanup(rejects.stop)
        for name, path in (("CONFIG", "config.json"), ("PROMPT_KEY", "prompts.key")):  # never the real settings
            p = patch.object(server, name, Path(self.tmp.name) / path)
            p.start()
            self.addCleanup(p.stop)

    def save(self, *items):
        self.file.write_text(json.dumps([{"id": str(i), "kind": kind, "model": "gpt2", "text": text}
                                         for i, (kind, text) in enumerate(items)]))

    def test_remix_is_new_and_does_not_change_saved_prompts(self):
        first = "Paint a moonlit harbor with silver boats and quiet windows, in a soft watercolor style, under a clear winter sky."
        second = "At sunrise, sketch an old fishing village with golden roofs and narrow lanes, in a soft watercolor style, beside tall summer trees."
        self.save(("image", first), ("image", second))
        before = self.file.read_bytes()
        draft = server.remix_prompt("image", random.Random(5))
        self.assertNotIn(draft, (first, second))
        self.assertTrue(("silver" in draft and "summer" in draft) or ("golden" in draft and "winter" in draft))
        self.assertFalse(any(server._near_prompt(server._prompt_words(draft), server._prompt_words(source))
                             for source in (first, second)))
        self.assertEqual(self.file.read_bytes(), before)

    def test_rejected_remix_and_its_near_copies_are_not_suggested_again(self):
        first = "Paint a moonlit harbor with silver boats and quiet windows, in a soft watercolor style, under a clear winter sky."
        second = "At sunrise, sketch an old fishing village with golden roofs and narrow lanes, in a soft watercolor style, beside tall summer trees."
        third = "Draw a busy mountain market with red lanterns and wooden stalls, in a soft watercolor style, beneath heavy autumn clouds."
        self.save(("image", first), ("image", second), ("image", third))
        drafts = {server.remix_prompt("image", random.Random(n)) for n in range(30)}
        self.assertGreater(len(drafts), 1)
        rejected = sorted(drafts)[0]
        server.reject_remix("image", rejected + " ")
        server.reject_remix("image", rejected)   # rejecting twice keeps one entry
        self.assertEqual(server._rejected_remixes("image"), [rejected])
        self.assertEqual(server._rejected_remixes("video"), [])
        for n in range(30):
            draft = server.remix_prompt("image", random.Random(n))
            self.assertFalse(server._near_prompt(server._prompt_words(draft), server._prompt_words(rejected)))
        for draft in drafts:
            server.reject_remix("image", draft)
        with self.assertRaisesRegex(ValueError, "distinct remix"):
            for n in range(30):
                server.remix_prompt("image", random.Random(n))
        with self.assertRaises(ValueError):
            server.reject_remix("audio", "x")

    def test_live_remix_prefers_families_and_openings_not_seen_lately(self):
        a1 = "a red fox sleeps under a tall oak tree in the quiet morning forest light with mist"
        a2 = "a red fox sleeps under a tall oak tree in the quiet morning forest light with fog"   # same family as a1
        b = "a grey owl watches from a tall oak tree in the quiet morning forest light at dawn"
        c = "a black cat naps beside a tall oak tree in the quiet morning forest light near ferns"
        sources = [a1, a2, b, c]
        recent = [("a red fox sleeps under a tall oak tree in the quiet morning forest light at dawn", (a1, b))]
        stale = ("a red fox sleeps under a tall oak tree in the quiet morning forest light near ferns", (a2, c))
        same_opening = ("a red fox sleeps under a different", (c, c))
        fresh = ("a black cat naps beside a tall oak tree in the quiet morning forest light at dawn", (c, c))
        self.assertEqual(server._freshest_remixes([stale, same_opening, fresh], sources, recent), [fresh])
        # With every family seen, the one seen longest ago wins.
        recent = [("x y z", (c, c)), ("p q r", (a1, a1))]
        self.assertEqual(server._freshest_remixes([("m n o", (a2, a2)), ("j k l", (c, c))], sources, recent),
                         [("j k l", (c, c))])

    def test_only_selected_kind_is_used(self):
        self.save(("image", "Paint a moonlit harbor with silver boats and quiet windows, in a soft watercolor style, under a clear winter sky."),
                  ("image", "At sunrise, sketch an old fishing village with golden roofs and narrow lanes, in a soft watercolor style, beside tall summer trees."),
                  ("video", "A camera travels over a quiet sea while stars shine above a distant city at night."))
        with self.assertRaisesRegex(ValueError, "two video prompts"):
            server.remix_prompt("video", random.Random(1))

    def test_unrelated_prompts_report_why_remix_is_unavailable(self):
        self.save(("image", "An orange lighthouse stands beside a cliff and points its beam across an empty ocean at dawn."),
                  ("image", "A small robot tends blue flowers inside a glass greenhouse during a long rainy afternoon."))
        with self.assertRaisesRegex(ValueError, "shared wording"):
            server.remix_prompt("image", random.Random(1))

    def test_near_duplicates_are_one_family(self):
        self.save(("image", "Paint a moonlit harbor with silver boats and quiet windows, in a soft watercolor style, under a clear winter sky."),
                  ("image", "Paint a moonlit harbor with silver boats and quiet windows, in a soft watercolor style, under a cold winter sky."))
        with self.assertRaisesRegex(ValueError, "different ideas"):
            server.remix_prompt("image", random.Random(1))

    def test_family_groups_chained_edits_in_any_order(self):
        base = "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split()
        middle = ["alpha", "beta", "gamma"] + base[3:]
        end = middle[:-3] + ["delta", "epsilon", "zeta"]
        for order in ((base, middle, end), (end, base, middle)):
            self.assertEqual(len(set(server._prompt_families(list(order)))), 1)

    def test_punctuation_case_added_clause_and_containment(self):
        a = server._prompt_words("A BLUE sky, over a quiet harbor with small silver boats at dawn.")
        b = server._prompt_words("a blue SKY over a quiet harbor with small silver boats at dawn")
        self.assertTrue(server._near_prompt(a, b))
        long = a + "and a red lighthouse with bright windows at the water's edge".split()
        self.assertTrue(server._near_prompt(a, long))

    def test_search_finds_the_only_viable_pair(self):
        first = "Paint a moonlit harbor with silver boats and quiet windows, in a soft watercolor style, under a clear winter sky."
        second = "At sunrise, sketch an old fishing village with golden roofs and narrow lanes, in a soft watercolor style, beside tall summer trees."
        filler = [("image", f"Subject{i} token{i} object{i} scene{i} color{i} place{i} time{i} shape{i} form{i} view{i} mood{i} detail{i}.")
                  for i in range(30)]
        self.save(*filler, ("image", first), ("image", second))
        draft = server.remix_prompt("image", random.Random(3))
        self.assertIn("watercolor style", draft)

    def test_successful_sources_get_priority_without_excluding_zero_hits(self):
        first = "Paint a moonlit harbor with silver boats and quiet windows, in a soft watercolor style, under a clear winter sky."
        second = "At sunrise, sketch an old fishing village with golden roofs and narrow lanes, in a soft watercolor style, beside tall summer trees."
        zero_hit = "At twilight, depict an old mountain village with blue roofs and winding paths, in a soft watercolor style, beneath high autumn clouds."
        self.save(("image", first), ("image", second), ("image", zero_hit))

        def zero_hit_drafts():
            count = 0
            for seed in range(100):
                draft = server.remix_prompt("image", random.Random(seed))
                count += "mountain" in draft or "autumn" in draft
            return count

        before = zero_hit_drafts()
        for text in (first, second):
            server.PROMPT_SUCCESSES[server._prompt_key("image", text)] = 1
        after = zero_hit_drafts()
        self.assertLess(after, before)
        self.assertGreater(after, 0)

    def test_seeded_remix_is_reproducible_and_varies(self):
        self.save(
            ("image", "Paint a moonlit harbor with silver boats and quiet windows, in a soft watercolor style, under a clear winter sky."),
            ("image", "At sunrise, sketch an old fishing village with golden roofs and narrow lanes, in a soft watercolor style, beside tall summer trees."),
            ("image", "At twilight, depict an old mountain village with blue roofs and winding paths, in a soft watercolor style, beneath high autumn clouds."),
            ("image", "Compose a view of a bustling desert market with red canopies and carved stone arches, in a soft watercolor style, framed by distant dunes."),
            ("image", "Illustrate a tranquil forest cabin with amber lamps and winding footpaths, in a soft watercolor style, beneath drifting spring clouds."),
        )
        drafts = [server.remix_prompt("image", random.Random(seed)) for seed in range(20)]
        self.assertGreaterEqual(len(set(drafts)), 4)
        self.assertEqual(drafts, [server.remix_prompt("image", random.Random(seed)) for seed in range(20)])

        code = ("import random, server, sys; from pathlib import Path; "
                "server.PROMPTS = Path(sys.argv[1]); print(server.remix_prompt('image', random.Random(7)))")
        outputs = [subprocess.check_output([sys.executable, "-c", code, str(self.file)], text=True,
                                           env={**os.environ, "PYTHONHASHSEED": seed})
                   for seed in ("1", "2")]
        self.assertEqual(outputs, [drafts[7] + "\n"] * 2)

    def test_splice_from_the_prompt_box_joins_it_with_a_saved_prompt(self):
        first = "Paint a moonlit harbor with silver boats and quiet windows, in a soft watercolor style, under a clear winter sky."
        second = "At sunrise, sketch an old fishing village with golden roofs and narrow lanes, in a soft watercolor style, beside tall summer trees."
        third = "Draw a busy mountain market with red lanterns and wooden stalls, in a soft watercolor style, beneath heavy autumn clouds."
        box = "Imagine a sleepy tortoise carrying a lantern through tall grass, in a soft watercolor style, beneath glowing night clouds."
        self.save(("image", first), ("image", second), ("image", third))
        for seed in range(10):
            draft, style, anchored = server.remix_draft("image", random.Random(seed), "splice", anchor=box)
            self.assertEqual((style, anchored), ("splice", True))
            self.assertTrue("tortoise" in draft or "glowing night" in draft, draft)
        with self.assertRaisesRegex(ValueError, "shares no wording"):
            server.remix_draft("image", random.Random(1), "splice",
                               anchor="A completely different sentence about nothing in common with anything saved here today.")

    def test_live_remix_does_not_repeat_recent_drafts(self):
        self.save(
            ("image", "Paint a moonlit harbor with silver boats and quiet windows, in a soft watercolor style, under a clear winter sky."),
            ("image", "At sunrise, sketch an old fishing village with golden roofs and narrow lanes, in a soft watercolor style, beside tall summer trees."),
            ("image", "At twilight, depict an old mountain village with blue roofs and winding paths, in a soft watercolor style, beneath high autumn clouds."),
            ("image", "Compose a view of a bustling desert market with red canopies and carved stone arches, in a soft watercolor style, framed by distant dunes."),
            ("image", "Illustrate a tranquil forest cabin with amber lamps and winding footpaths, in a soft watercolor style, beneath drifting spring clouds."),
        )
        drafts = [server.remix_prompt("image") for _ in range(4)]
        self.assertEqual(len(set(drafts)), 4)

    def test_live_remix_restarts_rotation_when_every_draft_was_used(self):
        self.save(
            ("image", "Paint a moonlit harbor with silver boats and quiet windows, in a soft watercolor style, under a clear winter sky."),
            ("image", "At sunrise, sketch an old fishing village with golden roofs and narrow lanes, in a soft watercolor style, beside tall summer trees."),
        )
        drafts = [server.remix_prompt("image") for _ in range(server._REMIX_MEMORY + 3)]
        self.assertTrue(all(drafts))


if __name__ == "__main__":
    unittest.main()
