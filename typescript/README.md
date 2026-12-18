# BrowserForge for Node.js

Generate browser fingerprints and navigation headers with the CamouBrowser corpus.

```bash
npm install browserforge-js
```

```ts
import { Generator } from "browserforge-js";

const generator = new Generator({ seed: 42 });
const fingerprint = generator.generate({ browser: "firefox", os: "windows" });
console.log(fingerprint.userAgent, fingerprint.headers);
console.log(generator.trace("screen.width", { browser: "firefox" }));

// A machine with no GPU renders WebGL in software: match it.
const honest = generator.generate({ os: "linux", gpu: "software" });

// How the font list is made up: the OS base, the font groups on top, single families.
const { base, groups, extra, families } = fingerprint.fonts;
```

Requires Node.js 20 or newer. The package bundles the weekly model, the same
one the Python package ships. To use other data, supply a raw or compact data
directory with `new Generator({ data: "/path/to/release" })` or
`BROWSERFORGE_DATA`. See the
[BrowserForge documentation](https://github.com/daijro/browserforge#readme) for
conditions, recorded devices, and the Python API.
