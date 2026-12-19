# Migrate Camoucore from fpgen

Install `browserforge` in the Python launchers and `browserforge-js` in the
TypeScript launchers. Each release bundles the weekly model, so pin the same
version in both environments to get the same model. Use a long-lived generator per selected data directory.

| Current usage | BrowserForge |
| --- | --- |
| Python `fpgen.Generator().generate(browser="Firefox", **conditions)` | `Generator().generate(browser="firefox", conditions=conditions)` |
| TypeScript `generate({ browser, os }, conditions)` | `generator.generate({ browser, os, conditions })` |
| Python `trace(target=..., browser=..., **conditions)` | `generator.trace(target, browser=..., conditions=conditions)` |
| TypeScript `trace(target, constraints, conditions)` | `generator.trace(target, { ...constraints, conditions })` |
| Distribution entries with `.value` and `.probability` | Unpack `(value, probability)` in Python or `[value, probability]` in TypeScript |
| `_lookup_possibilities(node)` | `generator.values(path)` |
| `ensureModel` and `setModelDir` | Construct the generator with the installed data package, a data directory, or `BROWSERFORGE_DATA` |
| `fpgen.exceptions.RestrictiveConstraints` | Import `RestrictiveConstraints` from `browserforge` or `browserforge-js` |

Pass browser, OS, screen, and locale as generator options and other node tests
under `conditions`. Convert nested conditions into dotted paths if the old
caller expected implicit flattening. For fallback draws, handle both
`InvalidConstraints` and `RestrictiveConstraints`. Preserve separate error
handling for model loading and migration errors.

## Adapt the launcher mapper

Use the same launcher configuration keys while replacing the fingerprint paths
in the `fpgen.yml` inputs or in the mapper. Check the installed data release
with `generator.nodes` before wiring optional fields.

| fpgen input | BrowserForge input |
| --- | --- |
| `navigator.userAgent`, `navigator.platform`, `navigator.hardwareConcurrency` | `fingerprint.get("userAgent")`, `get("platform")`, `get("hardwareConcurrency")` |
| `navigator.language` and `navigator.languages` | `get("navigator.language")` and `get("navigator.languages")` |
| `screen.width`, `screen.availHeight` | `get("screen.width")`, `get("screen.availHeight")` |
| `window.outerHeight`, `window.screenX`, `window.screenY`, `window.devicePixelRatio` | Read `screen.outerHeight`, `screen.screenX`, `window.screenY`, and `screen.devicePixelRatio` when present |
| `gpu.vendor`, `gpu.renderer` | Read `videoCard.vendor` and `videoCard.renderer` |
| `allFonts`, `languages`, `permissions.*` | Read `fonts`, `navigator.languages`, and `permissions.values.*` |
| `headers.accept-encoding[0]` | Read the string `headers["accept-encoding"]` for HTTP/2 or `headers["Accept-Encoding"]` for HTTP/1.1 |

The browser major version is available as `browser_version` in Python or
`browserVersion` in TypeScript. If a launcher rewrites a generated value such
as the user agent, update the corresponding request headers from the same
launcher inputs. Exercise the launcher config tests for both Chrome and Firefox
with the first production data package before switching the dependency.

## Fonts: base, groups, and extra families

From BrowserForge 2.1 and data release format 3, a fingerprint's fonts are
drawn as an OS base, font groups, and extra families. `get("fonts")` still
returns the full list, computed from those parts, so a mapper that reads it
keeps working. Formats 1 and 2 still load and behave as before.

| Need | BrowserForge |
| --- | --- |
| The full family list | `fingerprint.fonts.families`, or `get("fonts")` as before |
| The OS version's font set | `fingerprint.fonts.base` (`get("fonts.base")`) |
| Installed font groups | `fingerprint.fonts.groups` (`get("fonts.groups")`) |
| Families installed one by one | `fingerprint.fonts.extra` (`get("fonts.extra")`) |
| Which families an id stands for | `generator.dataset.font_groups.raw` in Python, `generator.dataset.fontGroups.raw` in TypeScript: per OS, `bases` and `groups` |
| Only groups the browser can render | `conditions={"fonts.groups": lambda groups: set(groups) <= renderable}`, or `{ "fonts.groups": (groups) => groups.every((id) => renderable.has(id)) }` |
| The distribution of group sets | `generator.trace("fonts.groups", os="windows")` |

A launcher that drew its own font list from units and odds can take
`fonts.base`, `fonts.groups`, and `fonts.extra` instead and keep one source for
them. A group is always whole: a browser that can render only part of a group
should exclude the group with a condition, not filter its families out of the
list afterwards. To give an identity that was stored before format 3 its
groups, draw from `trace("fonts.groups", ...)` with the identity's own seed and
store the result with it: the weekly model's odds move.

With format 3 data, `fonts` is not a network node for desktop devices, so
`trace("fonts")`, `values("fonts")`, and a condition on `fonts` describe only
devices without a base (phones). Put conditions on the three parts.

The consistency checks (`browserforge.core.consistency.problems` in Python,
`fontProblems` in TypeScript) hold a format-3 fingerprint's fonts to its
catalogue: the base and groups belong to its OS, the list is exactly their
families plus the extra ones, no bundle is partial, extra families come from
the OS's alacarte groups, a group for one locale matches the first language,
phones have none, and every `baseFonts` family is in the list.

## Coverage against the pinned fpgen model

The reference is the 120-node fpgen `model-2/2026` pinned by Camoucore.
The same model was sampled for Chrome and Firefox. BrowserForge can carry all
nodes its dataset exports. Corpus coverage depends on the collector, the
normalizer, and the number of devices that share each value.

| fpgen field family | BrowserForge coverage |
| --- | --- |
| Browser, OS, client, platform, navigator, screen, window | Core launcher values are captured. Browser and OS use `client.*`, viewport fields are split across `screen` and `window.screenY`, and detailed client and platform metadata have a different shape. |
| GPU, WebGL, WebGPU | `videoCard` supplies GPU identity. Recorded WebGL contexts carry renderer, typed parameters, extensions, and shader precision. WebGPU carries the recorded default adapter, features, limits, and canvas format. Other adapter preferences and dedicated WebGPU experiments require their own measurements. |
| Locales, voices, fonts, styles, display, media queries | The corpus carries navigator languages, Intl defaults, speech voices, fonts and base-font matches, system styles, refresh rate, and sampled media queries. The default voice's language is available when a default voice is reported. Exact CSS device-size and aspect-ratio query results need dedicated measurements. |
| Media, permissions, privacy, document, browser features | Media-device counts, RTC codec objects, EME results for the tested request, MIME support, permission outcomes for tested names, document geometry, and browser features are available. The probe sets and output types differ for some permissions, MIME types, DRM, Privacy Sandbox, and Cast. EME needs a codec and robustness matrix where the launcher uses those values. |
| Audio and hardware codecs | Audio context is exported. fpgen's audio signal window, hash, and parameter table need an equivalent probe contract for interchange. The WebCodecs support matrix records which configurations the API accepts. A `prefer-hardware` result gives the browser's response to a hint. [WebCodecs hardware acceleration](https://www.w3.org/TR/webcodecs/#hardware-acceleration) |
| Navigation headers and transport | BrowserForge returns ordered HTTP/1.1 and HTTP/2 headers. Header values are strings, and fetch metadata describes document navigation. The corpus has its own HTTP/2, HTTP/3, and TLS/QUIC observations. fpgen's Scrapfly TLS format and HTTP/2 frame sequence are separate contracts. |
| Region and optional fields | The export carries country. Region would require a separate source. Some fpgen nodes, including `plugins.plugins`, `plugins.mimeTypes`, and `webauthnCapabilities`, are missing-valued throughout the pinned model. BrowserForge can carry recorded plugin and WebAuthn values when available. |

Before changing the launcher dependency, validate populated WebGL, WebGPU,
voices, RTC, and media fields by browser and OS against a production data
release. WebGPU and WebGL values, speech voices, and codec results can be
missing even in an otherwise usable fingerprint.
