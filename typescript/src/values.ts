export type Value =
	| null
	| boolean
	| number
	| string
	| Value[]
	| { [key: string]: Value };
export type Nodes = Record<string, Value>;
export type Test = (value: Value) => boolean;
export type Condition = Value | ReadonlySet<Value> | Test;
export type Conditions = Readonly<Record<string, Condition>>;

const MISSING = "*MISSING_VALUE*";
const STRINGIFIED = "*STRINGIFIED*";

export function decode(value: string): Value {
	if (value === MISSING) return null;
	if (value.startsWith(STRINGIFIED))
		return JSON.parse(value.slice(STRINGIFIED.length));
	return value;
}

export function encode(value: Value): string {
	if (value === null) return MISSING;
	return typeof value === "string"
		? value
		: STRINGIFIED + JSON.stringify(value);
}

export function isRecord(value: unknown): value is Nodes {
	return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function same(left: Value, right: Value): boolean {
	if (left === right) return true;
	if (Array.isArray(left) && Array.isArray(right)) {
		return (
			left.length === right.length &&
			left.every((value, i) => same(value, right[i]))
		);
	}
	if (isRecord(left) && isRecord(right)) {
		const keys = Object.keys(left);
		return (
			keys.length === Object.keys(right).length &&
			keys.every(
				(key) => Object.hasOwn(right, key) && same(left[key], right[key]),
			)
		);
	}
	return false;
}

export function getPath(value: Value, path: readonly string[]): Value {
	for (const key of path) {
		if (isRecord(value) && Object.hasOwn(value, key)) value = value[key];
		else if (
			Array.isArray(value) &&
			/^\d+$/.test(key) &&
			Number(key) < value.length
		)
			value = value[Number(key)];
		else return null;
	}
	return value;
}

export function compileCondition(condition: Condition): Test {
	if (typeof condition === "function") return condition;
	if (condition instanceof Set) {
		const alternatives = Array.from(condition);
		return (value) => alternatives.some((candidate) => same(value, candidate));
	}
	return (value) => same(value, condition as Value);
}

export function splitPath(
	hasNode: (name: string) => boolean,
	path: string,
): [string, string[]] | undefined {
	const keys = path.split(".");
	for (let cut = keys.length; cut > 0; cut--) {
		const name = keys.slice(0, cut).join(".");
		if (hasNode(name)) return [name, keys.slice(cut)];
	}
	return undefined;
}

export function getNode(nodes: Nodes, path: string): Value {
	const match = splitPath((name) => Object.hasOwn(nodes, name), path);
	return match ? getPath(nodes[match[0]], match[1]) : null;
}
