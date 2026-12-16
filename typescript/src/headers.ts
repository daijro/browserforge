import { Dataset } from "./dataset.js";
import {
	DataError,
	InvalidConstraints,
	RestrictiveConstraints,
} from "./errors.js";
import { drawIndex, type Evidence } from "./network.js";
import { Rng } from "./rng.js";
import { parseUserAgent, type Client } from "./useragent.js";
import { isRecord, type Nodes, type Test, type Value } from "./values.js";

export type Headers = Record<string, string>;
export type HttpVersion = "1.1" | "2";
type Family = "chromium" | "firefox" | "safari";
type Attempt = (version: HttpVersion) => Map<string, Test>;

const httpValues = { "2": "_2.0_", "1.1": "_1.1_" };
const uaNode = { "2": "user-agent", "1.1": "User-Agent" };
const familyOrder = {
	chromium: "chrome",
	firefox: "firefox",
	safari: "safari",
};
const familyNames = {
	chromium: ["chrome", "edge", "opera"],
	firefox: ["firefox"],
	safari: ["safari"],
};
const chromiumPlatforms = new Map([
	["windows", "Windows"],
	["macos", "macOS"],
	["linux", "Linux"],
	["android", "Android"],
	["chromeos", "Chrome OS"],
]);
const fetchMetadata: Record<Family, Headers> = {
	chromium: {
		"sec-fetch-site": "none",
		"sec-fetch-mode": "navigate",
		"sec-fetch-user": "?1",
		"sec-fetch-dest": "document",
		priority: "u=0, i",
	},
	firefox: {
		"sec-fetch-dest": "document",
		"sec-fetch-mode": "navigate",
		"sec-fetch-site": "none",
		"sec-fetch-user": "?1",
		priority: "u=0, i",
	},
	safari: {
		"sec-fetch-dest": "document",
		"sec-fetch-site": "none",
		"sec-fetch-mode": "navigate",
		priority: "u=0, i",
	},
};

export function normalizeHttpVersion(
	value?: number | string,
): HttpVersion | undefined {
	if (value == null) return undefined;
	const text = String(value).trim().toUpperCase().replaceAll("HTTP/", "");
	if (["1", "1.1", "1.0"].includes(text)) return "1.1";
	if (["2", "2.0"].includes(text)) return "2";
	throw new InvalidConstraints(
		`httpVersion must be 1 or 2, received ${JSON.stringify(value)}`,
	);
}

export function recordedHttpVersion(value: Value): HttpVersion | undefined {
	if (typeof value === "string") {
		if (value.startsWith("1")) return "1.1";
		if (value.startsWith("2")) return "2";
	}
	return undefined;
}

function family(browser: Value, userAgent: string): Family {
	if (
		browser === "firefox" ||
		(browser == null && userAgent.includes("Firefox/"))
	)
		return "firefox";
	if (
		browser === "safari" ||
		(browser == null &&
			!userAgent.includes("Chrome/") &&
			userAgent.includes("Safari/"))
	)
		return "safari";
	return "chromium";
}

function pascalize(name: string): string {
	if (name.startsWith(":") || name.startsWith("sec-ch-")) return name;
	if (["dnt", "rtt", "ect"].includes(name)) return name.toUpperCase();
	return name
		.split("-")
		.map((part) => part.charAt(0).toUpperCase() + part.slice(1).toLowerCase())
		.join("-");
}

export function acceptLanguage(input: readonly string[], fam: Family): string {
	const languages = input.filter(Boolean);
	if (!languages.length) languages.push("en-US");
	const baseOf = (language: string): string => language.split("-", 1)[0];
	if (fam === "firefox") {
		let q = 1;
		const digits = languages.length < 10 ? 1 : 2;
		const scale = 10 ** digits;
		const step = 1 / languages.length;
		return languages
			.map((language, i) => {
				if (i === 0) return language;
				q -= step;
				return `${language};q=0.${String(Math.floor(q * scale + 0.5)).padStart(digits, "0")}`;
			})
			.join(",");
	}
	if (fam === "safari") {
		const first = languages[0];
		const base = baseOf(first);
		return base === first ? first : `${first},${base};q=0.9`;
	}
	const expanded: string[] = [];
	for (let i = 0; i < languages.length; ) {
		const base = baseOf(languages[i]);
		while (i < languages.length && baseOf(languages[i]) === base)
			expanded.push(languages[i++]);
		if (!languages.includes(base) && !expanded.includes(base))
			expanded.push(base);
	}
	return expanded
		.map((language, i) =>
			i === 0
				? language
				: `${language};q=${(Math.max(10 - i, 1) / 10).toFixed(1)}`,
		)
		.join(",");
}

function hints(data: Nodes): Headers {
	const brands = Array.isArray(data.brands) ? data.brands : [];
	return {
		"sec-ch-ua": brands
			.filter(isRecord)
			.map((item) => `"${item.brand ?? "None"}";v="${item.version ?? "None"}"`)
			.join(", "),
		"sec-ch-ua-mobile": data.mobile ? "?1" : "?0",
		"sec-ch-ua-platform": `"${data.platform || ""}"`,
	};
}

function mergeOrders(own: string[], general: string[]): string[] {
	const merged = [...own];
	for (const [i, name] of general.entries()) {
		if (merged.includes(name)) continue;
		let predecessor = i - 1;
		while (predecessor >= 0 && !merged.includes(general[predecessor]))
			predecessor--;
		const position =
			predecessor >= 0 ? merged.indexOf(general[predecessor]) + 1 : 0;
		merged.splice(position, 0, name);
	}
	return merged;
}

function finish(
	headers: Headers,
	version: HttpVersion,
	dataset: Dataset,
	browser: Value,
	fam: Family,
	languages?: readonly string[],
	ownOrder?: readonly string[],
): Headers {
	const out = new Map(
		Object.entries(headers).map(
			([name, value]) => [name.toLowerCase(), value] as const,
		),
	);
	if (languages) out.set("accept-language", acceptLanguage(languages, fam));
	for (const [name, value] of Object.entries(fetchMetadata[fam])) {
		if (!out.has(name)) out.set(name, value);
	}
	if (version === "2") out.delete("connection");
	const key =
		typeof browser === "string" && Object.hasOwn(dataset.headersOrder, browser)
			? browser
			: familyOrder[fam];
	const general = (dataset.headersOrder[key] ?? []).map((name) =>
		name.toLowerCase(),
	);
	const order = ownOrder
		? mergeOrders(
				ownOrder.map((name) => name.toLowerCase()),
				general,
			)
		: general;
	const rank = (name: string): number => {
		const index = order.indexOf(name);
		return index < 0 ? order.length : index;
	};
	const ordered = [...out].sort(([a], [b]) => rank(a) - rank(b));
	return Object.fromEntries(
		ordered.map(([name, value]) => [
			version === "1.1" ? pascalize(name) : name,
			value,
		]),
	);
}

function versions(version?: HttpVersion): HttpVersion[] {
	return version ? [version] : ["2", "1.1"];
}

function draw(
	dataset: Dataset,
	rng: Rng,
	attempts: Attempt[],
	httpVersion?: HttpVersion,
): [Headers, HttpVersion] {
	const network = dataset.headers;
	for (const attempt of attempts) {
		const options: [HttpVersion, Evidence][] = [];
		const weights: number[] = [];
		for (const version of versions(httpVersion)) {
			const tests = attempt(version);
			tests.set("*HTTP_VERSION", (value) => value === httpValues[version]);
			const evidence: Evidence = new Map();
			for (const [name, test] of tests) {
				const node = network.byName.get(name);
				if (!node) break;
				const allowed = new Set<number>();
				for (const [i, value] of node.decodedValues().entries())
					if (test(value)) allowed.add(i);
				if (!allowed.size) break;
				evidence.set(node.index, allowed);
			}
			if (evidence.size !== tests.size) continue;
			const weight = network.probability(evidence);
			if (weight > 0) {
				options.push([version, evidence]);
				weights.push(weight);
			}
		}
		if (!options.length) continue;
		const [version, evidence] = options[drawIndex(rng, weights)];
		const assignment = network.sample(rng, evidence);
		const entries: [string, string][] = [];
		for (const node of network.nodes) {
			if (node.name.startsWith("*")) continue;
			const value = node.decodedValues()[assignment[node.index]];
			if (typeof value === "string") entries.push([node.name, value]);
		}
		return [Object.fromEntries(entries), version];
	}
	throw new RestrictiveConstraints(
		"No headers in the data match these conditions.",
	);
}

function languagesOf(nodes: Nodes): string[] {
	const languages = nodes["navigator.languages"];
	if (Array.isArray(languages) && languages.length)
		return languages.map(String);
	const language = nodes["navigator.language"];
	return [typeof language === "string" && language ? language : "en-US"];
}

export function forFingerprint(
	dataset: Dataset,
	rng: Rng,
	nodes: Nodes,
	httpVersion?: HttpVersion,
): [Headers, HttpVersion] {
	const ua = nodes.userAgent;
	if (typeof ua !== "string")
		throw new DataError("The fingerprint has no user agent");
	const browser = nodes["client.browser"];
	const major = nodes["client.browserVersion"];
	const os = nodes["client.os"];
	const device = nodes["client.device"];
	const fam = family(browser, ua);
	const byParse =
		(test: (parsed: Client) => boolean): Attempt =>
		(version) =>
			new Map([
				[
					uaNode[version],
					(value) => typeof value === "string" && test(parseUserAgent(value)),
				],
			]);
	const inFamily = (name: string | null): boolean =>
		name !== null && familyNames[fam].includes(name);
	const attempts: Attempt[] = [
		(version) => new Map([[uaNode[version], (value) => value === ua]]),
		byParse(
			([b, v, o, d]) =>
				b === browser && v === major && o === os && d === device,
		),
		byParse(([b, , o, d]) => b === browser && o === os && d === device),
		byParse(([b, , o, d]) => inFamily(b) && o === os && d === device),
		byParse(([b, , , d]) => inFamily(b) && d === device),
		byParse(([b]) => inFamily(b)),
	];
	const [headers, version] = draw(dataset, rng, attempts, httpVersion);
	delete headers["user-agent"];
	delete headers["User-Agent"];
	headers[uaNode[version]] = ua;
	const data = nodes.userAgentData;
	if (isRecord(data) && Array.isArray(data.brands) && data.brands.length)
		Object.assign(headers, hints(data));
	else if (fam !== "chromium") {
		delete headers["sec-ch-ua"];
		delete headers["sec-ch-ua-mobile"];
		delete headers["sec-ch-ua-platform"];
	}
	const extra = nodes.extraProperties;
	const gpc = isRecord(extra) ? extra.globalPrivacyControl : null;
	if (typeof gpc === "boolean") {
		delete headers["Sec-Gpc"];
		if (gpc) headers["sec-gpc"] = "1";
		else delete headers["sec-gpc"];
	}
	const order = nodes["network.navigationHeaderOrder"];
	const ownOrder =
		Array.isArray(order) && order.length ? order.map(String) : undefined;
	return [
		finish(
			headers,
			version,
			dataset,
			browser,
			fam,
			languagesOf(nodes),
			ownOrder,
		),
		version,
	];
}

export function forDevice(
	dataset: Dataset,
	nodes: Nodes,
): [Headers, HttpVersion] | undefined {
	const nav = nodes["network.navigation"];
	if (!isRecord(nav) || !isRecord(nav.headers) || !nav.headers["user-agent"])
		return undefined;
	const version = recordedHttpVersion(String(nav.httpVersion || "2"));
	if (!version) return undefined;
	const headers = Object.fromEntries(
		Object.entries(nav.headers).filter(
			(entry): entry is [string, string] => typeof entry[1] === "string",
		),
	);
	const browser = nodes["client.browser"];
	const fam = family(browser, headers["user-agent"]);
	const order = nodes["network.navigationHeaderOrder"];
	const ownOrder = Array.isArray(order) ? order.map(String) : undefined;
	const languages = Object.hasOwn(headers, "accept-language")
		? undefined
		: languagesOf(nodes);
	return [
		finish(headers, version, dataset, browser, fam, languages, ownOrder),
		version,
	];
}

export function standalone(
	dataset: Dataset,
	rng: Rng,
	tests: Map<string, Test>,
	uaTest: Test | undefined,
	version: HttpVersion | undefined,
	languages: readonly string[],
): Headers {
	for (const name of tests.keys()) {
		if (!dataset.headers.byName.has(name))
			throw new InvalidConstraints(`The header network has no node ${name}`);
	}
	const [headers, drawnVersion] = draw(
		dataset,
		rng,
		[
			(currentVersion) => {
				const out = new Map(tests);
				if (uaTest) {
					const name = uaNode[currentVersion];
					const condition = out.get(name);
					out.set(
						name,
						(value) =>
							typeof value === "string" &&
							uaTest(value) &&
							(!condition || condition(value)),
					);
				}
				return out;
			},
		],
		version,
	);
	const agent = headers[uaNode[drawnVersion]] ?? "";
	const [browser, , os] = parseUserAgent(agent);
	const fam = family(browser, agent);
	const platform = os ? chromiumPlatforms.get(os) : undefined;
	const hint = "sec-ch-ua-platform";
	// A fallback branch can draw the user agent independently of the platform hint.
	if (
		fam === "chromium" &&
		platform &&
		Object.hasOwn(headers, hint) &&
		!tests.has(hint)
	) {
		headers[hint] = `"${platform}"`;
	}
	return finish(headers, drawnVersion, dataset, browser, fam, languages);
}
