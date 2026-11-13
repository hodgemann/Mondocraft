"""Prompt remix search: splice saved prompts from different families at shared wording.

Only text functions live here, so the worker processes that search in parallel load this module and nothing else
from the server. server.remix_prompt reads the saved prompts and keeps the recent-remix history.
"""
from __future__ import annotations

import difflib
import multiprocessing
import os
import random
import re
import threading
import time
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool

WORKERS = max(1, min(12, (os.cpu_count() or 1) - 1))
PER_WORKER = 2         # candidates each worker looks for on a live click
SEARCH_SECONDS = 3     # once any candidate exists, a live click stops collecting after this long


# "@image 1", "@ image 2", "@image3": the prompt names a reference image, so it does not stand on its own.
IMAGE_REF = re.compile(r"@\s*image\s*\d+", re.IGNORECASE)

# One emoji as people see it: a pictograph with its skin tone or presentation mark (❤️, 👍🏽), a flag (🇯🇵, or a
# tag sequence such as England's), a keycap (#️⃣), or several of these joined by zero-width joiners (👩🏽‍🚀).
_PICTOGRAPH = "[\U0001F000-\U0001F1E5\U0001F200-\U0001F3FA\U0001F400-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u2300-\u23FF]"
_EMOJI_ONE = (f"(?:{_PICTOGRAPH}(?:\uFE0F|[\U0001F3FB-\U0001F3FF])*[\U000E0020-\U000E007F]*"
              "|[\U0001F1E6-\U0001F1FF]{2}|[0-9#*]\uFE0F?\u20E3)")
EMOJI = re.compile(f"{_EMOJI_ONE}(?:\u200D{_EMOJI_ONE})*")


def _word(token: str) -> str:
    """A token's letters, digits and emoji, without other punctuation: "fox🦊," → "fox🦊"."""
    out, pos = [], 0
    for m in EMOJI.finditer(token):
        out += [re.sub(r"\W+", "", token[pos:m.start()]), m.group()]
        pos = m.end()
    return "".join(out + [re.sub(r"\W+", "", token[pos:])])


# A line that ends on one of these words goes on in the next line ("in the style of" / "Wes Anderson").
_GOES_ON = frozenset("a an the of and or nor but with without in on at to for from by into onto under over through "
                     "between as that which who whose while where when is are was were be been has have had her his "
                     "their its our my your this these those".split())


def tidy(text: str) -> str:
    """A prompt as the remix reads it: spaces within each line collapsed and blank lines dropped. A line that ends
    mid-phrase joins the next line with a space, so a wrapped sentence reads as one: it ends with a comma, a dash or
    an opening bracket, ends on a word such as "of" or "the", or the next line starts in lowercase. Any other line
    break stays, and the remix reads it as the end of a sentence ("…a stormy pier" / "Style: watercolor")."""
    out = []
    for line in filter(None, (" ".join(line.split()) for line in text.splitlines())):
        if out and _goes_on(out[-1], line):
            out[-1] += " " + line
        else:
            out.append(line)
    return "\n".join(out)


def _goes_on(line: str, following: str) -> bool:
    if line[-1] in ".!?;:…":
        return False
    if line[-1] in ",(&+/-–—":
        return True
    return following[0].islower() or line.rsplit(None, 1)[-1].lower() in _GOES_ON


def names_reference_image(text: str) -> bool:
    return bool(IMAGE_REF.search(text))


def prompt_words(text: str) -> list[str]:
    return [word for token in text.split() if (word := _word(token).casefold())]


def prompt_features(words: list[str]) -> tuple[list[str], Counter, set[tuple[str, ...]]]:
    return words, Counter(words), set(zip(words, words[1:], words[2:]))


def near_features(a, b) -> bool:
    """Detect near copies, reordered clauses, and text contained in a longer prompt."""
    aw, ac, ag = a
    bw, bc, bg = b
    if not aw or not bw:
        return False
    if ag and bg:
        shared = len(ag & bg)
        if shared and (shared / min(len(ag), len(bg)) >= .9 or shared / len(ag | bg) >= .75):
            return True
    if 2 * min(len(aw), len(bw)) / (len(aw) + len(bw)) < .8:
        return False
    overlap = sum(min(count, bc[word]) for word, count in ac.items())
    if 2 * overlap / (len(aw) + len(bw)) < .8:
        return False
    return difflib.SequenceMatcher(None, aw, bw, autojunk=False).ratio() >= .8


def near_prompt(a: list[str], b: list[str]) -> bool:
    return near_features(prompt_features(a), prompt_features(b))


# Near-copy links, kept across calls so a changed prompt set costs only its new texts' comparisons. Every pair of
# texts in _features has been compared, and _links holds each text's near copies among them. Texts are word strings
# (" ".join(words)); a text with no words is a near copy of nothing, not even itself.
_family_lock = threading.Lock()
_features: dict[str, tuple] = {}
_links: dict[str, set[str]] = {}
_retained_texts: dict[str, frozenset[str]] = {}
_FAMILY_SPARE = 500        # texts outside every retained set and the current call that stay compared before pruning
_families_cache: dict[tuple[str, ...], list[int]] = {}


def retain_families(kind: str, words: list[list[str]]) -> None:
    """Keep these texts' comparisons (a kind's saved prompts) when other texts are pruned."""
    with _family_lock:
        _retained_texts[kind] = frozenset(" ".join(w) for w in words)


def _compare_new(texts: dict[str, list[str]]) -> None:
    """Compare each text not yet known with every known text and with each other, recording near copies."""
    new = [t for t in texts if t not in _features]
    for text in new:
        f = prompt_features(texts[text])
        links = set()
        if f[0]:
            for other, g in _features.items():
                # in text order, so a pair's answer never depends on which of the two arrived first
                if g[0] and (near_features(f, g) if text < other else near_features(g, f)):
                    links.add(other)
                    _links[other].add(text)
        _features[text], _links[text] = f, links


def _prune(keep: set[str]) -> None:
    spare = [t for t in _features if t not in keep]
    if len(spare) > _FAMILY_SPARE:
        gone = set(spare)
        for t in spare:
            del _features[t]
            del _links[t]
        for links in _links.values():
            links -= gone


def prompt_families(words: list[list[str]]) -> list[int]:
    """Connected near-copy groups. A family's id is the index of its first member in this list, so the ids depend
    only on the list, and the groups only on the set of texts. Each text is compared with the others once; later
    calls compare only texts they add."""
    keys = [" ".join(w) for w in words]
    key = tuple(keys)
    with _family_lock:
        if key in _families_cache:
            return list(_families_cache[key])
        _compare_new(dict(zip(keys, words)))
        _prune(set(keys).union(*_retained_texts.values()))
        first: dict[str, int] = {}
        for i, text in enumerate(keys):
            first.setdefault(text, i)
        parent = list(range(len(keys)))

        def root(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        for i, text in enumerate(keys):
            if not _features[text][0]:
                continue    # no words: its own family, like each of its duplicates
            ri = root(i)
            for j in [first[text]] + [first[o] for o in _links[text] if o in first]:
                rj = root(j)
                if ri != rj:
                    ri, rj = min(ri, rj), max(ri, rj)
                    parent[rj] = ri
        result = [root(i) for i in range(len(keys))]
        if len(_families_cache) >= 8:
            _families_cache.pop(next(iter(_families_cache)))
        _families_cache[key] = result
        return list(result)


def weighted_order(items, weight, rng):
    """Random order with positive weights; every item remains eligible."""
    return sorted(items, key=lambda item: rng.random() ** (1 / weight(item)), reverse=True)


def search(sources, hits, groups, pairs, rng, want, exclude=(), seconds=None, stop=None, avoid=()):
    """Walk family groups in the given order and return up to `want` (draft, (left source, right source)) splices
    that are distinct from every saved prompt and every `avoid` text (rejected drafts). `rng` is a random.Random or an integer seed. The search ends early
    `seconds` after it starts if it has a candidate, or as soon as `stop()` is true."""
    rng = rng if isinstance(rng, random.Random) else random.Random(rng)
    start = time.monotonic()
    raw = [re.findall(r"\S+|\n", s) for s in sources]   # line breaks stay tokens, so a splice keeps them
    words = [prompt_words(s) for s in sources]
    features = [prompt_features(w) for w in words] + [prompt_features(prompt_words(t)) for t in avoid]
    # A recorded success triples a source's weight. Zero-hit sources still participate.
    source_weight = lambda i: 3 if hits[i] > 0 else 1
    exclude = set(exclude)
    candidates = []
    for group in groups:
        members = weighted_order(sorted(pairs[group]), lambda pair: source_weight(pair[0]) * source_weight(pair[1]), rng)
        for i, j in members:
            if stop and stop():
                return candidates
            found = False
            for left, right in ((i, j), (j, i)) if rng.randrange(2) else ((j, i), (i, j)):
                a, b = words[left], words[right]
                # Map normalized word positions back to the original tokens for the output.
                a_pos = [n for n, token in enumerate(raw[left]) if _word(token)]
                b_pos = [n for n, token in enumerate(raw[right]) if _word(token)]
                cuts = []
                for block in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
                    if block.size < 4:
                        continue
                    for offset in range(1, block.size):
                        ia, ib = block.a + offset, block.b + offset
                        prefix, suffix = raw[left][:a_pos[ia - 1] + 1], raw[right][b_pos[ib - 1] + 1:]
                        draft = tidy(" ".join(prefix + suffix))
                        if min(len(prefix), len(suffix)) >= .3 * (len(prefix) + len(suffix)):
                            cuts.append(draft)
                rng.shuffle(cuts)
                for draft in cuts:
                    candidate = prompt_features(prompt_words(draft))
                    if draft not in exclude and not any(near_features(candidate, source) for source in features):
                        candidates.append((draft, (sources[left], sources[right])))
                        exclude.add(draft)
                        found = True
                        break
                if found:
                    break
            # Draw from several different pairs instead of always taking the first viable splice.
            if len(candidates) >= want or (candidates and seconds and time.monotonic() - start > seconds):
                return candidates
    return candidates


def plan(sources: list[str], hits: list[int], kind: str):
    """Group every cross-family pair of eligible prompts that share four words in a row."""
    words = [prompt_words(s) for s in sources]
    eligible = [i for i, w in enumerate(words) if len(w) >= 12]
    if len(eligible) < 2:
        raise ValueError(f"Save at least two {kind} prompts with 12 words each to remix them.")
    families = prompt_families(words)
    if len({families[i] for i in eligible}) < 2:
        raise ValueError(f"Save {kind} prompts with different ideas to remix them.")
    anchors: dict[tuple[str, ...], list[int]] = {}
    for i in eligible:
        for gram in set(zip(words[i], words[i][1:], words[i][2:], words[i][3:])):
            anchors.setdefault(gram, []).append(i)
    pairs: dict[tuple[int, int], set[tuple[int, int]]] = {}
    for indices in anchors.values():
        for pos, i in enumerate(indices):
            for j in indices[:pos]:
                if families[i] != families[j]:
                    group = tuple(sorted((families[i], families[j])))
                    pairs.setdefault(group, set()).add((i, j))
    source_weight = lambda i: 3 if hits[i] > 0 else 1
    group_weight = lambda group: max(source_weight(i) * source_weight(j) for i, j in pairs[group])
    return pairs, group_weight


_pool: ProcessPoolExecutor | None = None
_pool_lock = threading.Lock()
_current = None   # shared call number; workers stop when it moves past the call they are working for
_worker_current = None


def _worker_init(current) -> None:
    global _worker_current
    _worker_current = current


def _worker_search(call, *args):
    *args, seconds, avoid = args
    return search(*args, seconds, stop=lambda: _worker_current.value != call, avoid=avoid)


def _get_pool() -> ProcessPoolExecutor:
    global _pool, _current
    with _pool_lock:
        if _pool is None:
            # spawn: the server is multithreaded, and forking a threaded process is unsafe.
            ctx = multiprocessing.get_context("spawn")
            _current = ctx.Value("q", 0)
            _pool = ProcessPoolExecutor(max_workers=WORKERS, mp_context=ctx,
                                        initializer=_worker_init, initargs=(_current,))
        return _pool


def _reset_pool() -> None:
    global _pool
    with _pool_lock:
        if _pool is not None:
            _pool.shutdown(wait=False, cancel_futures=True)
        _pool = None


def parallel_search(sources, hits, ordered_groups, pairs, exclude, avoid=()):
    """Deal the shuffled family groups across worker processes and pool what they find.
    Falls back to searching in this process if the workers cannot start."""
    seeds = random.SystemRandom()
    serial = lambda: search(sources, hits, ordered_groups, pairs, seeds.randrange(2 ** 63),
                            PER_WORKER * WORKERS, exclude, SEARCH_SECONDS, avoid=avoid)
    if WORKERS == 1 or len(ordered_groups) < 2:
        return serial()
    slices = [part for n in range(WORKERS) if (part := ordered_groups[n::WORKERS])]
    found, seen = [], set()
    try:
        pool = _get_pool()
        with _current.get_lock():
            _current.value += 1
            call = _current.value
        pending = {pool.submit(_worker_search, call, sources, hits, part, {g: pairs[g] for g in part},
                               seeds.randrange(2 ** 63), PER_WORKER, exclude, None, avoid) for part in slices}
        deadline = time.monotonic() + SEARCH_SECONDS
        while pending:
            done, pending = wait(pending, timeout=max(0, deadline - time.monotonic()) if found else None,
                                 return_when=FIRST_COMPLETED)
            for future in done:
                for draft, used in future.result():
                    if draft not in seen:
                        seen.add(draft)
                        found.append((draft, used))
            if found and time.monotonic() >= deadline:
                break
        with _current.get_lock():
            if _current.value == call:
                _current.value += 1   # tell workers still searching for this click to stop
    except (BrokenProcessPool, OSError):
        _reset_pool()
        return found or serial()
    return found
