import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { gunzipSync, gzipSync } from "node:zlib";
import {
	Dataset,
	DataError,
	Fingerprint,
	FontCatalogue,
	fontProblems,
	Generator,
	InvalidConstraints,
	InvalidNode,
	gpuKind,
	lintFontGroups,
	RestrictiveConstraints,
	Rng,
	Screen,
} from "../dist/index.js";

const fixtures = new URL("../../tests/fixtures/", import.meta.url);
const raw = fileURLToPath(new URL("release/", fixtures));
const golden = JSON.parse(
	readFileSync(new URL("parity.json", fixtures), "utf8"),
);

function checkParity(data, devices) {
	const generator = new Generator({ data, devices, seed: 9007199254740983 });
	const actual = [
		generator.generate(),
		generator.generate({
			browser: "chrome",
			os: "win",
			locale: "en",
			screen: new Screen({ minWidth: 1200 }),
		}),
		generator.generate({
			browser: [
				{ name: "firefox", minVersion: 153 },
				{ name: "chrome", maxVersion: 157 },
			],
			conditions: {
				hardwareConcurrency: (value) => typeof value === "number" && value >= 4,
			},
		}),
		generator.generate({ browser: "edge" }),
		generator.generate({ browser: "safari", device: "mobile" }),
		generator.generate({ browser: "opera" }),
		generator.generate({
			browser: "firefox",
			os: "linux",
			source: "devices",
			httpVersion: 2,
		}),
		generator.generate({ os: "windows", gpu: "software" }),
		// font groups: one that needs a German device, and a draw without one bundle
		generator.generate({ os: "windows", locale: "de" }),
		generator.generate({
			os: "linux",
			conditions: {
				"fonts.base": "ubuntu2604",
				"fonts.groups": (groups) =>
					Array.isArray(groups) && !groups.includes("libreoffice"),
			},
		}),
	];
	assert.deepEqual(
		actual.map((fp) => ({
			fingerprint: fp.toJSON(),
			headerOrder: Object.keys(fp.headers),
			fonts: fp.fonts,
		})),
		golden.fingerprints,
	);
	assert.deepEqual(
		Object.entries(
			generator.headers({
				browser: "firefox",
				os: "linux",
				locale: ["de-DE", "de", "en-US"],
			}),
		),
		golden.standalone,
	);
	assert.deepEqual(
		generator.trace("screen.width", { browser: "chrome", os: "win" }),
		golden.trace,
	);
	assert.deepEqual(
		generator.trace("cpu.arch", { browser: "firefox", source: "devices" }),
		golden.deviceTrace,
	);
	assert.deepEqual(generator.values("videoCard.renderer"), golden.values);
	assert.equal(
		generator.probability({ browser: "safari", device: "mobile" }),
		golden.probability,
	);
	assert.deepEqual(
		generator.trace("client.os", { gpu: "software" }),
		golden.softwareTrace,
	);
	assert.equal(
		generator.probability({ gpu: "software" }),
		golden.softwareProbability,
	);
	assert.deepEqual(
		generator.trace("fonts.groups", { os: "windows", locale: "de" }),
		golden.fontGroupsTrace,
	);
}

test("raw release matches Python's draws, headers, and distributions", () =>
	checkParity(raw));
test(
	"compact release matches Python's draws, headers, and distributions",
	{
		skip: !process.env.BROWSERFORGE_COMPACT_FIXTURE,
	},
	() =>
		checkParity(
			process.env.BROWSERFORGE_COMPACT_FIXTURE,
			join(raw, "devices.jsonl.gz"),
		),
);

test("format 1 data derives browser and OS from the recorded user agents", () => {
	// A release exported before fp-process added the client.* nodes.
	const generator = new Generator({
		data: join(raw, "..", "format1"),
		seed: 42,
	});
	const result = generator.generate({ browser: "firefox", os: "linux" });
	assert.equal(result.browser, "firefox");
	assert.equal(result.os, "linux");
	assert.match(result.userAgent, /Firefox\//);
});

test("conditions distinguish equality, alternatives, and missing nodes", () => {
	const generator = new Generator({ data: raw, seed: 4 });
	const locales = ["en-US", "en"];
	assert.deepEqual(
		generator
			.generate({ conditions: { "navigator.languages": locales } })
			.get("navigator.languages"),
		locales,
	);
	const options = new Set(["chrome", "firefox"]);
	assert.ok(
		options.has(
			generator.generate({ conditions: { "client.browser": options } }).browser,
		),
	);
	assert.throws(
		() => generator.generate({ browser: "unknown" }),
		InvalidConstraints,
	);
	assert.throws(
		() => generator.generate({ browser: "safari", os: "windows" }),
		RestrictiveConstraints,
	);
	assert.throws(() => generator.trace("unknown"), InvalidNode);
	assert.throws(
		() => generator.headers({ browser: "safari", userAgent: "unmatched" }),
		RestrictiveConstraints,
	);
});

test("mutating a fingerprint or inspection result keeps the shared model intact", () => {
	const data = Dataset.load(raw);
	const first = new Generator({ data, seed: 9 });
	const second = new Generator({ data, seed: 9 });
	const original = first.generate();
	const values = first.values("screen");
	original.nodes.screen.width = 0;
	values[0].width = 0;
	assert.ok(second.generate().get("screen.width") > 0);
	assert.ok(first.values("screen")[0].width > 0);
});

test("standalone Chromium platform matches the drawn user agent", () => {
	const generator = new Generator({ data: raw, seed: 36 });
	const headers = generator.headers({ browser: "chrome", os: "macos" });
	assert.match(headers["user-agent"], /Macintosh/);
	assert.equal(headers["sec-ch-ua-platform"], '"macOS"');
});

test("primary language agrees with the preference list and conditions", () => {
	const generator = new Generator({ data: raw, seed: 27 });
	for (let i = 0; i < 20; i++) {
		const fingerprint = generator.generate({ locale: "de" });
		assert.equal(fingerprint.get("navigator.language"), "de-DE");
		assert.equal(fingerprint.get("navigator.languages.0"), "de-DE");
	}
	assert.deepEqual(generator.trace("navigator.language", { locale: "de" }), [
		["de-DE", 1],
	]);
	const conditions = { "navigator.language": "fr-FR" };
	assert.equal(
		generator.generate({ conditions }).get("navigator.languages.0"),
		"fr-FR",
	);
	assert.equal(generator.probability({ locale: "de", conditions }), 0);
});

test("the dataset rejects unsupported manifests and the RNG rejects invalid seeds", () => {
	const directory = mkdtempSync(join(tmpdir(), "browserforge-invalid-"));
	try {
		for (const name of [
			"fingerprint-network-definition.zip",
			"header-network-definition.zip",
			"headers-order.json",
		]) {
			writeFileSync(join(directory, name), readFileSync(join(raw, name)));
		}
		writeFileSync(
			join(directory, "manifest.json"),
			JSON.stringify({ format: 99 }),
		);
		assert.throws(() => Dataset.load(directory), DataError);
	} finally {
		rmSync(directory, { recursive: true });
	}
	assert.throws(() => new Rng(-1), RangeError);
	assert.throws(() => new Rng(2 ** 53), RangeError);
});

test("gpu draws real GPUs by default and software renderers on request", () => {
	const generator = new Generator({ data: raw, seed: 8 });
	for (let i = 0; i < 100; i++) {
		const kind = gpuKind(generator.generate().get("videoCard"));
		assert.ok(kind === "hardware" || kind === undefined);
	}
	const software = generator.generate({ os: "linux", browser: "firefox", gpu: "software" });
	assert.match(software.get("videoCard.renderer"), /llvmpipe/);
	assert.throws(() => generator.generate({ os: "macos", gpu: "software" }));
	assert.throws(() => generator.generate({ gpu: "quantum" }), TypeError);
});

test("fonts are the base, the groups and the extra families", () => {
	const generator = new Generator({ data: raw, seed: 7 });
	const catalogue = generator.dataset.fontGroups.raw;
	assert.equal(generator.dataset.manifest.format, 3);
	for (let i = 0; i < 300; i++) {
		const fp = generator.generate();
		const fonts = fp.fonts;
		assert.deepEqual(fonts.families, fp.nodes.fonts);
		assert.deepEqual(
			[fonts.base, fonts.groups, fonts.extra],
			[fp.nodes["fonts.base"], fp.nodes["fonts.groups"], fp.nodes["fonts.extra"]],
		);
		assert.deepEqual(fontProblems(fp), []);
		if (fp.device === "mobile") {
			assert.equal(fonts.base, null);
			assert.ok(fonts.families.length && !fonts.groups.length);
			continue;
		}
		const entry = catalogue[fp.os];
		const expected = new Set([
			...entry.bases.find((base) => base.id === fonts.base).fonts,
			...entry.groups
				.filter((group) => fonts.groups.includes(group.id))
				.flatMap((group) => group.fonts),
			...fonts.extra,
		]);
		assert.deepEqual(new Set(fonts.families), expected);
		assert.equal(fonts.families.length, expected.size);
	}
	// what a browser that cannot render a group asks for: never draw it
	const renderable = new Set(["cascadia"]);
	for (let i = 0; i < 30; i++) {
		const fp = generator.generate({
			os: "windows",
			conditions: {
				"fonts.groups": (groups) => groups.every((id) => renderable.has(id)),
			},
		});
		assert.ok(!fp.fonts.families.includes("Aptos"));
	}
	// a group for one locale stays off other devices
	for (let i = 0; i < 200; i++) {
		const fp = generator.generate({ os: "windows", locale: "en" });
		assert.ok(!fp.fonts.groups.includes("lang-de"));
		assert.ok(!fp.fonts.families.includes("DIN 1451"));
	}
	// the catalogue is the data release's, not part of a fingerprint's JSON
	const fp = generator.generate({ os: "linux" });
	assert.ok(fp.fontCatalogue instanceof FontCatalogue);
	assert.ok(!("fontCatalogue" in JSON.parse(JSON.stringify(fp))));
	assert.ok(!Object.keys(fp).includes("fontCatalogue"));
	const device = generator.generate({ os: "macos", source: "devices" });
	assert.ok(["sonoma", "tahoe26"].includes(device.fonts.base));
	assert.deepEqual(fontProblems(device), []);
});

test("older releases have only the font list", () => {
	for (const name of ["format2", "format1"]) {
		const generator = new Generator({ data: join(raw, "..", name), seed: 3 });
		assert.equal(generator.dataset.fontGroups, undefined);
		const fp = generator.generate({ browser: "chrome", os: "windows" });
		assert.ok(!("fonts.base" in fp.nodes));
		assert.deepEqual(fp.fonts, {
			base: null,
			groups: [],
			extra: [],
			families: fp.nodes.fonts ?? [],
		});
		// a release without font groups has none of the font rules
		fp.nodes.fonts = ["Menlo"];
		assert.deepEqual(fontProblems(fp), []);
	}
});

test("font contradictions are caught", () => {
	// One breaking edit per font rule, as tests/test_consistency.py has them.
	const generator = new Generator({ data: raw, seed: 11 });
	const catalogue = generator.dataset.fontGroups;
	const windows = generator.generate({
		os: "windows",
		locale: "en",
		conditions: {
			"fonts.groups": ["cascadia", "office"],
			"fonts.extra": ["Lato"],
		},
	});
	const linux = generator.generate({ os: "linux" });
	const german = generator.generate({
		os: "windows",
		locale: "de",
		conditions: { "fonts.groups": (groups) => groups.includes("lang-de") },
	});
	const phone = generator.generate({ os: "android" });
	for (const fp of [windows, linux, german, phone])
		assert.deepEqual(fontProblems(fp), []);

	const broken = (fp, edit) => {
		const copy = new Fingerprint(
			fp.nodes,
			fp.headers,
			fp.httpVersion,
			fp.source,
			fp.dataTag,
			fp.fontCatalogue,
		);
		edit(copy.nodes);
		return fontProblems(copy);
	};
	const setNode = (name, value) => (nodes) => {
		nodes[name] = value;
	};
	// The font nodes changed, and the list put together again as the library does.
	const setFonts = (parts) => (nodes) => {
		for (const [name, value] of Object.entries(parts))
			nodes[`fonts.${name}`] = value;
		nodes.fonts = catalogue.families(
			nodes["client.os"],
			nodes["fonts.base"],
			nodes["fonts.groups"],
			nodes["fonts.extra"],
		);
	};
	const fonts = windows.nodes.fonts;
	const without = (family) => fonts.filter((font) => font !== family);
	const differ = "fonts differ from their base, groups and extra";
	const extra = "extra font outside the OS's alacarte groups";

	// 1. the base belongs to the OS
	assert.ok(
		broken(linux, setFonts({ base: "win11" })).includes("font base of another OS"),
	);
	assert.ok(
		broken(windows, setNode("fonts.base", "ubuntu2404")).includes(
			"font base of another OS",
		),
	);
	// 2. the groups are bundles of that OS's catalogue
	for (const [fp, groups] of [
		[linux, ["office"]],
		[windows, ["web"]],
	])
		assert.ok(
			broken(fp, setFonts({ groups })).includes(
				"font group outside the OS's catalogue",
			),
		);
	// 3. the list is exactly the base, the groups and the extra families; a bundle is whole or absent
	assert.deepEqual(broken(windows, setNode("fonts", [...fonts, "Comic Sans MS"])), [
		differ,
	]);
	assert.deepEqual(broken(windows, setNode("fonts", without("Tahoma"))), [differ]);
	assert.deepEqual(broken(windows, setNode("fonts", without("Bodoni MT"))), [
		differ,
		"partial font bundle",
	]);
	// 4. no family that only another OS ships
	assert.ok(
		broken(windows, setNode("fonts", [...fonts, "Menlo"])).includes(
			"font of another OS",
		),
	);
	assert.ok(
		!broken(windows, setNode("fonts", [...fonts, "Comic Sans MS"])).includes(
			"font of another OS",
		),
	);
	// 5. extra families come from that OS's alacarte groups, once each
	for (const families of [["Lato", "Fira Code"], ["Aptos"], ["Lato", "Lato"]])
		assert.deepEqual(broken(windows, setFonts({ extra: families })), [extra]);
	// 6. a group for one locale is on a device that speaks it
	assert.equal(
		broken(german, setNode("navigator.language", "en-US")).at(-1),
		"font group for another locale",
	);
	assert.deepEqual(
		broken(windows, setFonts({ groups: ["cascadia", "lang-de", "office"] })),
		["font group for another locale"],
	);
	// 7. nothing is installed onto a phone's fonts
	assert.ok(
		broken(phone, setNode("fonts.extra", ["Lato"])).includes(
			"font groups on a mobile",
		),
	);
	assert.ok(
		broken(windows, setNode("client.device", "mobile")).includes(
			"font groups on a mobile",
		),
	);
	// 8. every baseFonts family is installed
	assert.deepEqual(
		broken(
			windows,
			setNode("baseFonts", { monospace: ["Consolas", "Menlo"], "sans-serif": [] }),
		),
		["baseFonts family missing from fonts"],
	);
});

test("the font-group catalogue is checked when the data is read", () => {
	const good = new Generator({ data: raw, seed: 1 }).dataset.fontGroups.raw;
	const edited = (edit) => {
		const copy = structuredClone(good);
		edit(copy);
		return lintFontGroups(copy);
	};
	assert.deepEqual(lintFontGroups(good), []);
	assert.deepEqual(
		edited((raw) => raw.windows.groups[3].fonts.push("Aptos")),
		["windows group web: Aptos is already in group office"],
	);
	assert.deepEqual(
		edited((raw) => raw.windows.groups[0].fonts.push("Segoe UI")),
		["windows group office: Segoe UI is already in base win11"],
	);
	assert.deepEqual(
		edited((raw) =>
			raw.windows.groups.push({ id: "office", kind: "bundle", fonts: ["Corbel"] }),
		),
		["windows: the id office is used more than once"],
	);
	assert.deepEqual(
		edited((raw) => {
			raw.windows.groups[0].kind = "pack";
		}),
		["windows group office: kind must be one of bundle, alacarte"],
	);
	assert.deepEqual(
		edited((raw) => {
			raw.windows.groups[0].fonts = [];
		}),
		["windows group office: fonts must be a non-empty list of family names"],
	);
	assert.deepEqual(
		edited((raw) => {
			raw.windows.groups[2].requiresLocale = "";
		}),
		["windows group lang-de: requiresLocale must be a language tag"],
	);
	assert.deepEqual(
		edited((raw) => {
			raw.chromeos = {};
		}),
		["chromeos: must hold bases and groups"],
	);
	assert.deepEqual(lintFontGroups([]), ["must be an object of operating systems"]);
	assert.throws(
		() => new FontCatalogue({ windows: { bases: [{ fonts: ["Arial"] }], groups: [] } }),
		DataError,
	);
	const catalogue = new FontCatalogue(good);
	assert.ok(catalogue.foreign("linux").has("Segoe UI"));
	assert.ok(!catalogue.foreign("linux").has("Lato"));
	assert.deepEqual(catalogue.families("chromeos", "win11", ["office"], []), []);

	// font nodes and their catalogue come together: a format-2 release with only the catalogue
	const directory = mkdtempSync(join(tmpdir(), "browserforge-fonts-"));
	try {
		const old = join(raw, "..", "format2");
		Dataset.load(old, { devices: join(old, "devices.jsonl.gz") }); // loads as it is
		const compact = process.env.BROWSERFORGE_COMPACT_FIXTURE;
		if (compact) {
			for (const name of ["headers.json.gz", "headers-order.json"])
				writeFileSync(join(directory, name), readFileSync(join(compact, name)));
			const definition = JSON.parse(
				gunzipSync(readFileSync(join(compact, "fingerprint.json.gz"))),
			);
			assert.deepEqual(definition.fontGroups, good);
			delete definition.fontGroups;
			writeFileSync(
				join(directory, "fingerprint.json.gz"),
				gzipSync(JSON.stringify(definition)),
			);
			assert.throws(() => Dataset.load(directory), /no fontGroups catalogue/);
			definition.fontGroups = good;
			definition.nodes = definition.nodes.filter(
				(node) => !node.name.startsWith("fonts.") && node.name !== "baseFonts",
			);
			writeFileSync(
				join(directory, "fingerprint.json.gz"),
				gzipSync(JSON.stringify(definition)),
			);
			assert.throws(() => Dataset.load(directory), /font groups but no fonts\.base/);
		}
	} finally {
		rmSync(directory, { recursive: true });
	}
});
