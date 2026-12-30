"""
Rows where a variable is unbound, usually because of OPTIONAL.

Using an unbound variable is an error in SPARQL, which is not the same as
false. rdflib answers each query over the same graph and serves as the oracle.
"""

import pytest
from types import SimpleNamespace

import rdflib

from trustgraph.query.sparql.algebra import materialise, _term_key
from trustgraph.query.sparql.parser import (
    parse_sparql, rdflib_term_to_term, term_to_rdflib,
)

PREFIXES = """
PREFIX ex: <http://example.com/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
"""

GRAPH = rdflib.Graph().parse(format="turtle", data="""
@prefix ex: <http://example.com/> .
ex:a ex:name "Ann" ; ex:age 30 ; ex:nick "Annie" .
ex:b ex:name "Bob" ; ex:age 9 .
ex:c ex:name "Cem" .
""")


class Store:
    """In-memory triples service holding the triples of an rdflib graph."""

    def __init__(self, graph):
        self.triples = [
            tuple(rdflib_term_to_term(x) for x in t) for t in graph
        ]

    async def query_gen(self, s=None, p=None, o=None, limit=20, **kwargs):
        sent = 0
        for t in self.triples:
            if sent >= limit:
                return
            if all(
                q is None or _term_key(q) == _term_key(v)
                for q, v in zip((s, p, o), t)
            ):
                sent += 1
                yield SimpleNamespace(s=t[0], p=t[1], o=t[2])


async def run(query, limit=10000):
    parsed = parse_sparql(PREFIXES + query)
    solutions = await materialise(
        parsed.algebra, Store(GRAPH), collection="default", limit=limit,
    )
    return [
        tuple(
            term_to_rdflib(sol[v]).n3() if sol.get(v) is not None else None
            for v in parsed.variables
        )
        for sol in solutions
    ]


def oracle(query):
    """The same query answered by rdflib over the same graph."""
    return [
        tuple(None if x is None else x.n3() for x in row)
        for row in GRAPH.query(PREFIXES + query)
    ]


PEOPLE = """
    ?s ex:name ?n
    OPTIONAL { ?s ex:age ?age } OPTIONAL { ?s ex:nick ?nick }
"""


@pytest.mark.asyncio
@pytest.mark.parametrize("condition", [
    "!(?age > 20)",
    "!(?age = 30)",
    "!(?age > 20 && ?age < 40)",
    "!(?age > 20 || ?nick = 'x')",
    "?age > 20 || ?n = 'Cem'",
    "?age NOT IN (30)",
    "?age IN (30, 9)",
    "!REGEX(?nick, '^A')",
    "!CONTAINS(?nick, 'x')",
    "CONTAINS(?n, ?nick)",
    "STRSTARTS(?n, ?nick)",
    "STR(?nick) = ''",
    "!isIRI(?nick)",
    "!BOUND(?age)",
    "COALESCE(?age, 0) < 20",
])
async def test_filter_matches_rdflib(condition):
    query = f"SELECT ?s WHERE {{ {PEOPLE} FILTER({condition}) }}"
    assert sorted(await run(query)) == sorted(oracle(query))


@pytest.mark.asyncio
async def test_in_finds_a_match_after_an_unbound_item():
    query = f"SELECT ?s WHERE {{ {PEOPLE} FILTER(?n IN (?nick, 'Cem')) }}"
    assert await run(query) == [("<http://example.com/c>",)]


@pytest.mark.asyncio
@pytest.mark.parametrize("expression", [
    "COALESCE(STR(?nick), 'none')",
    "COALESCE(CONCAT('also ', ?nick), 'none')",
    "COALESCE(UCASE(?nick), 'none')",
    "COALESCE(STRLEN(?nick), 0)",
    "COALESCE(xsd:string(?age), 'none')",
    "IF(?age > 20, 'old', 'young')",
    "?age > 20",
])
async def test_expression_matches_rdflib(expression):
    query = f"SELECT ?s ({expression} AS ?x) WHERE {{ {PEOPLE} }}"
    rows = [
        tuple(x and x.replace("^^<http://www.w3.org/2001/XMLSchema#string>", "")
              for x in row)
        for row in oracle(query)
    ]
    assert sorted(await run(query), key=str) == sorted(rows, key=str)
