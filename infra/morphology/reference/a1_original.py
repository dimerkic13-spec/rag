import re
from collections import Counter


class JiebaKeywordTableHandler:

    STOPWORDS = set("""
        и в во на с со к ко у о об обо от до
        по за из для при над под не ни а но
        или это этот эта эти то что как
        какой какая какое какие где когда
        почему чем чего кто ли же бы
        the a an is are of to for in on and
    """.split())

    def __init__(self):
        pass

    def extract_keywords(
        self,
        text: str,
        max_keywords_per_chunk: int | None = 10
    ) -> set[str]:

        normalized = text.casefold().replace("ё", "е")

        tokens = re.findall(r"[^\W_]+", normalized)

        tokens = [
            token for token in tokens
            if token not in self.STOPWORDS
            and (len(token) >= 2 or token.isdigit())
        ]

        frequencies = Counter(tokens)

        ranked = sorted(
            frequencies,
            key=lambda token: (
                -frequencies[token],
                -int(any(c.isdigit() for c in token))
            )
        )

        if max_keywords_per_chunk is not None:
            ranked = ranked[:max_keywords_per_chunk]

        return set(ranked)

