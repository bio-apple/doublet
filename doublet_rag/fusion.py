"""Weighted reciprocal rank fusion across retrieval branches."""

from __future__ import annotations


def fuse_branches(
    branches: list[tuple[str, list[dict], float]],
    k: int = 60,
) -> list[dict]:
    merged: dict[tuple, dict] = {}
    for name, hits, weight in branches:
        factor = float(weight)
        for rank, hit in enumerate(hits):
            key = (hit.get("filename"), hit.get("page"), hit.get("text"))
            slot = merged.get(key)
            if slot is None:
                slot = dict(hit)
                slot["fused"] = 0.0
                slot["branches"] = []
                merged[key] = slot
            slot["fused"] += factor / (k + rank)
            slot["branches"].append({"branch": name, "rank": rank, "score": hit.get("score")})
    return sorted(merged.values(), key=lambda item: item["fused"], reverse=True)
