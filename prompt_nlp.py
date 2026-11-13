"""Natural language remix styles: edit saved prompts phrase by phrase with spaCy.

A prompt's noun phrases are its "frame" when several prompt families use them (era, camera, medium, "no text") and
its "ideas" otherwise. The split comes from the saved prompts themselves, so it adapts to any prompt list and size.
Each style keeps one prompt's wording and changes only idea phrases:

    swap       Cast swap: prompt A with prompt B's subject in place of A's.
    crossover  Crossover: A's subject joined by B's subject in A's scene.
    restage    Restage: B's scene and style with up to three of A's ideas in place of B's.
    mutate     Mutate: A's ideas take B's descriptive words.
    kindred   Kindred: one or two of A's things replaced with related things from other saved prompts
               (needs a model with word vectors: en_core_web_lg or en_core_web_md).

The dream styles bend A instead of only recombining it:

    metamorph     Metamorphosis: A's subject caught turning into B's thing ("a red fox, melting into a grey owl,").
    chimera       Chimera: one of A's things fused with B's thing into one hybrid ("a red fox-owl hybrid").
    fractal       Fractal: A's subject built from countless tiny copies of B's thing.
    portal        Portal: one of A's places or things torn open to reveal B's thing.
    kaleidoscope  Kaleidoscope: A's subject kept and up to four of its other ideas replaced, each from another family.
    fever         Fever dream: two or three styles stacked on one draft, each drawing on another family.

A draft counts as new only when its ideas are not all found in one saved prompt, so changing frame wording alone
never passes as a remix. spaCy is optional: without it and an English model, styles() is empty and the server
offers Splice (prompt_remix) only. The model is the first installed of MODELS; MONDOCRAFT_SPACY_MODEL overrides.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import math
import os
import random
import re
import threading
from functools import lru_cache
from pathlib import Path

from prompt_remix import EMOJI, tidy

MODELS = ("en_core_web_lg", "en_core_web_md", "en_core_web_sm")
STYLES = ("swap", "crossover", "restage", "mutate", "kindred", "metamorph", "chimera", "fractal", "portal",
          "kaleidoscope", "fever")
FRAME_SHARE = .04          # a phrase used by this share of prompt families (and at least 2) is frame wording
MAX_CHUNK_TOKENS = 8       # longer noun phrases are run-on lists; leave them as they are
GUARD_WORDS = {"no", "without", "not", "never", "zero"}
SUBJECT_DEPS = {"nsubj", "nsubjpass", "csubj", "csubjpass", "expl"}
CONTENT = {"NOUN", "PROPN", "ADJ", "VERB", "NUM"}
PHRASE_END = {"PUNCT", "ADP", "CCONJ", "SCONJ", "AUX", "DET", "PRON", "PART", "SPACE"}
SIMILAR_MAX = .8           # Kindred skips near-synonyms, which change too little to be worth a remix

_lock = threading.RLock()  # spaCy pipelines are not thread-safe; the server answers requests on several threads
_nlp = None
_docs: dict = {}
_DOC_CACHE = 5000          # docs kept for texts outside every retained set (prompt box anchors, edited prompts)
_retained: dict[str, frozenset[str]] = {}
_doc_phrases: dict[str, tuple] = {}   # each cached doc's phrases, found once (they depend only on the doc)


def model_name() -> str | None:
    """The English model the styles use, or None when spaCy or every model is missing."""
    if importlib.util.find_spec("spacy") is None:
        return None
    wanted = os.environ.get("MONDOCRAFT_SPACY_MODEL")
    for name in ([wanted] if wanted else MODELS):
        try:
            if importlib.util.find_spec(name):
                return name
        except (ImportError, ValueError):
            continue
    return None


@lru_cache(maxsize=None)
def _has_vectors(name: str) -> bool:
    try:
        meta = json.loads((Path(importlib.util.find_spec(name).origin).parent / "meta.json").read_text())
        return meta.get("vectors", {}).get("vectors", 0) > 0
    except (OSError, ValueError, AttributeError, TypeError):
        return False


def styles() -> list[str]:
    """The styles this installation offers. Reads the model's metadata only; it does not load the model."""
    name = model_name()
    if not name:
        return []
    return [s for s in STYLES if s != "kindred" or _has_vectors(name)]


def ready() -> bool:
    """Whether the model is already loaded, so using it now adds no loading time."""
    return _nlp is not None


def nlp():
    global _nlp
    with _lock:
        if _nlp is None:
            name = model_name()
            if name is None:
                raise ValueError("This remix style needs spaCy and its English model: pip install -r requirements.txt")
            import spacy
            from spacy.language import Language
            if not Language.has_factory("mondocraft_prepare"):
                Language.component("mondocraft_prepare", func=_prepare)
            _nlp = spacy.load(name, disable=["ner"])
            _nlp.add_pipe("mondocraft_prepare", first=True)
        return _nlp


def _prepare(doc):
    """The pipeline's first step. Each emoji becomes one token, so no edit can split 👩🏽‍🚀 or 🇯🇵, and a line break
    starts a sentence, so the parser never reads "a stormy pier" / "Style: watercolor" as one phrase. Line breaks
    inside a sentence are joined by tidy() before parsing."""
    from spacy.util import filter_spans
    spans = [span for m in EMOJI.finditer(doc.text)
             if (span := doc.char_span(m.start(), m.end(), alignment_mode="expand")) is not None
             and len(span) > 1 and EMOJI.fullmatch(span.text)]
    if spans:
        with doc.retokenize() as retokenizer:
            for span in filter_spans(spans):
                retokenizer.merge(span)
    for token in doc[:-1]:
        if "\n" in token.text:
            doc[token.i + 1].is_sent_start = True
    return doc


def _emoji(token) -> bool:
    return bool(EMOJI.fullmatch(token.text))


def parse(texts: list[str]) -> list:
    """spaCy Docs for texts, parsed once per text and kept in memory only (prompt text is never written to disk)."""
    with _lock:
        missing = [t for t in dict.fromkeys(texts) if t not in _docs]
        if missing:
            kept = frozenset().union(*_retained.values())
            spare = [t for t in _docs if t not in kept]
            if len(spare) + sum(t not in kept for t in missing) > _DOC_CACHE:
                current = set(texts)
                for t in spare:
                    if t not in current:
                        del _docs[t]
                        _doc_phrases.pop(t, None)
            for text, doc in zip(missing, nlp().pipe(missing, batch_size=64)):
                _docs[text] = doc
        return [_docs[t] for t in texts]


def retain(kind: str, texts: list[str]) -> None:
    """Never evict these texts' docs (a kind's current remix sources); the cache limit applies to other texts."""
    with _lock:
        _retained[kind] = frozenset(texts)


def warm(texts: list[str]) -> None:
    """Load the model and parse texts ahead of the first click. Safe to run in a background thread."""
    if model_name():
        parse(list(texts))


# ---- phrases ----

def _key(tokens) -> str:
    """A phrase's identity: lowercase lemmas without articles, punctuation or emoji, so "the red Fox 🦊" =
    "a red fox"."""
    return " ".join(t.lemma_.lower() for t in tokens
                    if not t.is_punct and t.pos_ != "DET" and t.tag_ != "POS" and not _emoji(t))


def _bracket_groups(text: str) -> list[tuple[int, int, bool]]:
    """(start, end, weighted) of each bracketed group. Weighted groups such as "(detailed:1.4)" are prompt syntax."""
    pairs, stack, groups = {")": "(", "]": "[", "}": "{"}, [], []
    for i, ch in enumerate(text):
        if ch in "([{":
            stack.append((ch, i))
        elif ch in pairs and stack and stack[-1][0] == pairs[ch]:
            _, start = stack.pop()
            groups.append((start, i + 1, bool(re.search(r":\s*-?\d+(?:\.\d+)?\s*$", text[start + 1:i]))))
    return groups


def _editable(span, groups) -> bool:
    """A phrase can be cut out or carried over when it does not split a bracket group, a quotation or a tag."""
    s, e = span.start_char, span.end_char
    text = span.doc.text
    if "@" in span.text or span.text.count('"') % 2 or (s > 0 and text[s - 1] == "-") or text[e:e + 1] == "-":
        return False
    for gs, ge, weighted in groups:
        inside = gs <= s and e <= ge
        if (gs < e and s < ge and not inside and not (s <= gs and ge <= e)) or (weighted and inside):
            return False
    return True


def _guarded(span) -> bool:
    """Part of a "no …" or "without …" constraint, which every style keeps where it is."""
    return span[0].lower_ in GUARD_WORDS or span.root.head.lower_ in GUARD_WORDS or any(
        t.lower_ in GUARD_WORDS for t in span.root.head.children if t.dep_ in ("det", "neg") and t.i < span.start)


def _in_title(span) -> bool:
    """Inside a Title Case run such as "The Contrast Of Him": an edit there would split a title."""
    doc = span.doc
    before = doc[span.start - 1] if span.start > 0 else None
    after = doc[span.end] if span.end < len(doc) else None
    return span[-1].is_title and ((after is not None and after.is_title and not after.is_sent_start)
                                  or (before is not None and before.is_title and not span[0].is_sent_start))


def _hyphenated(token) -> bool:
    text = token.doc.text
    end = token.idx + len(token.text)
    return (token.idx > 0 and text[token.idx - 1] == "-") or (end < len(text) and text[end] == "-")


def _core_root(core):
    """The phrase's main word. When the parser hangs the phrase on an emoji ("A red fox 🦊 sleeps": "A", "red" and
    "fox" all point at 🦊), several words point outside it; the last noun among them is the main word."""
    outside = [t for t in core if not core.start <= t.head.i < core.end or t.head == t]
    nouns = [t for t in outside if t.pos_ in ("NOUN", "PROPN")]
    return nouns[-1] if len(outside) > 1 and nouns else core.root


class Chunk:
    """A noun phrase. span is the whole phrase with the emoji that decorate it ("a red fox 🦊"), which travel with
    it; core is the phrase without emoji at either end, and root its main word, never an emoji."""
    __slots__ = ("span", "core", "root", "key", "role", "plural")

    def __init__(self, span, core):
        self.span, self.core, self.root = span, core, _core_root(core)
        self.key = _key(span)
        self.role = "subj" if self.root.dep_ in SUBJECT_DEPS or span.root.dep_ in SUBJECT_DEPS else "obj"
        self.plural = self.root.tag_ in ("NNS", "NNPS")


def _phrases(doc):
    """Candidate idea phrases: noun phrases about a thing, not pronouns, numbers, "no …" guards or prompt syntax."""
    groups = _bracket_groups(doc.text)
    for span in doc.noun_chunks:
        start, end = span.start, span.end
        while start < end and _emoji(doc[start]):
            start += 1
        while end > start and _emoji(doc[end - 1]):
            end -= 1
        if start == end:
            continue   # emoji only
        core = doc[start:end]
        # Emoji right after the phrase on its line, or glued to its front ("🦊fox"), belong to it.
        start, end = span.start, span.end
        while end < len(doc) and _emoji(doc[end]) and "\n" not in doc[end - 1].whitespace_:
            end += 1
        while start > 0 and _emoji(doc[start - 1]) and not doc[start - 1].whitespace_:
            start -= 1
        span, root = doc[start:end], _core_root(core)
        if (root.pos_ not in ("NOUN", "PROPN") or root.like_num or not root.is_alpha
                or len(core) > MAX_CHUNK_TOKENS or "\n" in span.text or _guarded(core) or _in_title(core)
                or (end < len(doc) and doc[end].text == ":")   # a label such as "Style:" or "Subject:"
                or not _editable(span, groups)):
            continue
        chunk = Chunk(span, core)
        if chunk.key:
            yield chunk


def _doc_phrases_of(doc) -> tuple:
    """_phrases of a doc from the parse cache, kept while its doc is."""
    with _lock:
        found = _doc_phrases.get(doc.text)
        if found is None:
            found = tuple(_phrases(doc))
            if _docs.get(doc.text) is doc:
                _doc_phrases[doc.text] = found
        return found


class Corpus:
    """The saved prompts of one kind, parsed, with frame phrases and frame adjectives found by family counts."""

    def __init__(self, sources: list[str], families: list[int], counted: int | None = None):
        """Only the first `counted` sources (all by default) decide what is frame. An unsaved prompt such as the
        prompt box's text goes after them: counting it would turn the phrases it borrowed from saved prompts into
        frame wording, and a chain of remixes would run out of ideas."""
        self.sources, self.families = sources, families
        self.docs = parse(sources)
        self.chunks = [list(_doc_phrases_of(d)) for d in self.docs]
        phrase_fams, word_fams = {}, {}
        n = len(sources) if counted is None else counted
        for doc, fam, chunks in zip(self.docs[:n], families[:n], self.chunks[:n]):
            for c in chunks:
                phrase_fams.setdefault(c.key, set()).add(fam)
            for t in doc:
                if t.pos_ in CONTENT:
                    word_fams.setdefault((t.lemma_.lower(), t.pos_ == "ADJ"), set()).add(fam)
        least = max(2, math.ceil(FRAME_SHARE * len(set(families[:n]))))
        self.frame_phrases = {k for k, f in phrase_fams.items() if len(f) >= least}
        self.frame_words = {w for (w, _), f in word_fams.items() if len(f) >= least}
        self.frame_adjectives = {w for (w, adj), f in word_fams.items() if adj and len(f) >= least}
        self.ideas = [[c for c in chunks if not self.is_frame(c)] for chunks in self.chunks]
        self.idea_sets = [frozenset(c.key for c in ideas) for ideas in self.ideas]

    def is_frame(self, chunk: Chunk) -> bool:
        """Shared wording: the phrase itself, or its main word and at least half its words, recur across families.
        Variants such as "1970s colour European cinema" beside "1960s colour European cinema" count as frame."""
        if chunk.key in self.frame_phrases:
            return True
        words = [t.lemma_.lower() for t in chunk.span if t.pos_ in CONTENT]
        return (chunk.root.lemma_.lower() in self.frame_words
                and 2 * sum(w in self.frame_words for w in words) >= len(words))

    def loose_ideas(self, i: int) -> list:
        """Phrases a remix may change in a prompt the user picked (the prompt box): its ideas; else its phrases
        that are not shared word for word; else any phrase. "No …" guards and prompt syntax stay out throughout."""
        return self.ideas[i] or [c for c in self.chunks[i] if c.key not in self.frame_phrases] or self.chunks[i]

    def idea_set(self, doc) -> frozenset:
        return frozenset(c.key for c in _phrases(doc) if not self.is_frame(c))

    def is_new(self, draft: str, avoid_sets=(), relaxed: bool = False) -> bool:
        """Whether the draft's ideas are a new combination: not all found in one saved prompt or rejected draft.
        relaxed (a prompt box prompt with at most one idea, the rest shared wording) checks rejected drafts only:
        there, one borrowed idea in the box prompt's wording is the remix, though that idea's own prompt holds it."""
        with _lock:
            ideas = self.idea_set(nlp()(draft))
        if relaxed:
            return not any(ideas <= known for known in avoid_sets if known and ideas)
        return bool(ideas) and not any(ideas <= known for known in (*self.idea_sets, *avoid_sets) if known)


_corpus_lock = threading.Lock()   # one build per corpus: a click during warm-up waits for the warm-up's build


@lru_cache(maxsize=8)   # with and without the prompt box's text, for image, video and 3D prompts
def _corpus(sources: tuple[str, ...], families: tuple[int, ...], counted: int | None) -> Corpus:
    return Corpus(list(sources), list(families), counted)


def corpus(sources: list[str], families: list[int], counted: int | None = None) -> Corpus:
    if counted == len(sources):
        counted = None   # the same corpus either way, so one cache entry
    with _corpus_lock:
        return _corpus(tuple(sources), tuple(families), counted)


# ---- editing ----

def _article(text: str) -> str:
    """"a" or "an" for the first word with letters, past emoji and numbers: "a 🦉 owl" → "an"."""
    found = re.search(r"[^\W\d_]+", text)
    w = found.group().lower() if found else ""
    if re.match(r"(uni|use|usu|eu|one|once|ur)", w):
        return "a"
    return "an" if re.match(r"[aeiou]|hour|honest|honou?r", w) else "a"


def _edit(doc, start_token: int, end_char: int, new: str):
    """Replace doc text from token start_token to end_char with new, fixing a preceding "a"/"an" to suit new."""
    start = doc[start_token].idx
    if start_token > 0 and (prev := doc[start_token - 1]).lower_ in ("a", "an") and prev.dep_ == "det" and new:
        article = _article(new)
        article = article.capitalize() if prev.text[0].isupper() else article
        return prev.idx, end_char, f"{article}{prev.whitespace_}{new}"
    return start, end_char, new


def _apply(doc, edits) -> str:
    text, out, pos = doc.text, [], 0
    for s, e, new in sorted(edits):
        if s < pos:
            return ""   # overlapping edits: drop this draft
        out += [text[pos:s], new]
        pos = e
    return "".join(out + [text[pos:]])


def _recase(text: str, upper: bool) -> str:
    """text with its first letter, past any emoji, in upper or lower case."""
    found = re.search(r"[^\W\d_]", text)
    if not found:
        return text
    i = found.start()
    return text[:i] + (text[i].upper() if upper else text[i].lower()) + text[i + 1:]


def _carried(chunk: Chunk, at_start: bool) -> str:
    """A phrase's text for a new position: capitalized at a sentence start, lowercase elsewhere unless a name."""
    text, first = chunk.span.text, chunk.core[0]
    if at_start:
        return _recase(text, True)
    if first.is_sent_start and first.pos_ != "PROPN" and not (len(first.text) > 1 and first.text.isupper()):
        return _recase(text, False)
    return text


def _starts_sentence(chunk: Chunk) -> bool:
    return chunk.span[0].is_sent_start or chunk.core[0].is_sent_start


def _replace_chunk(target: Chunk, donor: Chunk):
    return _edit(target.span.doc, target.span.start, target.span.end_char, _carried(donor, _starts_sentence(target)))


def _pick_target(chunks, rng):
    subjects = [c for c in chunks if c.role == "subj"]
    return rng.choice(subjects or chunks)


def _pick_donor(target: Chunk, chunks, rng, used=()):
    fits = [c for c in chunks if c.key != target.key and c.key not in used and c.role == target.role
            and (target.role != "subj" or c.plural == target.plural)]
    if not fits and target.role != "subj":
        fits = [c for c in chunks if c.key != target.key and c.key not in used]
    vivid = [c for c in fits if sum(t.pos_ in CONTENT for t in c.span) >= 2]   # "a rusted tin robot" over "creation"
    return rng.choice(vivid or fits) if fits else None


def swap(cp: Corpus, a: int, b: int, rng) -> str | None:
    if not cp.ideas[a] or not cp.ideas[b]:
        return None
    target = _pick_target(cp.ideas[a], rng)
    donor = _pick_donor(target, cp.ideas[b], rng)
    return donor and _apply(cp.docs[a], [_replace_chunk(target, donor)])


def crossover(cp: Corpus, a: int, b: int, rng) -> str | None:
    if not cp.ideas[a] or not cp.ideas[b]:
        return None
    target = _pick_target(cp.ideas[a], rng)
    donor = _pick_donor(target, cp.ideas[b], rng)
    if not donor:
        return None
    if not _joinable(target):
        return None
    joiner = rng.choice(("with", "alongside") if target.role == "subj" else ("and", "with"))
    span = target.span
    return _apply(cp.docs[a], [(span.end_char, span.end_char, f" {joiner} {_carried(donor, False)}")])


def _joinable(target: Chunk) -> bool:
    """Whether words can follow the phrase without splitting it. "motion blurred background": the phrase goes on.
    The subject's own verb is a safe place even when tagged as a noun ("A red fox sleeps"); a past form there is
    usually a participle."""
    span = target.span
    after = span.doc[span.end] if span.end < len(span.doc) else None
    return not (after is not None and after.pos_ not in PHRASE_END and after.tag_ not in ("VBZ", "VBP", "MD")
                and not (target.role == "subj" and after == target.root.head and after.tag_ not in ("VBD", "VBN")))


def restage(cp: Corpus, a: int, b: int, rng) -> str | None:
    """B's wording with up to three of B's ideas replaced by A's, matched by role (subject for subject)."""
    ideas_a, ideas_b = cp.ideas[a], cp.ideas[b]
    if not ideas_a or not ideas_b:
        return None
    targets = sorted(rng.sample(ideas_b, min(3, len(ideas_b))), key=lambda c: c.span.start)
    edits, used = [], set()
    for target in targets:
        donor = _pick_donor(target, ideas_a, rng, used)
        if donor:
            used.add(donor.key)
            edits.append(_replace_chunk(target, donor))
    if len(edits) < min(2, len(ideas_a), len(ideas_b)):
        return None
    return _apply(cp.docs[b], edits)


def _adjectives(cp: Corpus, chunks):
    return [t for c in chunks for t in c.span
            if t.pos_ == "ADJ" and t.dep_ == "amod" and t.is_alpha and not _hyphenated(t)
            and t.lemma_.lower() not in cp.frame_adjectives]


def mutate(cp: Corpus, a: int, b: int, rng) -> str | None:
    """A's ideas take up to two of B's descriptive words; with none to replace, one is added before a thing."""
    donors = list(dict.fromkeys(t.lower_ for t in _adjectives(cp, cp.ideas[b])))
    if not donors or not cp.ideas[a]:
        return None
    doc, edits = cp.docs[a], []
    present = {t.lower_ for t in doc}
    donors = [d for d in donors if d not in present]
    targets = _adjectives(cp, cp.ideas[a])
    if targets:
        for token in sorted(rng.sample(targets, min(2, len(targets))), key=lambda t: t.i):
            if donors:
                new = donors.pop(rng.randrange(len(donors)))
                new = new.capitalize() if token.is_sent_start else new
                edits.append(_edit(doc, token.i, token.idx + len(token.text), new))
    elif donors:
        chunk = rng.choice(cp.ideas[a])
        root = chunk.root
        first = next((t for t in chunk.core if t.pos_ not in ("DET", "PRON") and t.tag_ != "PRP$"), root)
        new = rng.choice(donors)
        new = new.capitalize() if first.is_sent_start else new
        rest = first.text[:1].lower() + first.text[1:] if first.is_sent_start and first.pos_ != "PROPN" else first.text
        edits.append(_edit(doc, first.i, first.idx + len(first.text), f"{new} {rest}"))
    return edits and _apply(doc, edits)


def kindred(cp: Corpus, a: int, b: int, rng) -> str | None:
    """One or two of A's things become related things named in other prompt families. b is unused: the
    replacement words come from every other family. Returns (draft, index of the prompt the first word came from)."""
    import numpy
    vocab = {}
    for i, chunks in enumerate(cp.ideas):
        if cp.families[i] == cp.families[a]:
            continue
        for c in chunks:
            root = c.root
            if root.pos_ == "NOUN" and root.is_alpha and root.has_vector and len(root.text) > 2:
                vocab.setdefault((root.lower_, root.tag_), (root, i))
    lemmas_a = {t.lemma_.lower() for t in cp.docs[a]}
    targets = [c.root for c in cp.ideas[a] if c.root.pos_ == "NOUN" and c.root.is_alpha and c.root.has_vector]
    if not targets or not vocab:
        return None
    edits, used, donor = [], set(), None
    for token in sorted(rng.sample(targets, min(len(targets), rng.choice((1, 2)))), key=lambda t: t.i):
        options = [(word, root, i) for (word, tag), (root, i) in vocab.items()
                   if tag == token.tag_ and root.lemma_.lower() not in lemmas_a and word not in used]
        if not options:
            continue
        vectors = numpy.array([root.vector for _, root, _ in options])
        sims = vectors @ token.vector / (numpy.linalg.norm(vectors, axis=1) * numpy.linalg.norm(token.vector) + 1e-9)
        ranked = [n for n in numpy.argsort(-sims) if sims[n] < SIMILAR_MAX][:8]
        if not ranked:
            continue
        word, _, source = options[int(rng.choice(ranked))]
        used.add(word)
        word = word.capitalize() if token.is_sent_start else word
        edits.append(_edit(cp.docs[a], token.i, token.idx + len(token.text), word))
        donor = source if donor is None else donor
    return edits and (_apply(cp.docs[a], edits), donor)


# ---- dream styles ----

MORPHS = ("slowly melting into", "dissolving into", "unfolding into", "blossoming into", "half transformed into",
          "liquefying into", "turning inside out into", "unravelling into")
FRACTALS = ("made of countless tiny {}", "built from thousands of miniature {}", "assembled from swarming tiny {}",
            "tiled with endlessly repeating {}", "woven from a million microscopic {}")
PORTALS = ("torn open to reveal {}", "split open onto {}", "peeled back to reveal {}", "cracked open to reveal {}",
           "unzipped to reveal {}")
PORTAL_TAIL = 12           # Portal carries a phrase's own details ("a harbor full of fishing boats") up to this length
_IRREGULAR = {"man": "men", "woman": "women", "child": "children", "mouse": "mice", "goose": "geese", "foot": "feet",
              "tooth": "teeth", "person": "people", "leaf": "leaves", "wolf": "wolves", "knife": "knives",
              "life": "lives", "wife": "wives", "shelf": "shelves", "half": "halves", "calf": "calves",
              "loaf": "loaves", "thief": "thieves", "elf": "elves", "fish": "fish", "sheep": "sheep", "deer": "deer",
              "cactus": "cacti", "fungus": "fungi", "hero": "heroes", "potato": "potatoes", "tomato": "tomatoes",
              "echo": "echoes", "volcano": "volcanoes", "mosquito": "mosquitoes", "torpedo": "torpedoes"}
_NOT_MAN = {"human", "shaman", "talisman", "caiman", "ottoman", "german", "roman", "walkman"}


def _plural(word: str) -> str:
    w = word.lower()
    if w in _IRREGULAR:
        out = _IRREGULAR[w]
    elif w.endswith("man") and w not in _NOT_MAN:
        out = w[:-3] + "men"
    elif re.search(r"(s|x|z|ch|sh)$", w):
        out = w + "es"
    elif re.search(r"[^aeiou]y$", w):
        out = w[:-1] + "ies"
    else:
        out = w + "s"
    return out[:1].upper() + out[1:] if word[:1].isupper() else out


def _misread(chunk: Chunk) -> bool:
    """A phrase that swallowed its verb: "A sleepy dragon guards" ("a" before a plural) or "Three jellyfish drift"
    (a number above one before a singular)."""
    first = chunk.core[0]
    return ((chunk.plural and first.lower_ in ("a", "an"))
            or (not chunk.plural and first.like_num and first.lower_ not in ("one", "1") and len(chunk.span) > 2))


def _thing(chunk: Chunk) -> bool:
    """A phrase ending in its own common noun ("a brass telescope"), which the dream styles can bend."""
    root = chunk.root
    return (root.pos_ == "NOUN" and root.is_alpha and root.i == chunk.core.end - 1 and not _hyphenated(root)
            and not _misread(chunk))


def _bare(chunk: Chunk, plural: bool = False) -> str:
    """A phrase without its article, possessive or number, lowercase unless a name: "two brass telescopes" →
    "brass telescopes". plural gives the plural of a phrase ending in its noun ("brass telescope" → "…scopes")."""
    span, doc, root = chunk.span, chunk.span.doc, chunk.root
    start = chunk.core.start
    while start < root.i and (doc[start].pos_ in ("DET", "NUM") or doc[start].tag_ == "PRP$"):
        start += 1
    first = doc[start]
    begin = doc[span.start].idx if span.start < chunk.core.start else first.idx   # emoji glued to the front stay
    if plural and not chunk.plural:
        text = doc.text[begin:root.idx] + _plural(root.text) + doc.text[root.idx + len(root.text):span.end_char]
    else:
        text = doc.text[begin:span.end_char]
    if first.pos_ != "PROPN" and not (len(first.text) > 1 and first.text.isupper()):
        text = _recase(text, False)
    return text


def _aside_ok(target: Chunk) -> bool:
    """Whether an aside can follow the phrase: it does not split it, nor "a pile … of teacups"."""
    span = target.span
    return _joinable(target) and not (span.end < len(span.doc) and span.doc[span.end].lower_ == "of")


def _aside(target: Chunk, words: str):
    """An edit that puts ", words," right after the phrase: "A red fox, melting into an owl, sleeps…". A weight
    such as "(extremely detailed:1.4)" right after the phrase stays with it, before the aside."""
    text, end = target.span.doc.text, target.span.end_char
    gap = len(text[end:]) - len(text[end:].lstrip())
    end = next((ge for gs, ge, _ in _bracket_groups(text) if gs == end + gap and gap <= 1), end)
    rest = text[end:].lstrip(" ")
    close = "" if not rest or rest[0] in ",.;:!?)]}\n" else ","   # a line break ends the aside too
    return end, end, f", {words}{close}"


def _with_tail(chunk: Chunk) -> str:
    """The phrase with the details that follow it and belong to it ("a quiet harbor full of fishing boats", "ice
    melting into a lake"), when they are short and hold no constraint, bracket, quotation or tag; else the phrase alone."""
    span, doc = chunk.span, chunk.span.doc
    root, end = chunk.root, span.end
    for child in root.rights:
        if child.i >= span.end and child.dep_ in ("prep", "amod", "acl") and child.i == end:
            end = child.right_edge.i + 1
    # "ice melting into a lake": the parser reads "ice melting" as one thing, or "melting" as a verb of the
    # sentence, and hangs "into a lake" elsewhere; the participle and its ending go with the phrase either way.
    if end == span.end and end < len(doc):
        if root.lower_.endswith("ing") and doc[end].pos_ == "ADP":
            end = doc[end].right_edge.i + 1
        elif doc[end].tag_ == "VBG" and doc[end].right_edge.i >= end:
            end = doc[end].right_edge.i + 1
        while end > span.end and doc[end - 1].is_punct:
            end -= 1
    tail = doc[span.start:end]
    text = tail.text
    if (end == span.end or len(tail) > PORTAL_TAIL or any(t.lower_ in GUARD_WORDS or t.is_punct for t in doc[span.end:end])
            or "@" in text or "\n" in text):
        return _carried(chunk, False)
    return _carried(chunk, False) + doc.text[span.end_char:tail.end_char]


def metamorph(cp: Corpus, a: int, b: int, rng) -> str | None:
    if not cp.ideas[a] or not cp.ideas[b]:
        return None
    target = _pick_target(cp.ideas[a], rng)
    donor = _pick_donor(target, cp.ideas[b], rng)
    if not donor or not _aside_ok(target):
        return None
    return _apply(cp.docs[a], [_aside(target, f"{rng.choice(MORPHS)} {_carried(donor, False)}")])


def chimera(cp: Corpus, a: int, b: int, rng) -> str | None:
    """One of A's things, a subject two times in three, becomes a hybrid with B's thing: "a red fox-owl hybrid"."""
    targets = [c for c in cp.ideas[a] if _thing(c)]
    donors = [c.root.lemma_.lower() for c in cp.ideas[b] if _thing(c)]
    if not targets or not donors:
        return None
    subjects = [c for c in targets if c.role == "subj"]
    target = rng.choice(subjects if subjects and rng.random() < 2 / 3 else targets)
    root = target.root
    donors = [d for d in donors if d != root.lemma_.lower()]
    if not donors:
        return None
    own = root.lemma_ if target.plural else root.text
    pair = [own.lower(), rng.choice(donors)]
    rng.shuffle(pair)
    new = f"{'-'.join(pair)} hybrid{'s' if target.plural else ''}"
    new = new.capitalize() if root.is_sent_start else new
    return _apply(cp.docs[a], [_edit(cp.docs[a], root.i, root.idx + len(root.text), new)])


def fractal(cp: Corpus, a: int, b: int, rng) -> str | None:
    donors = [c for c in cp.ideas[b] if _thing(c)]
    if not cp.ideas[a] or not donors:
        return None
    target = _pick_target(cp.ideas[a], rng)
    if not _aside_ok(target):
        return None
    vivid = [c for c in donors if sum(t.pos_ in CONTENT for t in c.span) >= 2]
    donor = rng.choice(vivid or donors)
    return _apply(cp.docs[a], [_aside(target, rng.choice(FRACTALS).format(_bare(donor, plural=True)))])


def portal(cp: Corpus, a: int, b: int, rng) -> str | None:
    """One of A's places or things, not its subject when it has others, opens onto B's thing and its details."""
    if not cp.ideas[a] or not cp.ideas[b]:
        return None
    places = [c for c in cp.ideas[a] if c.role != "subj" and _aside_ok(c)] or [c for c in cp.ideas[a] if _aside_ok(c)]
    if not places:
        return None
    target = rng.choice(places)
    vivid = [c for c in cp.ideas[b] if sum(t.pos_ in CONTENT for t in c.span) >= 2]
    donor = rng.choice(vivid or cp.ideas[b])
    return _apply(cp.docs[a], [_aside(target, rng.choice(PORTALS).format(_with_tail(donor)))])


def kaleidoscope(cp: Corpus, a: int, b: int, rng) -> str | None:
    """A's subject stays at the center and up to four of A's other ideas are replaced, the first from B and each
    other one from another family. Without a subject, one idea stays. Returns (draft, b)."""
    ideas = [c for c in cp.ideas[a] if not _misread(c)]
    if len(ideas) < 2 or not cp.ideas[b]:
        return None
    center = next((c for c in ideas if c.role == "subj"), None) or rng.choice(ideas)
    rest = [c for c in ideas if c is not center]
    targets = rng.sample(rest, min(4, len(rest)))
    others = [i for i, chunks in enumerate(cp.ideas) if chunks and cp.families[i] not in (cp.families[a], cp.families[b])]
    rng.shuffle(others)
    edits, used, fams, n = [], set(), {cp.families[a]}, 0
    for k, target in enumerate(targets):
        donor = None
        if k == 0:
            donor, fams = _pick_donor(target, cp.ideas[b], rng, used), fams | {cp.families[b]}
        while donor is None and n < len(others):
            i, n = others[n], n + 1
            if cp.families[i] not in fams:
                donor = _pick_donor(target, cp.ideas[i], rng, used)
                fams.add(cp.families[i])
        if donor:
            used.add(donor.key)
            edits.append(_replace_chunk(target, donor))
    if len(edits) < min(2, len(rest)):
        return None
    return _apply(cp.docs[a], edits), b


FEVER_STEPS = ("metamorph", "chimera", "fractal", "portal", "kaleidoscope", "mutate", "swap", "crossover", "kindred")


def _with_draft(cp: Corpus, text: str, family: int):
    """A copy of the corpus with one more prompt, for a style to work on the previous style's draft. The draft is
    parsed here and not kept, and it does not count toward what is frame."""
    with _lock:
        doc = nlp()(text)
    chunks = list(_phrases(doc))
    out = copy.copy(cp)
    out.sources, out.docs, out.chunks = cp.sources + [text], cp.docs + [doc], cp.chunks + [chunks]
    out.ideas = cp.ideas + [[c for c in chunks if not cp.is_frame(c)]]
    out.families = cp.families + [family]
    return out, len(cp.sources)


def fever(cp: Corpus, a: int, b: int, rng) -> str | None:
    """Two or three styles in a row on A, the first drawing on B and the rest on other families. Returns (draft, b)."""
    steps = [s for s in FEVER_STEPS if s != "kindred" or "kindred" in styles()]
    steps = rng.sample(steps, rng.choice((2, 3)))
    family = cp.families[a]
    others = [i for i, chunks in enumerate(cp.ideas) if chunks and cp.families[i] not in (family, cp.families[b])]
    current, at, text, done = cp, a, None, 0
    for k, step in enumerate(steps):
        donor = b if k == 0 else (rng.choice(others) if others else b)
        out = STYLE_FUNCTIONS[step](current, at, donor, rng)
        if not out:
            continue
        text = out[0] if isinstance(out, tuple) else out
        text = tidy(text)
        current, at = _with_draft(current, text, family)
        done += 1
    return (text, b) if done >= 2 else None


STYLE_FUNCTIONS = {"swap": swap, "crossover": crossover, "restage": restage, "mutate": mutate, "kindred": kindred,
                   "metamorph": metamorph, "chimera": chimera, "fractal": fractal, "portal": portal,
                   "kaleidoscope": kaleidoscope, "fever": fever}


def _repeats(text: str) -> int:
    words = re.findall(r"\w+", text.lower())
    return sum(x == y for x, y in zip(words, words[1:]))


def search(cp: Corpus, style: str, hits: list[int], rng, want: int, exclude=(), avoid=(), eligible=None,
           attempts: int = 400, anchor: int | None = None):
    """Up to `want` (draft, (source A, source B)) pairs in `style` from prompts of different families.
    Sources with recorded successes are picked three times as often; every source stays eligible.
    `exclude` holds exact drafts to skip (recent ones); `avoid` holds rejected drafts, whose ideas are skipped too.
    With `anchor` (a source index, such as the prompt in the prompt box), every draft has that prompt as A: the
    prompt whose wording each style keeps, or whose ideas Restage moves into B's scene."""
    rng = rng if isinstance(rng, random.Random) else random.Random(rng)
    make = STYLE_FUNCTIONS[style]
    pool = [i for i in (range(len(cp.sources)) if eligible is None else eligible) if cp.ideas[i]]
    # A prompt box prompt with fewer than two ideas: a draft that swaps its one idea holds only the borrowed one,
    # which is always found in that idea's own prompt, so only rejected drafts count against it (see is_new).
    relaxed = anchor is not None and len(cp.ideas[anchor]) < 2
    if anchor is not None:
        if not cp.ideas[anchor]:
            # A prompt that is mostly shared wording: let the remix change its phrases anyway, in a copy of the
            # corpus, since the cached one serves other remixes.
            loose = cp.loose_ideas(anchor)
            if not loose:
                return []
            cp = copy.copy(cp)
            cp.ideas = list(cp.ideas)
            cp.ideas[anchor] = loose
        pool = [i for i in pool if cp.families[i] != cp.families[anchor]]
        if not pool:
            return []
    elif len({cp.families[i] for i in pool}) < 2:
        return []
    # Pick a family, then one of its prompts, so a family saved in many near copies is not picked more often.
    weight = lambda i: 3 if hits[i] > 0 else 1
    members = {}
    for i in pool:
        members.setdefault(cp.families[i], []).append(i)
    fams = list(members)
    fam_weights = [max(weight(i) for i in members[f]) for f in fams]

    def pick():
        group = members[rng.choices(fams, fam_weights)[0]]
        return rng.choices(group, [weight(i) for i in group])[0]

    with _lock:
        avoid_sets = [cp.idea_set(d) for d in parse(list(avoid))] if avoid else []
    exclude, found, seen = set(exclude) | set(avoid), [], set()
    for _ in range(attempts):
        a, b = (anchor if anchor is not None else pick()), pick()
        if cp.families[a] == cp.families[b] or (a, b) in seen:
            continue
        seen.add((a, b))
        draft = make(cp, a, b, rng)
        if not draft:
            continue
        draft, donor = draft if isinstance(draft, tuple) else (draft, b)
        draft = tidy(draft)
        base = cp.sources[b] if style == "restage" else cp.sources[a]
        if (draft in exclude or draft in cp.sources or _repeats(draft) > _repeats(base)
                or not cp.is_new(draft, avoid_sets, relaxed)):
            continue
        exclude.add(draft)
        found.append((draft, (cp.sources[a], cp.sources[donor])))
        if len(found) >= want:
            break
    return found
