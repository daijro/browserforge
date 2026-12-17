"""The browserforge command: generate, trace, inspect and package data releases.

python -m browserforge generate --browser firefox --os windows --count 3
python -m browserforge trace hardwareConcurrency --browser chrome --condition 'cpu.arch="arm"'
python -m browserforge info
"""

import argparse
import json
import sys
from typing import Any, Dict, List, Optional, Sequence

from .core.dataset import Dataset
from .core.errors import BrowserForgeError
from .core.generator import Generator, Screen


def _value(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return text


def _conditions(items: Optional[List[str]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for item in items or ():
        if '=' not in item:
            raise SystemExit(f'--condition takes path=value (value as JSON, or a bare string): {item!r}')
        path, text = item.split('=', 1)
        value = _value(text)
        # a JSON array of alternatives would read as one list value; --condition path=a --condition
        # path=b is not alternatives either. Alternatives are written path~=["a","b"].
        if path.endswith('~'):
            path, value = path[:-1], tuple(value)
        out[path] = value
    return out


def _filters(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        '--browser', action='append', help='chrome, firefox, safari, edge, opera... (repeatable)'
    )
    parser.add_argument('--os', action='append', help='windows, macos, linux, android, ios (repeatable)')
    parser.add_argument('--device', action='append', help='desktop or mobile (repeatable)')
    parser.add_argument('--locale', action='append', help='first language, e.g. en-US or de (repeatable)')
    parser.add_argument('--min-width', type=int)
    parser.add_argument('--max-width', type=int)
    parser.add_argument('--min-height', type=int)
    parser.add_argument('--max-height', type=int)
    parser.add_argument(
        '--condition', action='append', metavar='PATH=VALUE',
        help='a node or path equal to a JSON value; PATH~=[a,b] for alternatives (repeatable)',
    )  # fmt: skip
    parser.add_argument('--source', choices=('network', 'devices'), default='network')
    parser.add_argument('--gpu', choices=('hardware', 'software', 'any'), default='hardware',
                        help='real GPUs (default), software renderers only, or both')


def _common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument('--data', help='data directory (default: BROWSERFORGE_DATA, then the bundled model)')
    parser.add_argument('--devices', help='devices.jsonl.gz of real devices, for --source devices')
    parser.add_argument('--seed', type=int, help='seed for reproducible draws')


def _kwargs(args: argparse.Namespace) -> Dict[str, Any]:
    screen = Screen(args.min_width, args.max_width, args.min_height, args.max_height)
    return {
        'browser': args.browser,
        'os': args.os,
        'device': args.device,
        'locale': args.locale,
        'screen': screen if screen.is_set() else None,
        'conditions': _conditions(args.condition),
        'source': args.source,
        'gpu': args.gpu,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog='browserforge', description=__doc__.split('\n\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)

    p = sub.add_parser('generate', help='generate fingerprints, one JSON line each')
    _common(p)
    _filters(p)
    p.add_argument('--http-version', choices=('1', '2'))
    p.add_argument('--count', type=int, default=1)

    p = sub.add_parser('headers', help='generate navigation headers alone, one JSON line each')
    _common(p)
    p.add_argument('--browser', action='append')
    p.add_argument('--os', action='append')
    p.add_argument('--device', action='append')
    p.add_argument('--locale', action='append', help='Accept-Language languages, in order')
    p.add_argument('--http-version', choices=('1', '2'))
    p.add_argument('--user-agent')
    p.add_argument('--count', type=int, default=1)

    p = sub.add_parser('trace', help='the distribution of a node given conditions')
    _common(p)
    _filters(p)
    p.add_argument('target')

    p = sub.add_parser('values', help='every value a node takes')
    _common(p)
    p.add_argument('path')

    p = sub.add_parser('info', help='what the data release holds')
    _common(p)

    p = sub.add_parser('audit', help='generate fingerprints and check each agrees with itself; exit 1 on any failure')
    _common(p)
    p.add_argument('--count', type=int, default=10000)
    p.add_argument('--gpu', choices=('hardware', 'software', 'any'), default='hardware',
                   help='the kind of GPU to generate and check for')

    p = sub.add_parser('compact', help='write a release as the compact files the packages bundle')
    p.add_argument('release', help='a release directory, as fp-process publishes it')
    p.add_argument('out')

    for name in ('update', 'remove'):
        sub.add_parser(name, help='deprecated: the data is bundled with the package')

    args = parser.parse_args(argv)
    if args.command in ('update', 'remove'):
        print('DEPRECATED: BrowserForge data is bundled with the package; nothing to download.')
        return 0
    try:
        if args.command == 'compact':
            manifest = Dataset.load(args.release).write_compact(args.out)
            print(json.dumps(manifest['files'], indent=1))
            return 0
        generator = Generator(args.data, devices=args.devices, seed=args.seed)
        if args.command == 'audit':
            from .core.consistency import audit

            report = audit(generator, args.count, args.gpu)
            print(json.dumps(report, indent=1, ensure_ascii=False))
            return 1 if report['failed'] else 0
        if args.command == 'generate':
            kwargs = _kwargs(args)
            for _ in range(args.count):
                fp = generator.generate(http_version=args.http_version, **kwargs)
                print(fp.dumps())
        elif args.command == 'headers':
            for _ in range(args.count):
                print(json.dumps(generator.headers(
                    browser=args.browser, os=args.os, device=args.device, locale=args.locale,
                    http_version=args.http_version, user_agent=args.user_agent,
                )))  # fmt: skip
        elif args.command == 'trace':
            kwargs = _kwargs(args)
            for value, p in generator.trace(args.target, **kwargs):
                print(f'{p:.6f}\t{json.dumps(value, ensure_ascii=False)}')
        elif args.command == 'values':
            for value in generator.values(args.path):
                print(json.dumps(value, ensure_ascii=False))
        elif args.command == 'info':
            ds = generator.dataset
            info = {
                'tag': ds.tag,
                'format': ds.manifest.get('format', 1),
                'directory': str(ds.directory),
                'devices': ds.manifest.get('devices'),
                'k': (ds.manifest.get('browserforge') or {}).get('k', ds.manifest.get('k')),
                'nodes': len(ds.fingerprint.nodes),
                'browsers': generator.values('client.browser'),
                'operatingSystems': generator.values('client.os'),
                'realDevices': ds.has_devices,
            }
            print(json.dumps(info, indent=1))
    except BrowserForgeError as e:
        print(f'browserforge: {e}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
