// Font groups: a device's fonts as one OS base, the groups installed on top, and loose families.
//
// A format-3 release does not store whole font lists. Its fingerprint network draws three nodes,
//
//   fonts.base     the id of the OS version's own font set (null on a device without one, a phone)
//   fonts.groups   the ids of the bundles installed on top, sorted
//   fonts.extra    single families from the OS's alacarte pools, sorted
//
// and carries the catalogue that says which families each id stands for (`fontGroups`, beside the
// network's nodes): per OS, `bases` [{id, fonts}] and `groups` [{id, kind, fonts, requiresLocale?}].
// A "bundle" is installed whole or not at all; an "alacarte" group is a pool single families are
// picked from, and is never drawn as a group. `requiresLocale` names the first language a group
// needs. Within one OS no family is in two places, so a list is put together in one way only.
//
// `fonts`, the full list every release has had, is computed from the three: the base's families,
// the drawn groups' and the extra ones, sorted.
//
// The network draws the groups from the device's class and base, not its language, so a group that
// needs a locale can be drawn for a device that does not speak it. Such a group is dropped from the
// fingerprint (`composeFonts`): the catalogue's rule decides, as it does in the consistency checks.
//
// The twin of browserforge/core/fonts.py, and of the font rules in core/consistency.py.
import { DataError } from "./errors.js";
import { isRecord, type Nodes, type Value } from "./values.js";

export const FONT_NODES = ["fonts.base", "fonts.groups", "fonts.extra"] as const;
const KINDS = ["bundle", "alacarte"];

export interface FontBase {
	id: string;
	fonts: string[];
}

export interface FontGroup {
	id: string;
	kind: "bundle" | "alacarte";
	fonts: string[];
	requiresLocale?: string;
}

/** A release's `fontGroups`: per operating system, its font bases and groups. */
export type FontGroups = Record<string, { bases: FontBase[]; groups: FontGroup[] }>;

/** A fingerprint's fonts. */
export interface Fonts {
	/** The id of the OS base, or null (a release without font groups, or a phone). */
	base: string | null;
	/** The ids of the font groups installed on top of it. */
	groups: string[];
	/** Families installed one by one. */
	extra: string[];
	/** Every family, sorted: what `nodes.fonts` holds. */
	families: string[];
}

function strings(value: unknown): string[] {
	return Array.isArray(value)
		? value.filter((item): item is string => typeof item === "string")
		: [];
}

/** Sorted by code point, as Python sorts strings. */
function sorted(values: Iterable<string>): string[] {
	return [...values].sort((a, b) => {
		const left = Array.from(a);
		const right = Array.from(b);
		for (let i = 0; i < left.length && i < right.length; i++) {
			const difference = left[i].codePointAt(0)! - right[i].codePointAt(0)!;
			if (difference) return difference;
		}
		return left.length - right.length;
	});
}

function lintFonts(where: string, entry: Nodes, problems: string[]): string[] {
	const fonts = entry.fonts;
	if (
		!Array.isArray(fonts) ||
		!fonts.length ||
		fonts.some((font) => typeof font !== "string" || !font)
	) {
		problems.push(`${where}: fonts must be a non-empty list of family names`);
		return [];
	}
	if (new Set(fonts).size !== fonts.length)
		problems.push(`${where}: lists a family more than once`);
	return fonts as string[];
}

/** Every rule a catalogue breaks; [] when it is sound. fp-process holds the same rules. */
export function lintFontGroups(raw: unknown): string[] {
	if (!isRecord(raw)) return ["must be an object of operating systems"];
	const problems: string[] = [];
	for (const [os, entry] of Object.entries(raw)) {
		if (
			!isRecord(entry) ||
			!Array.isArray(entry.bases) ||
			!Array.isArray(entry.groups)
		) {
			problems.push(`${os}: must hold bases and groups`);
			continue;
		}
		const ids: string[] = [];
		const inBase = new Map<string, string>();
		for (const base of entry.bases) {
			if (!isRecord(base) || typeof base.id !== "string" || !base.id) {
				problems.push(`${os}: a base without an id`);
				continue;
			}
			ids.push(base.id);
			for (const family of lintFonts(`${os} base ${base.id}`, base, problems)) {
				if (!inBase.has(family)) inBase.set(family, base.id);
			}
		}
		const inGroup = new Map<string, string>();
		for (const group of entry.groups) {
			if (!isRecord(group) || typeof group.id !== "string" || !group.id) {
				problems.push(`${os}: a group without an id`);
				continue;
			}
			const where = `${os} group ${group.id}`;
			ids.push(group.id);
			if (typeof group.kind !== "string" || !KINDS.includes(group.kind))
				problems.push(`${where}: kind must be one of ${KINDS.join(", ")}`);
			const locale = group.requiresLocale ?? "x";
			if (typeof locale !== "string" || !locale)
				problems.push(`${where}: requiresLocale must be a language tag`);
			for (const family of new Set(lintFonts(where, group, problems))) {
				if (inBase.has(family))
					problems.push(
						`${where}: ${family} is already in base ${inBase.get(family)}`,
					);
				if (inGroup.has(family))
					problems.push(
						`${where}: ${family} is already in group ${inGroup.get(family)}`,
					);
				else inGroup.set(family, group.id);
			}
		}
		const repeated = new Set(ids.filter((id, i) => ids.indexOf(id) !== i));
		for (const id of sorted(repeated))
			problems.push(`${os}: the id ${id} is used more than once`);
	}
	return problems;
}

/** A release's `fontGroups`, checked: the families behind every base and group id. */
export class FontCatalogue {
	readonly raw: FontGroups;
	private readonly baseFonts = new Map<string, Map<string, string[]>>();
	private readonly groupsById = new Map<string, Map<string, FontGroup>>();
	private readonly foreignFonts = new Map<string, ReadonlySet<string>>();

	constructor(raw: unknown) {
		const problems = lintFontGroups(raw);
		if (problems.length)
			throw new DataError(
				`font groups of the data release: ${problems.join("; ")}`,
			);
		this.raw = raw as FontGroups;
		for (const [os, entry] of Object.entries(this.raw)) {
			this.baseFonts.set(
				os,
				new Map(entry.bases.map((base) => [base.id, [...base.fonts]])),
			);
			this.groupsById.set(
				os,
				new Map(entry.groups.map((group) => [group.id, group])),
			);
		}
	}

	/** {base id: families} of an OS (empty for one the catalogue does not describe). */
	bases(os: string | null): ReadonlyMap<string, string[]> {
		return this.baseFonts.get(os ?? "") ?? new Map();
	}

	/** {group id: group} of an OS. */
	groups(os: string | null): ReadonlyMap<string, FontGroup> {
		return this.groupsById.get(os ?? "") ?? new Map();
	}

	/**
	 * The full list a base, groups and extra families make, sorted. Ids the OS does not have add
	 * nothing (the consistency rules report them).
	 */
	families(os: string | null, base: unknown, groups: unknown, extra: unknown): string[] {
		const out = new Set<string>(
			typeof base === "string" ? (this.bases(os).get(base) ?? []) : [],
		);
		const known = this.groups(os);
		for (const group of strings(groups))
			for (const family of known.get(group)?.fonts ?? []) out.add(family);
		for (const family of strings(extra)) out.add(family);
		return sorted(out);
	}

	/** Whether a device with this first language can have the group (requiresLocale). */
	applies(os: string | null, group: string, language: unknown): boolean {
		const required = this.groups(os).get(group)?.requiresLocale;
		if (!required) return true;
		return (
			typeof language === "string" &&
			language.toLowerCase().startsWith(required.toLowerCase())
		);
	}

	/** Families that come with another OS and that this OS has in no base or group. */
	foreign(os: string | null): ReadonlySet<string> {
		const key = os ?? "";
		let found = this.foreignFonts.get(key);
		if (!found) {
			const own = new Set<string>();
			for (const fonts of this.bases(os).values())
				for (const family of fonts) own.add(family);
			for (const group of this.groups(os).values())
				for (const family of group.fonts) own.add(family);
			const others = new Set<string>();
			for (const [name, bases] of this.baseFonts) {
				if (name === key) continue;
				for (const fonts of bases.values())
					for (const family of fonts) if (!own.has(family)) others.add(family);
			}
			found = others;
			this.foreignFonts.set(key, found);
		}
		return found;
	}
}

/** navigator.language, or the first of navigator.languages. */
export function firstLanguage(nodes: Nodes): string | null {
	const language = nodes["navigator.language"];
	if (typeof language === "string") return language;
	const languages = nodes["navigator.languages"];
	return Array.isArray(languages) && typeof languages[0] === "string"
		? languages[0]
		: null;
}

function osOf(nodes: Nodes): string | null {
	const os = nodes["client.os"];
	return typeof os === "string" ? os : null;
}

/**
 * Sets nodes.fonts from fonts.base, fonts.groups and fonts.extra (in place); returns nodes.
 *
 * Nothing changes without a catalogue or without the three nodes (an older release). A device with
 * no base (a phone) keeps the list the release recorded for it, when it has one. A group that needs
 * another locale than the device's first language is dropped, with its families.
 */
export function composeFonts(nodes: Nodes, catalogue?: FontCatalogue): Nodes {
	if (!catalogue || !Object.hasOwn(nodes, "fonts.base")) return nodes;
	const base = nodes["fonts.base"];
	if (base === null) {
		if (!Object.hasOwn(nodes, "fonts")) nodes.fonts = null;
		return nodes;
	}
	const os = osOf(nodes);
	const groups = nodes["fonts.groups"];
	const language = firstLanguage(nodes);
	const kept = strings(groups).filter((group) =>
		catalogue.applies(os, group, language),
	);
	const dropped = Array.isArray(groups) && kept.length !== groups.length;
	if (dropped) nodes["fonts.groups"] = kept;
	const families = catalogue.families(os, base, kept, nodes["fonts.extra"]);
	nodes.fonts = families;
	const baseFonts = nodes.baseFonts;
	if (dropped && isRecord(baseFonts)) {
		// A dropped group's families no longer measure like anything: they are not installed.
		const have = new Set(families);
		nodes.baseFonts = Object.fromEntries(
			Object.entries(baseFonts).map(([generic, matches]) => [
				generic,
				Array.isArray(matches)
					? matches.filter(
							(family) => typeof family === "string" && have.has(family),
						)
					: matches,
			]),
		);
	}
	return nodes;
}

/** The Fonts of a fingerprint's nodes. */
export function fontsOf(nodes: Nodes): Fonts {
	const base = nodes["fonts.base"];
	return {
		base: typeof base === "string" ? base : null,
		groups: strings(nodes["fonts.groups"]),
		extra: strings(nodes["fonts.extra"]),
		families: strings(nodes.fonts),
	};
}

function text(value: Value | undefined): string | null {
	return typeof value === "string" ? value : null;
}

/**
 * The contradictions in a fingerprint's fonts, for a data release that draws them as an OS base,
 * font groups and extra families (format 3); [] for an older release, which has only a list.
 *
 * core/consistency.py holds the same rules, with the same wording.
 */
export function fontProblems(fingerprint: {
	readonly nodes: Nodes;
	readonly fontCatalogue?: FontCatalogue;
}): string[] {
	const { nodes, fontCatalogue: catalogue } = fingerprint;
	if (!catalogue || !Object.hasOwn(nodes, "fonts.base")) return [];
	const out: string[] = [];
	const os = osOf(nodes);
	const device = text(nodes["client.device"]);
	const base = nodes["fonts.base"];
	const groups: Value[] = Array.isArray(nodes["fonts.groups"])
		? nodes["fonts.groups"]
		: [];
	const extra: Value[] = Array.isArray(nodes["fonts.extra"])
		? nodes["fonts.extra"]
		: [];
	const fonts: Value[] | null = Array.isArray(nodes.fonts) ? nodes.fonts : null;
	const known = catalogue.groups(os);
	const group = (id: Value) =>
		typeof id === "string" ? known.get(id) : undefined;

	// 1. The base is one of the OS's own.
	if (base !== null && !(typeof base === "string" && catalogue.bases(os).has(base)))
		out.push("font base of another OS");
	if (base === null && (groups.length || extra.length))
		out.push("font groups without a base");
	// 2. Every group is a bundle of that OS.
	if (groups.some((id) => group(id)?.kind !== "bundle"))
		out.push("font group outside the OS's catalogue");
	if (base !== null) {
		// 3. The list is the base, the groups and the extra families, exactly: nothing more, nothing
		// less, and a bundle is there whole or not at all.
		const have = new Set(strings(fonts));
		const expected = catalogue.families(os, base, groups, extra);
		if (
			fonts === null ||
			have.size !== fonts.length ||
			have.size !== expected.length ||
			expected.some((family) => !have.has(family))
		)
			out.push("fonts differ from their base, groups and extra");
		for (const candidate of known.values()) {
			if (candidate.kind !== "bundle") continue;
			const present = candidate.fonts.filter((family) => have.has(family)).length;
			if (present > 0 && present < candidate.fonts.length) {
				out.push("partial font bundle");
				break;
			}
		}
		// 4. No family that only another OS ships.
		const foreign = catalogue.foreign(os);
		if ([...have].some((family) => foreign.has(family)))
			out.push("font of another OS");
	}
	// 5. Extra families come from the OS's alacarte pools, once each, and repeat nothing.
	const loose = new Set<string>();
	for (const candidate of known.values())
		if (candidate.kind === "alacarte")
			for (const family of candidate.fonts) loose.add(family);
	const extras = strings(extra);
	if (
		new Set(extras).size !== extra.length ||
		extras.some((family) => !loose.has(family))
	)
		out.push("extra font outside the OS's alacarte groups");
	// 6. A group for one locale is on a device that speaks it.
	const language = firstLanguage(nodes);
	if (
		groups.some(
			(id) => typeof id === "string" && !catalogue.applies(os, id, language),
		)
	)
		out.push("font group for another locale");
	// 7. Nothing is installed onto a phone's fonts.
	if (
		(device === "mobile" || device === "tablet") &&
		(base !== null || groups.length || extra.length)
	)
		out.push(`font groups on a ${device}`);
	// 8. A family that measures like a generic one (baseFonts) is installed.
	const baseFonts = nodes.baseFonts;
	if (fonts !== null && isRecord(baseFonts)) {
		const have = new Set(strings(fonts));
		if (
			Object.values(baseFonts).some(
				(families) =>
					Array.isArray(families) &&
					families.some(
						(family) => typeof family !== "string" || !have.has(family),
					),
			)
		)
			out.push("baseFonts family missing from fonts");
	}
	return out;
}
