"""Russian keyword handler for the isolated Dify 1.9.2 experiment."""
import os
import re
from collections import Counter
from functools import lru_cache

DEFAULT_TERMS = "скзи,сзи,гост,криптопро,gigachat,windows,ipv4,ipv6"
STOP = set("и в во из к с со на какой какая какое какие как для ли что чего сколько по после".split())
NEGATIONS = {"не", "ни", "без"}
# Order matters: consume identifiers before any constituent words or numbers.
ATOM = r'''(?:["“](?:[a-z]:\\|/)[^"”\n]+["”]|(?:[a-z]:\\|\\\\|/)[^\s,;"”!?]+|(?:[\da-f]{0,4}:){2,}[\da-f:]*|tls\s+\d+(?:\.\d+)+|[\w]+(?:[.-][\w]+)+)'''


@lru_cache(maxsize=1)
def analyzer():
    import pymorphy3
    return pymorphy3.MorphAnalyzer()


@lru_cache(maxsize=16384)
def lemma(word):
    return analyzer().parse(word)[0].normal_form.replace("ё", "е")


@lru_cache(maxsize=1)
def stemmer():
    from nltk.stem.snowball import RussianStemmer
    return RussianStemmer()


@lru_cache(maxsize=32)
def tokenizer(terms):
    names = "|".join(re.escape(term) for term in sorted(terms, key=lambda x: (-len(x), x)))
    return re.compile(rf"(?P<atom>{ATOM}|(?<!\w)(?:{names})(?![\w.-]))|(?P<word>\w+)")


class JiebaKeywordTableHandler:
    def __init__(self, mode=None, protected=(), strategy=None, aliases=None):
        self.mode = mode or os.environ.get("RAG_MORPH_MODE", "C")
        self.strategy = strategy or os.environ.get("RAG_KEY_LIMIT", "priority")
        if self.mode not in {"B", "C", "lemmas"} or self.strategy not in {"priority", "frequency"}:
            raise ValueError("Unsupported morphology mode or key selection strategy")
        # Administrator-reviewed derivations apply only to normalized Russian words.
        pairs = os.environ.get("RAG_MORPH_ALIASES", "") if aliases is None else aliases
        self.aliases = {}
        for pair in filter(None, pairs.casefold().replace("ё", "е").split(",")):
            if not re.fullmatch(r"[а-я]+=[а-я]+", pair):
                raise ValueError("Expected comma-separated lemma=additional_key pairs")
            source, extra = pair.split("=")
            self.aliases[source] = extra
        words = DEFAULT_TERMS.split(",") + os.environ.get("RAG_PROTECTED_TERMS", "").split(",") + list(protected)
        self.pattern = tokenizer(tuple(sorted({w.strip().casefold().replace("ё", "е") for w in words if w.strip()})))

    def extract_keywords(self, text: str, max_keywords_per_chunk: int | None = 10) -> set[str]:
        counts = Counter()
        priority = {}
        # RetrievalService escapes ASCII quotes on the query path.
        normalized = text.casefold().replace("ё", "е").replace(chr(92) + '"', '"')
        for match in self.pattern.finditer(normalized):
            raw = match.group().strip('"“”').rstrip(".,;!?")
            if not raw or raw in STOP:
                continue
            if match.lastgroup == "atom" or raw.isdecimal() or raw in NEGATIONS:
                forms = [(raw, 0)]
            elif re.fullmatch("[а-я]+", raw):
                normal = stemmer().stem(raw) if self.mode == "B" else lemma(raw)
                forms = [(normal, 1)]
                if normal in self.aliases and self.aliases[normal] not in {raw, normal}:
                    forms.append((self.aliases[normal], 2))
                if self.mode != "lemmas" and raw != normal:
                    forms.append((raw, 2))
            else:
                forms = [(raw, 1)]
            for key, tier in forms:
                counts[key] += 1
                priority[key] = min(priority.get(key, tier), tier)
        if self.strategy == "priority":
            ranked = sorted(counts, key=lambda key: (priority[key], -counts[key], key))
        else:
            ranked = sorted(counts, key=lambda key: (-counts[key], priority[key], key))
        limit = None if max_keywords_per_chunk is None else max(0, max_keywords_per_chunk)
        return set(ranked[:limit])
