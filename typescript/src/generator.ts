import { Dataset } from "./dataset.js";
import {
	InvalidConstraints,
	InvalidNode,
	RestrictiveConstraints,
} from "./errors.js";
import {
	composeFonts,
	type FontCatalogue,
	type Fonts,
	fontsOf,
} from "./fonts.js";
import { type GpuKind, gpuTest } from "./gpu.js";
import * as H from "./headers.js";
import { type Evidence, Network, type Node } from "./network.js";
import { Rng } from "./rng.js";
import { parseUserAgent } from "./useragent.js";
import {
	compileCondition,
	encode,
	getNode,
	getPath,
	isRecord,
	splitPath,
	type Conditions,
	type Nodes,
	type Test,
	type Value,
} from "./values.js";

type OneOrMany<T> = T | Iterable<T>;
export type Source = "network" | "devices";

export interface Browser {
	readonly name: string;
	readonly minVersion?: number;
	readonly maxVersion?: number;
}

interface ClientFilters {
	browser?: OneOrMany<string | Browser>;
	os?: OneOrMany<string>;
	device?: OneOrMany<string>;
}

export interface ScreenOptions {
	minWidth?: number;
	maxWidth?: number;
	minHeight?: number;
	maxHeight?: number;
}

export class Screen {
	constructor(readonly bounds: ScreenOptions = {}) {
		const { minWidth, maxWidth, minHeight, maxHeight } = bounds;
		if (
			(minWidth !== undefined &&
				maxWidth !== undefined &&
				minWidth > maxWidth) ||
			(minHeight !== undefined &&
				maxHeight !== undefined &&
				minHeight > maxHeight)
		) {
			throw new RangeError("Screen minimum exceeds its maximum");
		}
	}

	isSet(): boolean {
		const { minWidth, maxWidth, minHeight, maxHeight } = this.bounds;
		return [minWidth, maxWidth, minHeight, maxHeight].some(
			(bound) => bound !== undefined,
		);
	}

	matches(value: Value): boolean {
		if (
			!isRecord(value) ||
			typeof value.width !== "number" ||
			typeof value.height !== "number"
		)
			return false;
		const { minWidth, maxWidth, minHeight, maxHeight } = this.bounds;
		return (
			(minWidth === undefined || value.width >= minWidth) &&
			(maxWidth === undefined || value.width <= maxWidth) &&
			(minHeight === undefined || value.height >= minHeight) &&
			(maxHeight === undefined || value.height <= maxHeight)
		);
	}
}

export interface ProbabilityOptions extends ClientFilters {
	locale?: OneOrMany<string>;
	screen?: Screen | ScreenOptions;
	conditions?: Conditions;
	/**
	 * "hardware" (the default) draws devices with a real GPU; "software" only devices that render
	 * on the CPU (Microsoft Basic Render Driver on Windows, SwiftShader or llvmpipe on Linux), for
	 * a browser with no GPU to render honestly with; "any" both, as recorded. Virtual machines'
	 * GPUs are never drawn.
	 */
	gpu?: GpuKind;
}

export interface TraceOptions extends ProbabilityOptions {
	source?: Source;
}

export interface GenerateOptions extends TraceOptions {
	httpVersion?: string | number;
}

export interface HeaderOptions extends ClientFilters {
	locale?: string | readonly string[];
	httpVersion?: string | number;
	userAgent?: OneOrMany<string>;
	conditions?: Conditions;
}

export interface GeneratorOptions {
	data?: string | Dataset;
	devices?: string;
	seed?: number;
}

export interface FingerprintData {
	nodes: Nodes;
	headers: H.Headers;
	httpVersion: H.HttpVersion;
	source: Source;
	dataTag: string | null;
}

export class Fingerprint implements FingerprintData {
	readonly nodes: Nodes;

	constructor(
		nodes: Nodes,
		readonly headers: H.Headers,
		readonly httpVersion: H.HttpVersion,
		readonly source: Source,
		readonly dataTag: string | null,
		fontCatalogue?: FontCatalogue,
	) {
		this.nodes = structuredClone(nodes);
		// Not enumerable: the catalogue belongs to the data release, not to this fingerprint's JSON.
		Object.defineProperty(this, "fontCatalogue", { value: fontCatalogue });
	}

	/** The data release's font-group catalogue, which fontProblems checks the fonts against. */
	declare readonly fontCatalogue?: FontCatalogue;

	get browser(): string | null {
		return text(this.nodes["client.browser"]);
	}
	get browserVersion(): number | null {
		const version = this.nodes["client.browserVersion"];
		return typeof version === "number" ? version : null;
	}
	get os(): string | null {
		return text(this.nodes["client.os"]);
	}
	get device(): string | null {
		return text(this.nodes["client.device"]);
	}
	get userAgent(): string | null {
		return text(this.nodes.userAgent);
	}
	/**
	 * The fonts as a base id, group ids, extra families, and `families`, the full list
	 * (nodes.fonts). A release without font groups has only the full list.
	 */
	get fonts(): Fonts {
		return fontsOf(this.nodes);
	}

	get(path: string): Value;
	get<T>(path: string, fallback: T): Value | T;
	get<T>(path: string, fallback?: T): Value | T {
		return getNode(this.nodes, path) ?? fallback ?? null;
	}

	toJSON(): FingerprintData {
		return {
			nodes: this.nodes,
			headers: this.headers,
			httpVersion: this.httpVersion,
			source: this.source,
			dataTag: this.dataTag,
		};
	}
}

export type Distribution = [value: Value, probability: number][];
type NamedTest = { path: string; test: Test };
type Tests = { named: NamedTest[]; browserVersion?: Test };

const osAliases = new Map(
	Object.entries({
		win: "windows",
		mac: "macos",
		osx: "macos",
		"mac os": "macos",
		"mac os x": "macos",
		lin: "linux",
		ipados: "ios",
		"chrome os": "chromeos",
		cros: "chromeos",
	}),
);

function text(value: Value | undefined): string | null {
	return typeof value === "string" ? value : null;
}

function items(input: OneOrMany<string>): string[] {
	return typeof input === "string" ? [input] : [...input];
}

function names(input: OneOrMany<string>): string[] {
	return items(input).map((name) => name.toLowerCase());
}

function operatingSystems(input: OneOrMany<string>): string[] {
	return names(input).map((name) => osAliases.get(name) ?? name);
}

function browserSpecs(input: OneOrMany<string | Browser>): Browser[] {
	const browsers =
		typeof input === "string" || "name" in input ? [input] : [...input];
	if (!browsers.length)
		throw new InvalidConstraints("browser names no browser");
	return browsers.map((browser) =>
		typeof browser === "string"
			? { name: browser.toLowerCase() }
			: { ...browser, name: browser.name.toLowerCase() },
	);
}

function matchesBrowser(
	specs: Browser[],
	browser: Value,
	version: Value,
): boolean {
	return specs.some(({ name, minVersion, maxVersion }) => {
		if (name !== browser) return false;
		if (minVersion === undefined && maxVersion === undefined) return true;
		return (
			typeof version === "number" &&
			Number.isInteger(version) &&
			(minVersion === undefined || version >= minVersion) &&
			(maxVersion === undefined || version <= maxVersion)
		);
	});
}

function member(values: string[]): Test {
	const set = new Set<Value>(values);
	return (value) => set.has(value);
}

function makeTests(options: ProbabilityOptions, network: Network): Tests {
	const named: NamedTest[] = [];
	let browserVersion: Test | undefined;
	const gpu = options.gpu ?? "hardware";
	if (gpu !== "any") {
		const test = gpuTest(gpu);
		if (network.nodes.some((node) => node.name === "videoCard"))
			named.push({ path: "videoCard", test });
		else if (gpu === "software")
			throw new InvalidConstraints(
				"this data has no videoCard node to find a software renderer in",
			);
	}
	if (options.browser !== undefined) {
		const specs = browserSpecs(options.browser);
		named.push({
			path: "client.browser",
			test: member(specs.map((spec) => spec.name)),
		});
		if (
			specs.some(
				({ minVersion, maxVersion }) =>
					minVersion !== undefined || maxVersion !== undefined,
			)
		) {
			browserVersion = (pair) =>
				Array.isArray(pair) && matchesBrowser(specs, pair[0], pair[1]);
		}
	}
	if (options.os !== undefined)
		named.push({
			path: "client.os",
			test: member(operatingSystems(options.os)),
		});
	if (options.device !== undefined)
		named.push({ path: "client.device", test: member(names(options.device)) });
	if (options.locale !== undefined) {
		const wanted = names(options.locale);
		named.push({
			path: "navigator.languages",
			test: (value) => {
				if (!Array.isArray(value) || typeof value[0] !== "string") return false;
				const first = value[0].toLowerCase();
				return wanted.some(
					(locale) => first === locale || first.split("-", 1)[0] === locale,
				);
			},
		});
	}
	if (options.screen !== undefined) {
		const screen =
			options.screen instanceof Screen
				? options.screen
				: new Screen(options.screen);
		if (screen.isSet())
			named.push({ path: "screen", test: (value) => screen.matches(value) });
	}
	for (const [path, condition] of Object.entries(options.conditions ?? {})) {
		named.push({ path, test: compileCondition(condition) });
	}
	return { named, browserVersion };
}

function resolve(network: Network, path: string): [Node, string[]] {
	const match = splitPath((name) => network.byName.has(name), path);
	if (!match)
		throw new InvalidNode(`The data has no node ${JSON.stringify(path)}`);
	return [network.byName.get(match[0])!, match[1]];
}

function constrainBrowserVersion(
	network: Network,
	evidence: Evidence,
	test: Test,
): void {
	const ua = network.byName.get("userAgent")!;
	const browser = network.byName.get("client.browser")!;
	const version = network.byName.get("client.browserVersion")!;
	const assignment = Array<number>(network.nodes.length).fill(-1);
	const allowed = new Set<number>();
	const candidates = evidence.get(ua.index) ?? ua.values.keys();
	for (const index of candidates) {
		assignment[ua.index] = index;
		const browsers = network.lookup(browser, assignment);
		const versions = network.lookup(version, assignment);
		if (!browsers || !versions) continue;
		if (
			browsers.v.some((b) =>
				versions.v.some((v) =>
					test([browser.decodedValues()[b], version.decodedValues()[v]]),
				),
			)
		) {
			allowed.add(index);
		}
	}
	if (!allowed.size)
		throw new InvalidConstraints(
			"No user agent in the data has the browser at the versions asked for",
		);
	evidence.set(ua.index, allowed);
}

function buildEvidence(network: Network, tests: Tests): Evidence {
	const evidence: Evidence = new Map();
	for (const { path, test } of tests.named) {
		const [node, rest] = resolve(network, path);
		const candidates = evidence.get(node.index) ?? node.values.keys();
		const matching = new Set<number>();
		for (const i of candidates) {
			if (test(getPath(node.decodedValues()[i], rest))) matching.add(i);
		}
		if (!matching.size)
			throw new InvalidConstraints(
				`No ${node.name} in the data meets the condition on ${JSON.stringify(path)}`,
			);
		evidence.set(node.index, matching);
	}
	if (tests.browserVersion)
		constrainBrowserVersion(network, evidence, tests.browserVersion);
	return evidence;
}

function mergeDistribution(entries: Iterable<[Value, number]>): Distribution {
	const masses = new Map<string, [Value, number]>();
	for (const [value, probability] of entries) {
		const key = encode(value);
		const entry = masses.get(key);
		if (entry) entry[1] += probability;
		else masses.set(key, [value, probability]);
	}
	return [...masses.values()].sort((a, b) => b[1] - a[1]);
}

function onlySource(source: Source): void {
	if (source !== "network" && source !== "devices")
		throw new RangeError('source must be "network" or "devices"');
}

export class Generator {
	readonly dataset: Dataset;
	private readonly rng: Rng;

	constructor({ data, devices, seed }: GeneratorOptions = {}) {
		this.dataset =
			data instanceof Dataset ? data : Dataset.load(data, { devices });
		this.rng = new Rng(seed);
	}

	generate(options: GenerateOptions = {}): Fingerprint {
		const source = options.source ?? "network";
		onlySource(source);
		const version = H.normalizeHttpVersion(options.httpVersion);
		const tests = makeTests(options, this.dataset.fingerprint);
		if (source === "devices") {
			if (version) {
				tests.named.push({
					path: "network.navigation.httpVersion",
					test: (value) => H.recordedHttpVersion(value) === version,
				});
			}
			const matches = this.matchingDevices(tests);
			const nodes = matches[this.rng.below(matches.length)];
			const [headers, httpVersion] =
				H.forDevice(this.dataset, nodes) ??
				H.forFingerprint(this.dataset, this.rng, nodes, version);
			return new Fingerprint(
				nodes,
				headers,
				httpVersion,
				source,
				this.dataset.tag,
				this.dataset.fontGroups,
			);
		}
		const network = this.dataset.fingerprint;
		const assignment = network.sample(this.rng, buildEvidence(network, tests));
		const nodes = composeFonts(
			joinWindow(
				Object.fromEntries(
					network.nodes.map((node) => [
						node.name,
						node.decodedValues()[assignment[node.index]],
					]),
				),
			),
			this.dataset.fontGroups,
		);
		const [headers, httpVersion] = H.forFingerprint(
			this.dataset,
			this.rng,
			nodes,
			version,
		);
		return new Fingerprint(
			nodes,
			headers,
			httpVersion,
			source,
			this.dataset.tag,
			this.dataset.fontGroups,
		);
	}

	headers(options: HeaderOptions = {}): H.Headers {
		const uaTests: Test[] = [];
		if (options.browser !== undefined) {
			const specs = browserSpecs(options.browser);
			uaTests.push((ua) => {
				if (typeof ua !== "string") return false;
				const [browser, version] = parseUserAgent(ua);
				return matchesBrowser(specs, browser, version);
			});
		}
		if (options.os !== undefined) {
			const test = member(operatingSystems(options.os));
			uaTests.push(
				(ua) => typeof ua === "string" && test(parseUserAgent(ua)[2]),
			);
		}
		if (options.device !== undefined) {
			const test = member(names(options.device));
			uaTests.push(
				(ua) => typeof ua === "string" && test(parseUserAgent(ua)[3]),
			);
		}
		if (options.userAgent !== undefined)
			uaTests.push(member(items(options.userAgent)));
		const tests = new Map(
			Object.entries(options.conditions ?? {}).map(([path, condition]) => [
				path,
				compileCondition(condition),
			]),
		);
		const languages =
			typeof options.locale === "string"
				? [options.locale]
				: options.locale?.length
					? options.locale
					: ["en-US", "en"];
		const uaTest: Test | undefined = uaTests.length
			? (value) => uaTests.every((test) => test(value))
			: undefined;
		return H.standalone(
			this.dataset,
			this.rng,
			tests,
			uaTest,
			H.normalizeHttpVersion(options.httpVersion),
			languages,
		);
	}

	trace(target: string, options: TraceOptions = {}): Distribution {
		const source = options.source ?? "network";
		onlySource(source);
		const tests = makeTests(options, this.dataset.fingerprint);
		if (source === "devices") {
			const matches = this.matchingDevices(tests);
			const counts = mergeDistribution(
				matches.map((row) => [getNode(row, target), 1]),
			);
			return structuredClone(
				counts.map(([value, count]) => [value, count / matches.length]),
			);
		}
		const network = this.dataset.fingerprint;
		const [node, rest] = resolve(network, target);
		const probabilities: Distribution = network
			.trace(node, buildEvidence(network, tests))
			.map(([value, probability]) => [
				getPath(node.decodedValues()[value], rest),
				probability,
			]);
		return structuredClone(
			rest.length ? mergeDistribution(probabilities) : probabilities,
		);
	}

	values(path: string): Value[] {
		const [node, rest] = resolve(this.dataset.fingerprint, path);
		const values = new Map<string, Value>();
		for (const decoded of node.decodedValues()) {
			const value = getPath(decoded, rest);
			const key = encode(value);
			if (!values.has(key)) values.set(key, value);
		}
		return structuredClone([...values.values()]);
	}

	probability(options: ProbabilityOptions = {}): number {
		const tests = makeTests(options, this.dataset.fingerprint);
		const network = this.dataset.fingerprint;
		try {
			return network.probability(buildEvidence(network, tests));
		} catch (error) {
			if (error instanceof InvalidConstraints) return 0;
			throw error;
		}
	}

	get nodes(): string[] {
		return this.dataset.fingerprint.nodes.map((node) => node.name);
	}

	private matchingDevices(tests: Tests): Nodes[] {
		const rows = this.dataset.devices();
		const filters = tests.named.map(({ path, test }) => ({
			path,
			matches: (row: Nodes) => test(getNode(row, path)),
		}));
		const version = tests.browserVersion;
		if (version) {
			filters.push({
				path: "client",
				matches: (row) =>
					version([
						row["client.browser"] ?? null,
						row["client.browserVersion"] ?? null,
					]),
			});
		}
		const matching = rows.filter((row) =>
			filters.every(({ matches }) => matches(row)),
		);
		if (matching.length) return matching;
		for (const { path, matches } of filters) {
			if (!rows.some(matches))
				throw new InvalidConstraints(
					`No real device meets the condition on ${JSON.stringify(path)}`,
				);
		}
		throw new RestrictiveConstraints(
			"No real device meets these conditions together.",
		);
	}
}

// The screen node's keys in the order recorded devices have them. A release stores the window as
// offsets from the available screen (windowFrame), which devices share far more often than their
// absolute window sizes; joinWindow puts the absolute sizes back.
const SCREEN_ORDER = [
	"availHeight",
	"availWidth",
	"availTop",
	"availLeft",
	"colorDepth",
	"height",
	"pixelDepth",
	"width",
	"devicePixelRatio",
	"pageXOffset",
	"pageYOffset",
	"innerHeight",
	"outerHeight",
	"outerWidth",
	"innerWidth",
	"screenX",
	"clientWidth",
	"clientHeight",
	"hasHDR",
];

type Frame = Record<string, number>;

/** Folds a windowFrame node into the screen node and returns the nodes. */
export function joinWindow(nodes: Nodes): Nodes {
	const frame = nodes.windowFrame as Frame | undefined;
	delete nodes.windowFrame;
	const screen = nodes.screen as Record<string, Value> | undefined;
	if (!frame || typeof frame !== "object" || !screen || typeof screen !== "object")
		return nodes;
	const avail = (key: string) => screen[key] as number;
	const outerWidth = avail("availWidth") - frame.outerWidth;
	const outerHeight = avail("availHeight") - frame.outerHeight;
	const innerWidth = outerWidth - frame.innerWidth;
	const innerHeight = outerHeight - frame.innerHeight;
	const joined: Record<string, Value> = {
		...screen,
		outerWidth,
		outerHeight,
		innerWidth,
		innerHeight,
		clientWidth: innerWidth - frame.clientWidth,
		clientHeight: innerHeight - frame.clientHeight,
		screenX: avail("availLeft") + frame.screenX,
		pageXOffset: frame.pageXOffset,
		pageYOffset: frame.pageYOffset,
	};
	nodes.screen = Object.fromEntries(
		SCREEN_ORDER.filter((key) => key in joined).map((key) => [key, joined[key]]),
	) as Value;
	return nodes;
}

