"""A Bayesian network over node values, sampled exactly under conditions.

The data's networks are BrowserForge's: each node has parents and a conditional probability table
that nests one level per parent, {"deeper": {parent value: table}, "skip": table}, "skip" standing
for every parent value without a branch of its own. Here values are interned (a node's values are
its `values` list, everything else refers to them by index), and the tables become `Table`s.

Sampling under conditions is exact. A condition restricts a node to some of its values; the sample
is drawn from the network's distribution given that every condition holds, P(nodes | conditions),
not by drawing parents first and backtracking when a child cannot satisfy its condition, which
over-weights parents that rarely lead to the condition (what BrowserForge 1 and its backtracking
did). The conditioned nodes and their ancestors are drawn in order, each weighted by the
probability that the rest of the conditions can still hold (`_Plan.beta`, recursive conditioning
memoised on the frontier of earlier nodes later ones depend on); every other node is then drawn
forward from its parents, which conditions cannot affect.

Every loop runs in the order of a node's `values`, so with the same seed the TypeScript twin
(network.ts) makes the same draws and computes the same probabilities.
"""

from collections import OrderedDict
from typing import Any, Dict, FrozenSet, Iterable, List, Optional, Sequence, Tuple

from .errors import DataError, RestrictiveConstraints
from .rng import Rng
from .values import decode

# node index -> allowed value indices
Evidence = Dict[int, FrozenSet[int]]


class Table:
    """One level of a conditional probability table.

    A leaf holds the distribution: value indices in `values` order and their probabilities. An
    inner level branches on the next parent's value index (`deeper`), falling back to `skip`.
    """

    __slots__ = ('idx', 'p', 'deeper', 'skip')

    def __init__(
        self,
        idx: Optional[List[int]] = None,
        p: Optional[List[float]] = None,
        deeper: Optional[Dict[int, 'Table']] = None,
        skip: Optional['Table'] = None,
    ) -> None:
        self.idx = idx
        self.p = p
        self.deeper = deeper
        self.skip = skip

    @property
    def is_leaf(self) -> bool:
        return self.idx is not None


class Node:
    __slots__ = ('name', 'index', 'parents', 'values', 'table', '_decoded', '_lookup')

    def __init__(self, name: str, index: int, parents: List[int], values: List[str], table: Table) -> None:
        self.name = name
        self.index = index
        self.parents = parents
        self.values = values
        self.table = table
        self._decoded: Optional[List[Any]] = None
        self._lookup: Optional[Dict[str, int]] = None

    def decoded(self, i: int) -> Any:
        return self.decoded_values()[i]

    def decoded_values(self) -> List[Any]:
        if self._decoded is None:
            self._decoded = [decode(v) for v in self.values]
        return self._decoded

    def index_of(self, encoded: str) -> Optional[int]:
        if self._lookup is None:
            self._lookup = {v: i for i, v in enumerate(self.values)}
        return self._lookup.get(encoded)


class Network:
    """A network loaded from BrowserForge's JSON or from the compact form `to_compact` writes."""

    def __init__(self, nodes: List[Node]) -> None:
        self.nodes = nodes
        self.by_name = {n.name: n for n in nodes}
        self._plans: 'OrderedDict[Any, _Plan]' = OrderedDict()

    # Loading ------------------------------------------------------------------------------------

    @classmethod
    def from_browserforge(cls, definition: Dict[str, Any]) -> 'Network':
        """From BrowserForge's {"nodes": [{name, parentNames, possibleValues, conditionalProbabilities}]}."""
        nodes: List[Node] = []
        by_name: Dict[str, Node] = {}
        for i, d in enumerate(_nodes_of(definition)):
            name = d['name']
            parents = [by_name[p] for p in d.get('parentNames') or ()]  # earlier nodes only
            values = list(d.get('possibleValues') or ())
            index = {v: j for j, v in enumerate(values)}

            def intern(v: str, index: Dict[str, int] = index, values: List[str] = values) -> int:
                if v not in index:  # a table value possibleValues missed
                    index[v] = len(values)
                    values.append(v)
                return index[v]

            table = _intern_table(d.get('conditionalProbabilities') or {}, parents, 0, intern)
            node = Node(name, i, [p.index for p in parents], values, table)
            nodes.append(node)
            by_name[name] = node
        return cls(nodes)

    @classmethod
    def from_compact(cls, data: Dict[str, Any]) -> 'Network':
        if data.get('format') != COMPACT_FORMAT:
            raise DataError(f'unknown network format {data.get("format")!r}, expected {COMPACT_FORMAT}')
        nodes: List[Node] = []
        names: Dict[str, int] = {}
        for i, d in enumerate(data['nodes']):
            parents = [names[p] for p in d['parents']]
            nodes.append(Node(d['name'], i, parents, list(d['values']), _table_from_compact(d['cpt'])))
            names[d['name']] = i
        return cls(nodes)

    def to_compact(self) -> Dict[str, Any]:
        return {
            'format': COMPACT_FORMAT,
            'nodes': [
                {
                    'name': n.name,
                    'parents': [self.nodes[p].name for p in n.parents],
                    'values': n.values,
                    'cpt': _table_to_compact(n.table),
                }
                for n in self.nodes
            ],
        }

    def add_node(self, name: str, parents: Sequence[str], values: List[str], table: Table) -> Node:
        node = Node(name, len(self.nodes), [self.by_name[p].index for p in parents], values, table)
        self.nodes.append(node)
        self.by_name[name] = node
        return node

    def replace_node(self, node: Node) -> None:
        """Replace a node in place while preserving indices used by downstream tables."""
        self.nodes[node.index] = node
        self.by_name[node.name] = node
        self._plans.clear()

    # Sampling ------------------------------------------------------------------------------------

    def lookup(self, node: Node, assignment: List[int]) -> Optional[Table]:
        """The node's distribution given its parents' values in `assignment` (None: no distribution)."""
        table: Optional[Table] = node.table
        for parent in node.parents:
            if table is None or table.is_leaf:
                break
            branch = table.deeper.get(assignment[parent]) if table.deeper else None
            table = branch if branch is not None else table.skip
        if table is None or not table.is_leaf:
            return None
        return table

    def sample(self, rng: Rng, evidence: Optional[Evidence] = None) -> List[int]:
        """One draw from P(nodes | evidence), as a value index per node."""
        assignment = [-1] * len(self.nodes)
        if evidence:
            self.plan(evidence).sample(rng, assignment)
        for node in self.nodes:
            if assignment[node.index] >= 0:
                continue
            table = self.lookup(node, assignment)
            if table is None:
                raise DataError(f"{node.name} has no distribution for its parents' values")
            assignment[node.index] = table.idx[_draw(rng, table.p)]
        return assignment

    def probability(self, evidence: Evidence) -> float:
        """P(evidence): the share of the network's devices that meet every condition."""
        return self.plan(evidence).total() if evidence else 1.0

    def trace(self, target: Node, evidence: Optional[Evidence] = None) -> List[Tuple[int, float]]:
        """P(target | evidence) as (value index, probability), most probable first."""
        plan = self.plan(evidence or {}, target.index)
        masses = plan.target_masses()
        total = 0.0
        for mass in masses.values():
            total += mass
        if total <= 0:
            raise RestrictiveConstraints('No device in the data meets these conditions.')
        out = [(v, m / total) for v, m in masses.items() if m > 0]
        out.sort(key=lambda vp: (-vp[1], vp[0]))
        return out

    def plan(self, evidence: Evidence, target: int = -1) -> '_Plan':
        key = (tuple(sorted(evidence.items())), target)
        plan = self._plans.get(key)
        if plan is None:
            plan = _Plan(self, evidence, target)
            self._plans[key] = plan
            if len(self._plans) > 64:
                self._plans.popitem(last=False)
        else:
            self._plans.move_to_end(key)
        return plan


COMPACT_FORMAT = 'browserforge-network/1'


class _Plan:
    """Exact inference for one set of evidence (and, for trace, one target node).

    `order` is the evidence's (and target's) nodes with all their ancestors, in network order.
    `beta(i)` = P(the evidence on order[i:] | the values of order[:i]), which depends only on
    `keys[i]`, the earlier nodes some node from i on has as a parent; it is memoised on them.
    """

    def __init__(self, network: Network, evidence: Evidence, target: int) -> None:
        self.network = network
        self.evidence = evidence
        wanted = set(evidence)
        if target >= 0:
            wanted.add(target)
        closure = set()
        stack = list(wanted)
        while stack:
            i = stack.pop()
            if i in closure:
                continue
            closure.add(i)
            stack.extend(network.nodes[i].parents)
        self.order = sorted(closure)
        self.target_pos = self.order.index(target) if target >= 0 else -1
        n = len(self.order)
        self.keys: List[Tuple[int, ...]] = []
        for i in range(n + 1):
            later_parents = {p for node in self.order[i:] for p in network.nodes[node].parents}
            self.keys.append(tuple(node for node in self.order[:i] if node in later_parents))
        self.memo: List[Dict[Tuple[int, ...], float]] = [{} for _ in range(n + 1)]
        self.target_memo: List[Dict[Tuple[int, ...], Dict[int, float]]] = [{} for _ in range(n + 1)]

    def _choices(self, i: int, assignment: List[int]) -> Iterable[Tuple[int, float]]:
        node = self.network.nodes[self.order[i]]
        table = self.network.lookup(node, assignment)
        if table is None:
            return ()
        allowed = self.evidence.get(node.index)
        if allowed is None:
            return zip(table.idx, table.p)
        return ((v, p) for v, p in zip(table.idx, table.p) if v in allowed)

    def beta(self, i: int, assignment: List[int]) -> float:
        if i == len(self.order):
            return 1.0
        key = tuple(assignment[k] for k in self.keys[i])
        memo = self.memo[i]
        cached = memo.get(key)
        if cached is not None:
            return cached
        node = self.order[i]
        total = 0.0
        for v, p in self._choices(i, assignment):
            assignment[node] = v
            total += p * self.beta(i + 1, assignment)
        assignment[node] = -1
        memo[key] = total
        return total

    def total(self) -> float:
        return self.beta(0, [-1] * len(self.network.nodes))

    def sample(self, rng: Rng, assignment: List[int]) -> None:
        if self.beta(0, assignment) <= 0:
            raise RestrictiveConstraints('No device in the data meets these conditions.')
        for i, node in enumerate(self.order):
            values: List[int] = []
            weights: List[float] = []
            for v, p in self._choices(i, assignment):
                assignment[node] = v
                values.append(v)
                weights.append(p * self.beta(i + 1, assignment))
            assignment[node] = values[_draw(rng, weights)]

    def target_masses(self) -> Dict[int, float]:
        return self._target(0, [-1] * len(self.network.nodes))

    def _target(self, i: int, assignment: List[int]) -> Dict[int, float]:
        """{target value: P(target value, the evidence on order[i:] | order[:i])}, for i <= target."""
        key = tuple(assignment[k] for k in self.keys[i])
        memo = self.target_memo[i]
        cached = memo.get(key)
        if cached is not None:
            return cached
        node = self.order[i]
        out: Dict[int, float] = {}
        for v, p in self._choices(i, assignment):
            assignment[node] = v
            if i == self.target_pos:
                out[v] = out.get(v, 0.0) + p * self.beta(i + 1, assignment)
            else:
                for t, mass in self._target(i + 1, assignment).items():
                    out[t] = out.get(t, 0.0) + p * mass
        assignment[node] = -1
        memo[key] = out
        return out


def _draw(rng: Rng, weights: Sequence[float]) -> int:
    """An index drawn with probability proportional to its weight (zero weights never drawn)."""
    total = 0.0
    for w in weights:
        total += w
    if total <= 0:
        raise RestrictiveConstraints('No device in the data meets these conditions.')
    point = rng.random() * total
    last = -1
    for i, w in enumerate(weights):
        if w <= 0:
            continue
        last = i
        point -= w
        if point < 0:
            return i
    return last  # rounding left a sliver past the last weight


def _nodes_of(definition: Dict[str, Any]) -> List[Dict[str, Any]]:
    nodes = definition.get('nodes')
    if not isinstance(nodes, list) or not nodes:
        raise DataError('network definition has no nodes')
    return nodes


def _intern_table(raw: Dict[str, Any], parents: List[Node], depth: int, intern: Any) -> Table:
    if 'deeper' in raw or 'skip' in raw:
        parent = parents[depth] if depth < len(parents) else None
        deeper: Dict[int, Table] = {}
        if parent is not None:
            for value, sub in (raw.get('deeper') or {}).items():
                j = parent.index_of(value)
                if j is not None:  # a branch for a value the parent never takes is unreachable
                    deeper[j] = _intern_table(sub, parents, depth + 1, intern)
        skip = raw.get('skip')
        return Table(deeper=deeper, skip=_intern_table(skip, parents, depth + 1, intern) if skip else None)
    pairs = sorted((intern(v), float(p)) for v, p in raw.items() if p > 0)
    return Table(idx=[v for v, _ in pairs], p=[p for _, p in pairs])


def _table_to_compact(table: Table) -> Dict[str, Any]:
    if table.is_leaf:
        return {'v': table.idx, 'p': table.p}
    out: Dict[str, Any] = {'d': {str(k): _table_to_compact(t) for k, t in (table.deeper or {}).items()}}
    if table.skip is not None:
        out['s'] = _table_to_compact(table.skip)
    return out


def _table_from_compact(data: Dict[str, Any]) -> Table:
    if 'v' in data:
        return Table(idx=[int(v) for v in data['v']], p=[float(p) for p in data['p']])
    return Table(
        deeper={int(k): _table_from_compact(t) for k, t in data.get('d', {}).items()},
        skip=_table_from_compact(data['s']) if 's' in data else None,
    )
