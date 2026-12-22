"""Bounded first-pass business rule search. Mapping lookups use their own policy."""
from dataclasses import dataclass

from semora_agent.context_budget import encoded_size

from .knowledge_conditions import RuleTerms, contains, specific
from .knowledge_passages import passage_windows

MAX_READS = 8
MAX_RESULTS = 5
TOTAL_BYTES = 16_000
PAGE_BYTES = 4_000


def distinct(words):
    seen = set()
    for word in words:
        term = specific(word)
        if 2 <= len(term) <= 64 and term.casefold() not in seen:
            seen.add(term.casefold())
            yield term


@dataclass(frozen=True)
class Rule:
    topic: str
    synonyms: tuple = ()
    keywords: tuple = ()
    aliases: tuple = ()
    value = ""

    @property
    def terms(self):
        return tuple(dict.fromkeys((self.topic, *self.synonyms, *self.keywords, *self.aliases)))

    def score(self, title, text):
        def grade(content):
            if contains(content, self.topic):
                return 100
            if any(contains(content, t) for t in self.synonyms):
                return 75
            alias_hit = any(contains(content, alias) for alias in self.aliases)
            hits = sum(contains(content, t) or (self.topic.startswith(t) and alias_hit)
                       for t in self.keywords)
            return 15 * hits if hits >= 2 else 0

        name, *aliases = title.split("\n")
        term = self.topic.casefold()
        if name.strip().casefold() == term:
            return 180
        if any(a.strip().casefold() == term for a in aliases):
            return 160
        # A specific multi-character alias retained in a longer query can be
        # more informative than a sentence that merely mentions the subject.
        if contains(name, self.topic):
            return 140
        if any(len(a.strip()) >= 3 and contains(self.topic, a.strip()) for a in aliases):
            return 130
        scores = [grade(text), grade(name) * 5 // 4, grade(name + " " + text)]
        scores.extend(grade(a) * 11 // 10 for a in aliases)
        return max(scores)

    def covered(self, title, text):
        return bool(text.strip() and self.score(title, text))


def aligned_prefixes(topic, synonyms, keys):
    """Align X+A and Y+A by an independent anchor. X and Y count as one hit."""
    first = next((word for word in keys if topic.startswith(word)), None)
    if not first:
        return ()
    anchor = next((word for word in keys if word != first and topic[len(first):].startswith(word)), None)
    if not anchor:
        return ()
    aliases = []
    for phrase in synonyms:
        prefix, separator, _ = phrase.partition(anchor)
        if separator and 2 <= len(prefix) <= 12 and prefix not in keys:
            aliases.append(prefix)
    return tuple(distinct(aliases))


def plan(rules):
    result = []
    for raw in rules:
        if isinstance(raw, str):
            raw = RuleTerms(topic=raw)
        topic = next(distinct([raw.topic]), None)
        if not topic:
            continue
        synonyms = list(distinct([topic, *raw.synonyms]))[1:3]
        terms = list(distinct([topic, *synonyms, *raw.keywords[:10]]))[1 + len(synonyms):]
        # Two overlapping fragments of a single word are not independent evidence.
        keys = [t for t in terms if not any(t.casefold() in u.casefold() for u in terms if t != u)]
        aliases = aligned_prefixes(topic, synonyms, keys)
        rule = Rule(topic, tuple(synonyms), tuple(keys[:3]) if len(keys) >= 2 else (), aliases)
        if rule not in result:
            result.append(rule)
    return result


def rank_pages(needs, pages, details):
    ranked = []
    for key, page in pages.items():
        if not page:
            continue
        title, text = details(key)
        scores = [n.score(title, text) for n in needs]
        if any(scores):
            ranked.append((key, scores))
    chosen = []
    uncovered = set(range(len(needs)))
    while ranked and len(chosen) < MAX_RESULTS:
        best = max(ranked, key=lambda pair: (
            sum(pair[1][i] for i in uncovered), max(pair[1]), sum(pair[1]),
            pages[pair[0]].get("page_type") == "concept"))
        ranked.remove(best)
        chosen.append(best[0])
        uncovered.difference_update(i for i, score in enumerate(best[1]) if score)
    return chosen


def excerpt(title, text, needs, previous, count):
    """Rank intact scoped passages locally. Keep per-topic room for later pages."""
    terms = [term for need in needs for term in need.terms]
    windows = passage_windows(text, terms)
    def score(window):
        scope, body = window
        return max(n.score("", body) * 2 + n.score(title, " ".join((*scope, body))) for n in needs)

    used = encoded_size(previous)
    limit = min(PAGE_BYTES, (TOTAL_BYTES - used) // count - 1)
    kept = {}
    available = limit - encoded_size({"title": title, "content": ""})
    for i, (scope, body) in sorted(enumerate(windows), key=lambda item: -score(item[1])):
        entry = "\n".join((*scope, body))
        cost = encoded_size(entry) - 2 + (4 if kept else 0)
        if cost <= available:
            kept[i] = entry
            available -= cost
        if available <= 4:
            break
    return "\n\n".join(kept[i] for i in sorted(kept)), len(kept) < len(windows)
