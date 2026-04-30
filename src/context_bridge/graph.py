"""Static reference graph and personalized PageRank scoring."""

from __future__ import annotations

from dataclasses import dataclass

import networkx as nx

from .symbols import Tag, split_symbol_terms


@dataclass(frozen=True)
class GraphScores:
    graph: nx.DiGraph
    symbol_scores: dict[str, float]
    file_scores: dict[str, float]
    referenced_by: dict[str, tuple[str, ...]]


def build_reference_graph(tags: list[Tag]) -> nx.DiGraph:
    graph = nx.DiGraph()
    definitions_by_name: dict[str, list[Tag]] = {}
    for tag in tags:
        if tag.is_definition:
            node = symbol_node(tag)
            graph.add_node(node, path=tag.path, name=tag.name, kind=tag.kind, line=tag.line)
            definitions_by_name.setdefault(tag.name.lower(), []).append(tag)
    for tag in tags:
        if tag.is_definition:
            continue
        ref_node = f"ref:{tag.path}:{tag.line}:{tag.name}"
        graph.add_node(ref_node, path=tag.path, name=tag.name, kind="reference", line=tag.line)
        for definition in definitions_by_name.get(tag.name.lower(), []):
            def_node = symbol_node(definition)
            graph.add_edge(ref_node, def_node)
            graph.add_edge(def_node, ref_node)
    return graph


def personalized_pagerank(graph: nx.DiGraph, seeds: set[str], alpha: float = 0.85) -> dict[str, float]:
    if graph.number_of_nodes() == 0:
        return {}
    personalization = {}
    seed_nodes = [node for node, data in graph.nodes(data=True) if str(data.get("name", "")).lower() in seeds]
    if not seed_nodes:
        for node in graph.nodes:
            personalization[node] = 1.0
    else:
        for node in graph.nodes:
            personalization[node] = 1.0 if node in seed_nodes else 0.0
    try:
        return nx.pagerank(graph, alpha=alpha, personalization=personalization)
    except Exception:
        uniform = 1.0 / max(1, graph.number_of_nodes())
        return {node: uniform for node in graph.nodes}


def score_tags(tags: list[Tag], query: str) -> GraphScores:
    graph = build_reference_graph(tags)
    terms = split_symbol_terms(query)
    rank = personalized_pagerank(graph, terms)
    file_scores: dict[str, float] = {}
    symbol_scores: dict[str, float] = {}
    referenced_by: dict[str, set[str]] = {}
    for tag in tags:
        if not tag.is_definition:
            continue
        node = symbol_node(tag)
        score = rank.get(node, 0.0)
        name_terms = split_symbol_terms(tag.name)
        if terms.intersection(name_terms):
            score += 0.1
        path_terms = split_symbol_terms(tag.path)
        if terms.intersection(path_terms):
            score += 0.05
        symbol_scores[node] = score
        file_scores[tag.path] = max(file_scores.get(tag.path, 0.0), score)
        callers: set[str] = set()
        for predecessor in graph.predecessors(node):
            data = graph.nodes[predecessor]
            path = str(data.get("path", ""))
            if path and path != tag.path:
                callers.add(path)
        referenced_by[node] = callers
    return GraphScores(
        graph=graph,
        symbol_scores=symbol_scores,
        file_scores=file_scores,
        referenced_by={key: tuple(sorted(value)[:5]) for key, value in referenced_by.items()},
    )


def symbol_node(tag: Tag) -> str:
    return f"def:{tag.path}:{tag.line}:{tag.name}"
