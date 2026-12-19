import { DataError, RestrictiveConstraints } from "./errors.js";
import { Rng } from "./rng.js";
import { decode, type Value } from "./values.js";

export type Evidence = Map<number, ReadonlySet<number>>;
export type Leaf = { v: number[]; p: number[] };
export type Table = Leaf | { d: Record<number, Table>; s?: Table };

type Definition = {
	format: string;
	nodes: { name: string; parents: string[]; values: string[]; cpt: Table }[];
	/** The font-group catalogue of a format-3 release (fonts.ts); not part of the network. */
	fontGroups?: unknown;
};

type RawDefinition = {
	fontGroups?: unknown;
	nodes: {
		name: string;
		parentNames?: string[];
		possibleValues?: string[];
		conditionalProbabilities?: RawTable;
	}[];
};

interface RawTable {
	[key: string]: number | RawTable | undefined;
}

const NO_MATCH = "No device in the data meets these conditions.";

export class Node {
	private decoded?: Value[];

	constructor(
		readonly name: string,
		readonly index: number,
		readonly parents: number[],
		readonly values: string[],
		readonly table: Table,
	) {}

	decodedValues(): Value[] {
		return (this.decoded ??= this.values.map(decode));
	}
}

export class Network {
	readonly nodes: Node[] = [];
	readonly byName = new Map<string, Node>();
	private readonly plans = new Map<string, Plan>();

	addNode(
		name: string,
		parents: string[],
		values: string[],
		table: Table,
	): Node {
		if (this.byName.has(name))
			throw new DataError(`Duplicate network node ${name}`);
		const parentIndexes = parents.map((parent) => {
			const node = this.byName.get(parent);
			if (!node)
				throw new DataError(`Missing parent ${parent} for node ${name}`);
			return node.index;
		});
		const node = new Node(
			name,
			this.nodes.length,
			parentIndexes,
			values,
			table,
		);
		this.nodes.push(node);
		this.byName.set(name, node);
		return node;
	}

	/** Replace a node in place while preserving indices used by downstream tables. */
	replaceNode(node: Node): void {
		this.nodes[node.index] = node;
		this.byName.set(node.name, node);
		this.plans.clear();
	}

	static fromCompact(definition: Definition): Network {
		if (
			definition.format !== "browserforge-network/1" ||
			!definition.nodes?.length
		) {
			throw new DataError(
				"Expected a browserforge-network/1 definition with nodes",
			);
		}
		const network = new Network();
		for (const { name, parents, values, cpt } of definition.nodes) {
			network.addNode(name, parents, values, cpt);
		}
		return network;
	}

	static fromBrowserForge(definition: RawDefinition): Network {
		if (!definition.nodes?.length)
			throw new DataError("Network definition has no nodes");
		const network = new Network();
		const indices = new Map<string, Map<string, number>>();
		for (const spec of definition.nodes) {
			const parents = spec.parentNames ?? [];
			const values = [...(spec.possibleValues ?? [])];
			const index = new Map(values.map((value, i) => [value, i]));
			const intern = (value: string): number => {
				const known = index.get(value);
				if (known !== undefined) return known;
				const next = values.length;
				values.push(value);
				index.set(value, next);
				return next;
			};
			const table = internTable(
				spec.conditionalProbabilities ?? {},
				parents.map((p) => indices.get(p)),
				0,
				intern,
			);
			network.addNode(spec.name, parents, values, table);
			indices.set(spec.name, index);
		}
		return network;
	}

	lookup(node: Node, assignment: number[]): Leaf | undefined {
		let table: Table | undefined = node.table;
		for (const parent of node.parents) {
			if (!table || "v" in table) break;
			table = table.d?.[assignment[parent]] ?? table.s;
		}
		return table && "v" in table ? table : undefined;
	}

	sample(rng: Rng, evidence: Evidence = new Map()): number[] {
		const assignment = Array<number>(this.nodes.length).fill(-1);
		if (evidence.size) this.plan(evidence).sample(rng, assignment);
		for (const node of this.nodes) {
			if (assignment[node.index] >= 0) continue;
			const table = this.lookup(node, assignment);
			if (!table)
				throw new DataError(
					`${node.name} has no distribution for its parents' values`,
				);
			assignment[node.index] = table.v[drawIndex(rng, table.p)];
		}
		return assignment;
	}

	probability(evidence: Evidence): number {
		return evidence.size ? this.plan(evidence).total() : 1;
	}

	trace(target: Node, evidence: Evidence): [number, number][] {
		const masses = this.plan(evidence, target.index).targetMasses();
		let total = 0;
		for (const mass of masses.values()) total += mass;
		if (total <= 0) throw new RestrictiveConstraints(NO_MATCH);
		const out: [number, number][] = [];
		for (const [index, mass] of masses)
			if (mass > 0) out.push([index, mass / total]);
		return out.sort((a, b) => b[1] - a[1] || a[0] - b[0]);
	}

	private plan(evidence: Evidence, target = -1): Plan {
		const sorted = [...evidence].sort((a, b) => a[0] - b[0]);
		const key = JSON.stringify([
			target,
			sorted.map(([node, values]) => [node, [...values].sort((a, b) => a - b)]),
		]);
		const cached = this.plans.get(key);
		if (cached) this.plans.delete(key);
		const plan = cached ?? new Plan(this, evidence, target);
		this.plans.set(key, plan);
		if (this.plans.size > 64) {
			const oldest = this.plans.keys().next().value;
			if (oldest !== undefined) this.plans.delete(oldest);
		}
		return plan;
	}
}

function internTable(
	raw: RawTable,
	parents: (Map<string, number> | undefined)[],
	depth: number,
	intern: (value: string) => number,
): Table {
	if ("deeper" in raw || "skip" in raw) {
		const d: Record<number, Table> = {};
		const parent = parents[depth];
		if (parent) {
			for (const [value, branch] of Object.entries(raw.deeper ?? {})) {
				const index = parent.get(value);
				if (index !== undefined)
					d[index] = internTable(
						branch as RawTable,
						parents,
						depth + 1,
						intern,
					);
			}
		}
		const skip = raw.skip as RawTable | undefined;
		return skip && Object.keys(skip).length
			? { d, s: internTable(skip, parents, depth + 1, intern) }
			: { d };
	}
	const pairs: [number, number][] = [];
	for (const [value, probability] of Object.entries(raw)) {
		if (typeof probability === "number" && probability > 0)
			pairs.push([intern(value), probability]);
	}
	pairs.sort((a, b) => a[0] - b[0]);
	return {
		v: pairs.map(([value]) => value),
		p: pairs.map(([, probability]) => probability),
	};
}

/** Conditional inference over the evidence's ancestors, memoized by live parent assignments. */
class Plan {
	private readonly order: number[];
	private readonly keys: number[][];
	private readonly targetPosition: number;
	private readonly memo: Map<string, number>[];
	private readonly targetMemo: Map<string, Map<number, number>>[];

	constructor(
		private readonly network: Network,
		private readonly evidence: Evidence,
		target: number,
	) {
		const closure = new Set<number>();
		const stack = [...evidence.keys()];
		if (target >= 0) stack.push(target);
		for (let node = stack.pop(); node !== undefined; node = stack.pop()) {
			if (closure.has(node)) continue;
			closure.add(node);
			stack.push(...network.nodes[node].parents);
		}
		this.order = [...closure].sort((a, b) => a - b);
		this.targetPosition = this.order.indexOf(target);
		this.keys = this.order.map((_, i) => {
			const laterParents = new Set(
				this.order.slice(i).flatMap((node) => network.nodes[node].parents),
			);
			return this.order.slice(0, i).filter((node) => laterParents.has(node));
		});
		this.memo = this.order.map(() => new Map());
		this.targetMemo = this.order.map(() => new Map());
	}

	private *choices(
		i: number,
		assignment: number[],
	): Iterable<[number, number]> {
		const node = this.network.nodes[this.order[i]];
		const table = this.network.lookup(node, assignment);
		if (!table) return;
		const allowed = this.evidence.get(node.index);
		for (const [index, value] of table.v.entries()) {
			if (!allowed || allowed.has(value)) yield [value, table.p[index]];
		}
	}

	private key(i: number, assignment: number[]): string {
		return this.keys[i].map((node) => assignment[node]).join(",");
	}

	private beta(i: number, assignment: number[]): number {
		if (i === this.order.length) return 1;
		const key = this.key(i, assignment);
		const memo = this.memo[i];
		const cached = memo.get(key);
		if (cached !== undefined) return cached;
		const node = this.order[i];
		let total = 0;
		for (const [value, probability] of this.choices(i, assignment)) {
			assignment[node] = value;
			total += probability * this.beta(i + 1, assignment);
		}
		assignment[node] = -1;
		memo.set(key, total);
		return total;
	}

	total(): number {
		return this.beta(0, Array<number>(this.network.nodes.length).fill(-1));
	}

	sample(rng: Rng, assignment: number[]): void {
		if (this.beta(0, assignment) <= 0)
			throw new RestrictiveConstraints(NO_MATCH);
		for (const [i, node] of this.order.entries()) {
			const values: number[] = [];
			const weights: number[] = [];
			for (const [value, probability] of this.choices(i, assignment)) {
				assignment[node] = value;
				values.push(value);
				weights.push(probability * this.beta(i + 1, assignment));
			}
			assignment[node] = values[drawIndex(rng, weights)];
		}
	}

	targetMasses(): Map<number, number> {
		return this.target(0, Array<number>(this.network.nodes.length).fill(-1));
	}

	private target(i: number, assignment: number[]): Map<number, number> {
		const key = this.key(i, assignment);
		const memo = this.targetMemo[i];
		const cached = memo.get(key);
		if (cached) return cached;
		const node = this.order[i];
		const out = new Map<number, number>();
		for (const [value, probability] of this.choices(i, assignment)) {
			assignment[node] = value;
			if (i === this.targetPosition) {
				out.set(
					value,
					(out.get(value) ?? 0) + probability * this.beta(i + 1, assignment),
				);
			} else {
				for (const [target, mass] of this.target(i + 1, assignment)) {
					out.set(target, (out.get(target) ?? 0) + probability * mass);
				}
			}
		}
		assignment[node] = -1;
		memo.set(key, out);
		return out;
	}
}

export function drawIndex(rng: Rng, weights: readonly number[]): number {
	const total = weights.reduce((sum, weight) => sum + weight, 0);
	if (total <= 0) throw new RestrictiveConstraints(NO_MATCH);
	let point = rng.random() * total;
	let last = -1;
	for (const [i, weight] of weights.entries()) {
		if (weight <= 0) continue;
		last = i;
		point -= weight;
		if (point < 0) return i;
	}
	return last;
}
