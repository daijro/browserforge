# BrowserForge for Node.js

Generate browser fingerprints and navigation headers with the CamouBrowser corpus.

```bash
npm install browserforge-js browserforge-data
```

```ts
import { Generator } from "browserforge-js";

const generator = new Generator({ seed: 42 });
const fingerprint = generator.generate({ browser: "firefox", os: "windows" });
console.log(fingerprint.userAgent, fingerprint.headers);
console.log(generator.trace("screen.width", { browser: "firefox" }));
```

Requires Node.js 20 or newer. Supply a raw or compact data directory with
`new Generator({ data: "/path/to/release" })` or `BROWSERFORGE_DATA`. See the
[BrowserForge documentation](https://github.com/daijro/browserforge#readme) for
conditions, recorded devices, and the Python API.
