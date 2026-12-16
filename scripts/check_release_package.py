"""Check whether npm already has a browserforge-js version, distinguishing a 404 from an outage."""

from __future__ import annotations

import argparse

from scripts.library_release_version import fetch_json


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('version')
    args = parser.parse_args()
    published = fetch_json(f'https://registry.npmjs.org/browserforge-js/{args.version}') is not None
    print(f'published={str(published).lower()}')


if __name__ == '__main__':
    main()
