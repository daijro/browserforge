"""Check npm publishing status, distinguishing a 404 from a registry outage."""

from __future__ import annotations

import argparse
import json
from urllib.error import HTTPError
from urllib.request import urlopen


def get_release(package: str, version: str) -> dict | None:
    url = f'https://registry.npmjs.org/{package}/{version}'
    try:
        with urlopen(url, timeout=30) as response:
            return json.load(response)
    except HTTPError as error:
        if error.code == 404:
            return None
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package', choices=('browserforge-js', 'browserforge-data'))
    parser.add_argument('version')
    args = parser.parse_args()

    published = get_release(args.package, args.version) is not None
    print(f'published={str(published).lower()}')
    if args.package == 'browserforge-data' and not published:
        latest = get_release(args.package, 'latest')
        historical = latest and tuple(map(int, latest['version'].split('.'))) > tuple(
            map(int, args.version.split('.'))
        )
        print(f'dist_tag={"historical" if historical else "latest"}')


if __name__ == '__main__':
    main()
