export type Client = [
	browser: string | null,
	major: number | null,
	os: string | null,
	device: string,
];

const firefox = /Firefox\/(\d+)\.\d+/;
const chrome = /(?:Headless)?Chrome\/(\d+)\.\d+\.\d+\.\d+/;
const safari = /Version\/(\d+)(?:\.\d+)?(?:\.\d+)? (?:Mobile\/\S+ )?Safari\//;
const browsers: ReadonlyArray<readonly [string, RegExp]> = [
	["firefox", firefox],
	["edge", /Edg(?:e|A|iOS)?\/(\d+)\.\d+\.\d+\.\d+/],
	["opera", /OPR\/(\d+)/],
	["chrome", chrome],
];

export function parseUserAgent(ua: string): Client {
	let browser: string | null = null;
	let major: number | null = null;
	const ios = /(?:iPhone|iPad|iPod).* OS (\d+)(?:_\d+)?/.exec(ua);
	if (ios && !firefox.test(ua) && !chrome.test(ua)) {
		browser = "safari";
		major = Number(safari.exec(ua)?.[1] ?? ios[1]);
	} else {
		for (const [name, pattern] of browsers) {
			const match = pattern.exec(ua);
			if (!match) continue;
			browser = name;
			major = Number(match[1]);
			break;
		}
		const match = safari.exec(ua);
		if (browser === null && match && !ua.includes("Chrome")) {
			browser = "safari";
			major = Number(match[1]);
		}
	}
	let os: string | null = null;
	if (ua.includes("Android")) os = "android";
	else if (/iPhone|iPad|iPod/.test(ua)) os = "ios";
	else if (ua.includes("Windows")) os = "windows";
	else if (/Macintosh|Mac OS X/.test(ua)) os = "macos";
	else if (ua.includes("CrOS")) os = "chromeos";
	else if (/Linux|X11/.test(ua)) os = "linux";
	const device =
		os === "android" || os === "ios" || ua.includes("Mobile")
			? "mobile"
			: "desktop";
	return [browser, major, os, device];
}
