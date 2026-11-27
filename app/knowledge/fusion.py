def reciprocal_rank_fusion(rankings, k=60):
    """Merge several ranked lists of ids into one.

    Each id gets 1 / (k + rank) from every list it appears in. Only ranks are
    used, not raw scores, which is why it works for mixing BM25 scores
    (any size) with cosine similarities (0 to 1).
    """
    scores = {}
    for ranking in rankings:
        for rank, item_id in enumerate(ranking, start=1):
            scores[item_id] = scores.get(item_id, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda x: x[1], reverse=True)
