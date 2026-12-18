import { createHash } from "node:crypto";
import { readFileSync, statSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, extname, join } from "node:path";
import { gunzipSync, inflateRawSync } from "node:zlib";
import { DataError } from "./errors.js";
import { FONT_NODES, FontCatalogue } from "./fonts.js";
import { Network, Node, type Table } from "./network.js";
import { parseUserAgent } from "./useragent.js";
import { encode, type Nodes } from "./values.js";

type FileInfo = { sha256: string; bytes?: number };
type Manifest = {
	format?: number;
	tag?: string;
	files?: Record<string, FileInfo>;
};
type HeaderOrder = Record<string, string[]>;
type Device = { nodes?: Nodes; client?: Nodes };

const compact = [
	"fingerprint.json.gz",
	"headers.json.gz",
	"headers-order.json",
] as const;
const raw = [
	"fingerprint-network-definition.zip",
	"header-network-definition.zip",
	"headers-order.json",
] as const;
const clientNodes = [
	"client.browser",
	"client.browserVersion",
	"client.os",
	"client.device",
] as const;

function isFile(path: string): boolean {
	return statSync(path, { throwIfNoEntry: false })?.isFile() === true;
}

function locate(directory?: string): string {
	const explicit = directory ?? process.env.BROWSERFORGE_DATA;
	if (explicit) return explicit;
	// Release builds put the weekly model in <package>/data, beside dist/.
	const bundled = join(dirname(fileURLToPath(import.meta.url)), "..", "data");
	if (isFile(join(bundled, compact[0]))) return bundled;
	throw new DataError(
		"This browserforge-js build has no bundled data (source checkouts have none). Install a release, or point BROWSERFORGE_DATA at a data directory.",
	);
}

function jsonFile<T>(path: string): T {
	const data = readFileSync(path);
	return JSON.parse(
		(extname(path) === ".gz" ? gunzipSync(data) : data).toString("utf8"),
	);
}

/** Read the JSON member of the producer's stored or deflated ZIP archive. */
function zipJson<T>(path: string): T {
	const data = readFileSync(path);
	const end = data.lastIndexOf(Buffer.from([0x50, 0x4b, 0x05, 0x06]));
	if (end < 0 || end + 22 > data.length)
		throw new DataError(`Invalid ZIP central directory in ${path}`);
	const count = data.readUInt16LE(end + 10);
	let cursor = data.readUInt32LE(end + 16);
	for (let i = 0; i < count; i++) {
		if (cursor + 46 > end || data.readUInt32LE(cursor) !== 0x02014b50) {
			throw new DataError(`Invalid ZIP member in ${path}`);
		}
		const length = data.readUInt16LE(cursor + 28);
		const name = data.toString("utf8", cursor + 46, cursor + 46 + length);
		if (name.endsWith(".json")) {
			const method = data.readUInt16LE(cursor + 10);
			const size = data.readUInt32LE(cursor + 20);
			const unpacked = data.readUInt32LE(cursor + 24);
			const offset = data.readUInt32LE(cursor + 42);
			if (
				data.readUInt16LE(cursor + 8) & 1 ||
				offset + 30 > cursor ||
				data.readUInt32LE(offset) !== 0x04034b50 ||
				(method !== 0 && method !== 8)
			) {
				throw new DataError(`Unsupported ZIP member ${name} in ${path}`);
			}
			const start =
				offset +
				30 +
				data.readUInt16LE(offset + 26) +
				data.readUInt16LE(offset + 28);
			if (start + size > cursor)
				throw new DataError(`Truncated ZIP member ${name} in ${path}`);
			const contents = data.subarray(start, start + size);
			const decoded =
				method === 0
					? contents
					: inflateRawSync(contents, {
							maxOutputLength: Math.max(unpacked, 1),
						});
			if (decoded.length !== unpacked)
				throw new DataError(`Incorrect ZIP member size for ${name} in ${path}`);
			return JSON.parse(decoded.toString("utf8"));
		}
		cursor +=
			46 +
			length +
			data.readUInt16LE(cursor + 30) +
			data.readUInt16LE(cursor + 32);
	}
	throw new DataError(`${path} contains no JSON file`);
}

function verifyFiles(
	directory: string,
	files: readonly string[],
	manifest: Manifest,
	prefix = "",
): void {
	for (const name of files) {
		const expected = manifest.files?.[prefix + name];
		if (!expected) continue;
		const data = readFileSync(join(directory, name));
		if (
			(expected.bytes !== undefined && expected.bytes !== data.length) ||
			createHash("sha256").update(data).digest("hex") !== expected.sha256
		) {
			throw new DataError(
				`${join(directory, name)} does not match its manifest`,
			);
		}
	}
}

function addLegacyClientNodes(network: Network): void {
	const ua = network.byName.get("userAgent")!;
	const parsed = ua
		.decodedValues()
		.map((value) =>
			typeof value === "string"
				? parseUserAgent(value)
				: [null, null, null, "desktop"],
		);
	for (const [position, name] of clientNodes.entries()) {
		if (network.byName.has(name)) continue;
		const values: string[] = [];
		const indices = new Map<string, number>();
		const d: Record<number, Table> = {};
		for (const [i, facts] of parsed.entries()) {
			const value = encode(facts[position]);
			let index = indices.get(value);
			if (index === undefined) {
				index = values.length;
				values.push(value);
				indices.set(value, index);
			}
			d[i] = { v: [index], p: [1] };
		}
		network.addNode(name, ["userAgent"], values, { d });
	}
}

/** Repair older exports that modelled the primary language and list independently. */
function alignPrimaryLanguage(network: Network): void {
	const languages = network.byName.get("navigator.languages");
	const primary = network.byName.get("navigator.language");
	if (
		!languages ||
		!primary ||
		languages.index >= primary.index ||
		primary.parents.includes(languages.index)
	) {
		return;
	}
	const values = [...primary.values];
	const indices = new Map(values.map((value, i) => [value, i]));
	const d: Record<number, Table> = {};
	for (const [i, preferences] of languages.decodedValues().entries()) {
		if (!Array.isArray(preferences) || typeof preferences[0] !== "string")
			continue;
		const value = encode(preferences[0]);
		let index = indices.get(value);
		if (index === undefined) {
			index = values.length;
			indices.set(value, index);
			values.push(value);
		}
		d[i] = { v: [index], p: [1] };
	}
	if (Object.keys(d).length) {
		// Old distributions still supply the primary language when the list was unavailable.
		network.replaceNode(
			new Node(
				primary.name,
				primary.index,
				[languages.index, ...primary.parents],
				values,
				{
					d,
					s: primary.table,
				},
			),
		);
	}
}

export class Dataset {
	private deviceRows?: Nodes[];
	/** The catalogue of a release whose fonts are drawn as a base, groups and extra families. */
	readonly fontGroups?: FontCatalogue;

	private constructor(
		readonly fingerprint: Network,
		readonly headers: Network,
		readonly headersOrder: HeaderOrder,
		readonly manifest: Manifest,
		readonly directory: string,
		private readonly devicesPath?: string,
		fontGroups?: unknown,
	) {
		// 1: BrowserForge 1.2.4's five files. 2: the fingerprint network carries the client.* nodes.
		// 3: fonts are drawn as fonts.base, fonts.groups and fonts.extra, and the fingerprint
		// network's file carries the catalogue behind their ids as `fontGroups` (fonts.ts).
		const format = manifest.format ?? 1;
		if (format !== 1 && format !== 2 && format !== 3)
			throw new DataError(`Unsupported data release format ${format}`);
		if (
			!fingerprint.byName.has("userAgent") ||
			!fingerprint.byName.has("screen") ||
			!headers.byName.has("user-agent")
		) {
			throw new DataError(
				"Missing required nodes in the BrowserForge data release",
			);
		}
		if (clientNodes.some((name) => !fingerprint.byName.has(name)))
			addLegacyClientNodes(fingerprint);
		alignPrimaryLanguage(fingerprint);
		const drawn = FONT_NODES.filter((name) => fingerprint.byName.has(name));
		if (fontGroups !== undefined && fontGroups !== null) {
			if (drawn.length !== FONT_NODES.length) {
				const missing = FONT_NODES.filter((name) => !drawn.includes(name));
				throw new DataError(
					`The data release has font groups but no ${missing.join(", ")} node`,
				);
			}
			this.fontGroups = new FontCatalogue(fontGroups);
		} else if (drawn.length) {
			throw new DataError(
				`The data release has ${drawn.join(", ")} but no fontGroups catalogue`,
			);
		}
	}

	static load(
		directory?: string,
		{ devices }: { devices?: string } = {},
	): Dataset {
		const root = locate(directory);
		try {
			const manifestPath = join(root, "manifest.json");
			const manifest = isFile(manifestPath)
				? jsonFile<Manifest>(manifestPath)
				: {};
			const defaultDevices = join(root, "devices.jsonl.gz");
			const devicesPath =
				devices ??
				process.env.BROWSERFORGE_DEVICES ??
				(isFile(defaultDevices) ? defaultDevices : undefined);
			if (compact.every((name) => isFile(join(root, name)))) {
				verifyFiles(root, compact, manifest);
				const definition = jsonFile<Parameters<typeof Network.fromCompact>[0]>(
					join(root, compact[0]),
				);
				return new Dataset(
					Network.fromCompact(definition),
					Network.fromCompact(jsonFile(join(root, compact[1]))),
					jsonFile(join(root, compact[2])),
					manifest,
					root,
					devicesPath,
					definition.fontGroups,
				);
			}
			const rawRoot = isFile(join(root, raw[0]))
				? root
				: join(root, "browserforge");
			if (!raw.every((name) => isFile(join(rawRoot, name)))) {
				throw new DataError(
					`${root} is missing the compact or raw BrowserForge release files`,
				);
			}
			verifyFiles(rawRoot, raw, manifest, "browserforge/");
			const definition = zipJson<
				Parameters<typeof Network.fromBrowserForge>[0]
			>(join(rawRoot, raw[0]));
			return new Dataset(
				Network.fromBrowserForge(definition),
				Network.fromBrowserForge(zipJson(join(rawRoot, raw[1]))),
				jsonFile(join(rawRoot, raw[2])),
				manifest,
				root,
				devicesPath,
				definition.fontGroups,
			);
		} catch (error) {
			if (error instanceof DataError) throw error;
			throw new DataError(`Cannot read BrowserForge data at ${root}`, {
				cause: error,
			});
		}
	}

	get tag(): string | null {
		return this.manifest.tag ?? null;
	}

	get hasDevices(): boolean {
		return (
			this.deviceRows !== undefined ||
			(this.devicesPath !== undefined && isFile(this.devicesPath))
		);
	}

	devices(): Nodes[] {
		if (this.deviceRows) return this.deviceRows;
		const path = this.devicesPath;
		if (!path || !isFile(path)) {
			throw new DataError(
				'source="devices" requires a private devices.jsonl.gz via devices or BROWSERFORGE_DEVICES',
			);
		}
		try {
			const file = readFileSync(path);
			const text = (extname(path) === ".gz" ? gunzipSync(file) : file).toString(
				"utf8",
			);
			const rows: Nodes[] = [];
			for (const line of text.split("\n")) {
				if (!line.trim()) continue;
				const { nodes, client } = JSON.parse(line) as Device;
				rows.push({
					...nodes,
					...Object.fromEntries(
						Object.entries(client ?? {}).map(([key, value]) => [
							`client.${key}`,
							value,
						]),
					),
				});
			}
			if (!rows.length) throw new DataError(`${path} holds no devices`);
			this.deviceRows = rows;
			return rows;
		} catch (error) {
			if (error instanceof DataError) throw error;
			throw new DataError(`Cannot read recorded devices at ${path}`, {
				cause: error,
			});
		}
	}
}
