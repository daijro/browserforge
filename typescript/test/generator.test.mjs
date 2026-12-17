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
	Generator,
	InvalidConstraints,
	InvalidNode,
	gpuKind,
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
	];
	assert.deepEqual(
		actual.map((fp) => ({
			fingerprint: fp.toJSON(),
			headerOrder: Object.keys(fp.headers),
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
