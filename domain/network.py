"""Directed exposure-network diagnostics for StabilityGrid."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Set


def _strong_components(node_ids: List[str], adjacency: Dict[str, List[str]]) -> List[List[str]]:
    index = 0
    indices = {}
    lowlinks = {}
    stack = []
    on_stack = set()
    components = []

    def visit(node: str) -> None:
        nonlocal index
        indices[node] = index
        lowlinks[node] = index
        index += 1
        stack.append(node)
        on_stack.add(node)
        for neighbor in adjacency.get(node, []):
            if neighbor not in indices:
                visit(neighbor)
                lowlinks[node] = min(lowlinks[node], lowlinks[neighbor])
            elif neighbor in on_stack:
                lowlinks[node] = min(lowlinks[node], indices[neighbor])
        if lowlinks[node] == indices[node]:
            component = []
            while stack:
                member = stack.pop()
                on_stack.remove(member)
                component.append(member)
                if member == node:
                    break
            components.append(sorted(component))

    for node in node_ids:
        if node not in indices:
            visit(node)
    return sorted(components, key=lambda item: (-len(item), item))


def _impact_rank(node_ids: List[str], exposures: List[Dict[str, Any]]) -> Dict[str, float]:
    """PageRank-like score along the default-loss transmission direction.

    A borrower's default transmits to its lenders, so the analytical edge is
    borrower -> lender even though the source CSV records lender -> borrower.
    """

    if not node_ids:
        return {}
    transmitted = {node: [] for node in node_ids}
    totals = {node: 0.0 for node in node_ids}
    for edge in exposures:
        borrower = str(edge["borrower_id"])
        lender = str(edge["lender_id"])
        weight = max(0.0, float(edge.get("amount") or 0.0) * float(edge.get("lgd") or 0.0))
        transmitted[borrower].append((lender, weight))
        totals[borrower] += weight
    count = float(len(node_ids))
    rank = {node: 1.0 / count for node in node_ids}
    damping = 0.85
    for _ in range(40):
        next_rank = {node: (1.0 - damping) / count for node in node_ids}
        dangling = sum(rank[node] for node in node_ids if totals[node] <= 0.0)
        for node in node_ids:
            if totals[node] <= 0.0:
                continue
            for target, weight in transmitted[node]:
                next_rank[target] += damping * rank[node] * weight / totals[node]
        share = damping * dangling / count
        for node in node_ids:
            next_rank[node] += share
        rank = next_rank
    return rank


def compute_network_metrics(
    institutions: List[Dict[str, Any]],
    exposures: List[Dict[str, Any]],
    state_rows: List[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    node_ids = sorted(str(item["id"]) for item in institutions)
    ordered_exposures = sorted(
        exposures,
        key=lambda item: (
            str(item.get("lender_id") or ""), str(item.get("borrower_id") or ""),
            str(item.get("instrument") or ""), float(item.get("amount") or 0.0),
        ),
    )
    total_assets = math.fsum(float(item.get("total_assets") or 0.0) for item in institutions) or 1.0
    total_exposure = math.fsum(float(item.get("amount") or 0.0) for item in ordered_exposures)
    lending = {node: 0.0 for node in node_ids}
    borrowing = {node: 0.0 for node in node_ids}
    counterparties = {node: set() for node in node_ids}  # type: Dict[str, Set[str]]
    adjacency = {node: [] for node in node_ids}
    for edge in ordered_exposures:
        lender = str(edge["lender_id"])
        borrower = str(edge["borrower_id"])
        amount = float(edge.get("amount") or 0.0)
        lending[lender] += amount
        borrowing[borrower] += amount
        counterparties[lender].add(borrower)
        counterparties[borrower].add(lender)
        adjacency[lender].append(borrower)
    impact_rank = _impact_rank(node_ids, ordered_exposures)
    asset_by_id = {str(item["id"]): float(item.get("total_assets") or 0.0) for item in institutions}
    loss_by_id = {str(item["id"]): float(item.get("counterparty_loss") or 0.0) for item in (state_rows or [])}
    denominator = total_exposure or 1.0
    centrality = []
    for node in node_ids:
        score = (
            0.30 * asset_by_id[node] / total_assets
            + 0.25 * lending[node] / denominator
            + 0.25 * borrowing[node] / denominator
            + 0.20 * impact_rank.get(node, 0.0)
        )
        centrality.append({
            "id": node,
            "lending": round(lending[node], 6),
            "borrowing": round(borrowing[node], 6),
            "counterparty_count": len(counterparties[node]),
            "impact_rank": round(impact_rank.get(node, 0.0), 8),
            "systemic_score": round(score, 8),
            "realized_counterparty_loss": round(loss_by_id.get(node, 0.0), 6),
        })
    centrality.sort(key=lambda item: (-item["systemic_score"], item["id"]))
    possible = len(node_ids) * max(0, len(node_ids) - 1)
    unique_pairs = {(str(item["lender_id"]), str(item["borrower_id"])) for item in ordered_exposures}
    lender_shares = [value / denominator for value in lending.values()] if total_exposure else []
    components = _strong_components(node_ids, adjacency)
    return {
        "node_count": len(node_ids),
        "edge_count": len(ordered_exposures),
        "unique_directed_pair_count": len(unique_pairs),
        "total_exposure": round(total_exposure, 6),
        "density": round(len(unique_pairs) / float(possible), 6) if possible else 0.0,
        "lending_concentration_hhi": round(sum(share * share for share in lender_shares), 8),
        "strongly_connected_components": components,
        "largest_scc_size": max([len(item) for item in components] or [0]),
        "centrality": centrality,
        "critical_nodes": centrality[: min(5, len(centrality))],
        "edges": ordered_exposures,
    }
