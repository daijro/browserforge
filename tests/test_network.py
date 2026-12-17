"""Exact inference and sampling on a small network, checked against brute-force enumeration."""

import itertools
import math
from collections import Counter
from typing import Dict, FrozenSet, List

import pytest

from browserforge import RestrictiveConstraints, Rng
from browserforge.core.network import Network, _draw

# A: root. B | A (a3 falls to skip). C | A, B (nested skips). D | C. E | B. F: root, independent.
DEFINITION = {
    'nodes': [
        {'name': 'A', 'parentNames': [], 'possibleValues': ['a1', 'a2', 'a3'],
         'conditionalProbabilities': {'a1': 0.3, 'a2': 0.5, 'a3': 0.2}},
        {'name': 'B', 'parentNames': ['A'], 'possibleValues': ['b1', 'b2'],
         'conditionalProbabilities': {
             'deeper': {'a1': {'b1': 0.9, 'b2': 0.1}, 'a2': {'b1': 0.2, 'b2': 0.8}},
             'skip': {'b1': 0.5, 'b2': 0.5}}},
        {'name': 'C', 'parentNames': ['A', 'B'], 'possibleValues': ['c1', 'c2', 'c3'],
         'conditionalProbabilities': {
             'deeper': {
                 'a1': {'deeper': {'b1': {'c1': 1.0}}, 'skip': {'c1': 0.5, 'c2': 0.5}},
                 'a2': {'deeper': {'b2': {'c2': 0.6, 'c3': 0.4}}, 'skip': {'c3': 1.0}}},
             'skip': {'c1': 0.1, 'c2': 0.2, 'c3': 0.7}}},
        {'name': 'D', 'parentNames': ['C'], 'possibleValues': ['d1', 'd2', 'd3'],
         'conditionalProbabilities': {'deeper': {
             'c1': {'d1': 0.5, 'd2': 0.5}, 'c2': {'d2': 1.0}, 'c3': {'d1': 0.3, 'd3': 0.7}}}},
        {'name': 'E', 'parentNames': ['B'], 'possibleValues': ['e1', 'e2'],
         'conditionalProbabilities': {'deeper': {'b1': {'e1': 0.4, 'e2': 0.6}, 'b2': {'e2': 1.0}}}},
        {'name': 'F', 'parentNames': [], 'possibleValues': ['f1', 'f2'],
         'conditionalProbabilities': {'f1': 0.25, 'f2': 0.75}},
    ]
}  # fmt: skip


@pytest.fixture(scope='module')
def net() -> Network:
    return Network.from_browserforge(DEFINITION)


def joint(net: Network) -> Dict[tuple, float]:
    """Every full assignment with its probability, by enumeration."""
    out: Dict[tuple, float] = {}

    def walk(i: int, assignment: List[int], p: float) -> None:
        if i == len(net.nodes):
            out[tuple(assignment)] = p
            return
        table = net.lookup(net.nodes[i], assignment)
        for v, q in zip(table.idx, table.p):
            assignment[i] = v
            walk(i + 1, assignment, p * q)
        assignment[i] = -1

    walk(0, [-1] * len(net.nodes), 1.0)
    return out


def ev(net: Network, **allowed: List[str]) -> Dict[int, FrozenSet[int]]:
    return {
        net.by_name[name].index: frozenset(net.by_name[name].values.index(v) for v in values)
        for name, values in allowed.items()
    }


EVIDENCE = [
    {},
    {'D': ['d1']},
    {'D': ['d2'], 'E': ['e2']},
    {'C': ['c3']},
    {'C': ['c1', 'c2'], 'F': ['f1']},
    {'E': ['e1'], 'D': ['d1', 'd3']},
    {'A': ['a3'], 'D': ['d3']},
]


def test_joint_sums_to_one(net):
    assert math.isclose(sum(joint(net).values()), 1.0)


@pytest.mark.parametrize('allowed', EVIDENCE)
def test_probability_is_exact(net, allowed):
    evidence = ev(net, **allowed)
    expected = sum(p for a, p in joint(net).items() if all(a[i] in s for i, s in evidence.items()))
    assert math.isclose(net.probability(evidence) if evidence else 1.0, expected, rel_tol=1e-12)


@pytest.mark.parametrize('allowed', EVIDENCE)
@pytest.mark.parametrize('target', list('ABCDEF'))
def test_trace_is_exact(net, allowed, target):
    evidence = ev(net, **allowed)
    node = net.by_name[target]
    matching = {a: p for a, p in joint(net).items() if all(a[i] in s for i, s in evidence.items())}
    total = sum(matching.values())
    expected: Dict[int, float] = {}
    for a, p in matching.items():
        expected[a[node.index]] = expected.get(a[node.index], 0.0) + p / total
    got = dict(net.trace(node, evidence))
    assert set(got) == {v for v, p in expected.items() if p > 0}
    for v, p in got.items():
        assert math.isclose(p, expected[v], rel_tol=1e-12)
    # most probable first
    probs = [p for _, p in net.trace(node, evidence)]
    assert probs == sorted(probs, reverse=True)


@pytest.mark.parametrize('allowed', EVIDENCE[1:5])
def test_conditional_sampling_matches_the_posterior(net, allowed):
    """Draws given evidence follow P(assignment | evidence): a chi-squared check on full assignments."""
    evidence = ev(net, **allowed)
    matching = {a: p for a, p in joint(net).items() if all(a[i] in s for i, s in evidence.items())}
    total = sum(matching.values())
    rng = Rng(12345)
    n = 20000
    counts = Counter(tuple(net.sample(rng, evidence)) for _ in range(n))
    assert set(counts) <= set(matching)
    chi2 = sum((counts.get(a, 0) - n * p / total) ** 2 / (n * p / total) for a, p in matching.items())
    dof = len(matching) - 1
    # far beyond the 99.9th percentile for these few degrees of freedom
    assert chi2 < dof + 6 * math.sqrt(2 * dof) + 10


def test_impossible_evidence(net):
    evidence = ev(net, A=['a1'], C=['c3'])
    assert net.probability(evidence) == 0
    with pytest.raises(RestrictiveConstraints):
        net.sample(Rng(1), evidence)
    with pytest.raises(RestrictiveConstraints):
        net.trace(net.by_name['D'], evidence)


def test_compact_round_trip(net):
    again = Network.from_compact(net.to_compact())
    assert joint(again) == joint(net)
    evidence = ev(net, D=['d1'])
    a, b = Rng(9), Rng(9)
    assert [net.sample(a, evidence) for _ in range(50)] == [again.sample(b, evidence) for _ in range(50)]


def test_rng_is_reproducible():
    assert [Rng(42).next_u32() for _ in range(3)] == [Rng(42).next_u32()] * 3
    r = Rng(2**53 - 1)
    xs = [r.random() for _ in range(1000)]
    assert all(0 <= x < 1 for x in xs)
    assert len(set(xs)) == 1000
    for bad in (-1, 2**53, 1.5, True):
        with pytest.raises(ValueError):
            Rng(bad)
    Rng()  # from the OS


def test_draw_skips_zero_weights():
    rng = Rng(3)
    picks = Counter(_draw(rng, [0.0, 1.0, 0.0, 3.0]) for _ in range(4000))
    assert set(picks) == {1, 3}
    assert 0.2 < picks[1] / 4000 < 0.3
    with pytest.raises(RestrictiveConstraints):
        _draw(rng, [0.0, 0.0])


def test_every_combination_of_two_nodes_agrees_with_enumeration(net):
    """Evidence on every pair of single values: probability() against the joint."""
    j = joint(net)
    for x, y in itertools.combinations(net.nodes, 2):
        for vx, vy in itertools.product(range(len(x.values)), range(len(y.values))):
            evidence = {x.index: frozenset([vx]), y.index: frozenset([vy])}
            expected = sum(p for a, p in j.items() if a[x.index] == vx and a[y.index] == vy)
            assert math.isclose(net.probability(evidence), expected, rel_tol=1e-12, abs_tol=1e-15)


def test_an_integer_past_2_53_decodes_as_the_double_a_browser_reads():
    from browserforge.core.values import decode

    value = decode('*STRINGIFIED*{"MAX_SERVER_WAIT_TIMEOUT":18446744073709552000,"n":30}')
    assert value == {'MAX_SERVER_WAIT_TIMEOUT': 2.0**64, 'n': 30}
    assert isinstance(value['MAX_SERVER_WAIT_TIMEOUT'], float) and isinstance(value['n'], int)
