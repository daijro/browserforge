export class BrowserForgeError extends Error {
	constructor(message: string, options?: ErrorOptions) {
		super(message, options);
		this.name = new.target.name;
	}
}

export class DataError extends BrowserForgeError {}
export class InvalidNode extends BrowserForgeError {}
export class InvalidConstraints extends BrowserForgeError {}
export class RestrictiveConstraints extends BrowserForgeError {}
