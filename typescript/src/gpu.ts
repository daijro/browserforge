// What kind of GPU a videoCard node names: a real one, a software renderer, or a virtual one.
// Mirrors browserforge/core/gpu.py.

import type { Value } from "./values.js";

// Renderers that draw on the CPU: what a browser uses on a machine without a usable GPU.
// Windows' WARP (Microsoft Basic Render Driver), Chromium's SwiftShader, Mesa's llvmpipe/softpipe.
const SOFTWARE = /Basic Render Driver|SwiftShader|llvmpipe|softpipe/i;
// A hypervisor's GPU: only honest inside that exact virtual machine.
const VIRTUAL = /VMware|VirtualBox|Parallels|Hyper-V|QEMU|virgl|Virtio|Citrix/i;

export type GpuKind = "hardware" | "software" | "any";
export const GPU_KINDS: readonly GpuKind[] = ["hardware", "software", "any"];

/** "hardware", "software" or "virtual" for a videoCard value; undefined when it names no GPU. */
export function gpuKind(
	card: Value | undefined,
): "hardware" | "software" | "virtual" | undefined {
	if (!card || typeof card !== "object" || Array.isArray(card)) return undefined;
	const record = card as Record<string, Value>;
	const text = `${record.vendor ?? ""} ${record.renderer ?? ""}`;
	if (VIRTUAL.test(text)) return "virtual";
	if (SOFTWARE.test(text)) return "software";
	return "hardware";
}

/** A videoCard condition for generate({ gpu }): "hardware" also allows no GPU value at all. */
export function gpuTest(wanted: GpuKind): (card: Value) => boolean {
	if (!GPU_KINDS.includes(wanted))
		throw new TypeError(`gpu must be one of ${GPU_KINDS.join(", ")}, not ${String(wanted)}`);
	if (wanted === "software") return (card) => gpuKind(card) === "software";
	return (card) => {
		const kind = gpuKind(card);
		return kind === "hardware" || kind === undefined;
	};
}
