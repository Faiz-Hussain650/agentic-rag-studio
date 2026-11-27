"""
Plain Okapi BM25, no extra library needed.

Embeddings are good at meaning ("time off" ~ "vacation") but bad at exact
tokens like "v4.2.1" or "AR2". BM25 is the other way round, so the retriever
uses both.
"""

import math
import re
from collections import Counter

STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "have", "how",
    "in", "is", "it", "its", "of", "on", "or", "that", "the", "this", "to", "was", "what",
    "when", "where", "which", "who", "why", "will", "with", "do", "does", "did", "our", "we",
    "you", "your", "i", "me", "my", "can", "about",
}

# keeps things like "4.2.1", "atlas-r2" and "low_battery_threshold" as one token
TOKEN_RE = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*")


def tokenize(text):
    tokens = []
    for token in TOKEN_RE.findall(text.lower()):
        if token in STOP_WORDS:
            continue
        tokens.append(token)
        # also add the parts, so "atlas r2" still matches "atlas-r2"
        if any(c in token for c in "._-"):
            for part in re.split(r"[._-]", token):
                if part and part not in STOP_WORDS:
                    tokens.append(part)
    return tokens


class BM25Index:
    def __init__(self, k1=1.5, b=0.75):
        self.k1 = k1
        self.b = b
        self.ids = []
        self.term_freqs = []
        self.doc_lengths = []
        self.idf = {}
        self.avg_length = 0.0

    def __len__(self):
        return len(self.ids)

    def build(self, ids, texts):
        self.ids = list(ids)
        self.term_freqs = [Counter(tokenize(t)) for t in texts]
        self.doc_lengths = [sum(tf.values()) for tf in self.term_freqs]
        if self.doc_lengths:
            self.avg_length = sum(self.doc_lengths) / len(self.doc_lengths)

        doc_freq = Counter()
        for tf in self.term_freqs:
            doc_freq.update(tf.keys())

        n = len(self.ids)
        self.idf = {term: math.log(1 + (n - df + 0.5) / (df + 0.5)) for term, df in doc_freq.items()}
        return self

    def score(self, query):
        terms = tokenize(query)
        scores = [0.0] * len(self.ids)
        if not terms:
            return scores

        for i, tf in enumerate(self.term_freqs):
            norm = self.k1 * (1 - self.b + self.b * self.doc_lengths[i] / (self.avg_length or 1))
            total = 0.0
            for term in terms:
                freq = tf.get(term, 0)
                if freq:
                    total += self.idf.get(term, 0) * freq * (self.k1 + 1) / (freq + norm)
            scores[i] = total
        return scores

    def search(self, query, top_k=10):
        scores = self.score(query)
        order = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
        return [(self.ids[i], scores[i]) for i in order[:top_k] if scores[i] > 0]
