import { randomBytes } from "node:crypto";

const TWO_32 = 2 ** 32;

function mix32(value: number): number {
	value = Math.imul(value ^ (value >>> 16), 0x21f0aaad);
	value = Math.imul(value ^ (value >>> 15), 0x735a2d97);
	return (value ^ (value >>> 15)) >>> 0;
}

function rotate(value: number, amount: number): number {
	return (value << amount) | (value >>> (32 - amount));
}

/** xoshiro128** with the same 32-bit operations as the Python implementation. */
export class Rng {
	private state: number[];

	constructor(seed?: number) {
		if (seed === undefined) {
			const bytes = randomBytes(7);
			seed =
				bytes.readUInt32LE(0) + (bytes.readUIntLE(4, 3) & 0x1fffff) * TWO_32;
		}
		if (!Number.isSafeInteger(seed) || seed < 0) {
			throw new RangeError("seed must be an integer from 0 to 2**53 - 1");
		}
		const lo = seed >>> 0;
		const hi = Math.floor(seed / TWO_32);
		this.state = Array.from({ length: 4 }, (_, index) => {
			const i = index + 1;
			return mix32(lo + i * 0x9e3779b9) ^ mix32(hi ^ Math.imul(i, 0x632be5ab));
		});
		if (this.state.every((value) => !value)) this.state[0] = 1;
	}

	random(): number {
		const state = this.state;
		const result = Math.imul(rotate(Math.imul(state[1], 5), 7), 9) >>> 0;
		const shift = state[1] << 9;
		state[2] ^= state[0];
		state[3] ^= state[1];
		state[1] ^= state[2];
		state[0] ^= state[3];
		state[2] ^= shift;
		state[3] = rotate(state[3], 11);
		return result / TWO_32;
	}

	below(count: number): number {
		return Math.floor(this.random() * count);
	}
}
