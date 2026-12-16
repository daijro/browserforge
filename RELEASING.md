# Release BrowserForge

## Data releases

CamouBrowser/fp-process rebuilds the fingerprint and header distributions every
Monday at 09:17 UTC from the latest eligible recording per device in the rolling
90-day window. Deploy the exporter and configure its production runner before
the first release. Set `FP_PROCESS_READ_TOKEN` in BrowserForge with read access
to upstream release assets.

The [data workflow](.github/workflows/data.yml) checks at 14:29 UTC every day
and publishes each weekly export once as a `data-YYYY.MM.DD` release in
BrowserForge. The daily check picks up late upstream releases and retries
partial publishes. A manual dispatch can select a specific upstream tag.

The workflow downloads the manifest and the three allowlisted public model
assets, verifies sizes and SHA-256 hashes, and builds identical compact data
for both registries. It installs the candidate wheel and npm tarball and checks
100 fingerprints in each library before publishing. The public
GitHub release follows publication to both registries. The upstream tag
`2026.12.01` becomes package version `2026.12.1`. Older npm backfills use the
`historical` dist-tag.

The public packages contain conditional distributions and header ordering. The
production device recordings stay in the private upstream repository. The
fixture device file in BrowserForge contains generated test data.

To audit the real model before publishing, run the private upstream workflow
with `dry_run` and download its `browserforge-model-preview` artifact. Pass the
extracted directory to either generator or to `scripts.build_data_packages`.
The preview contains only the verified model assets and their manifest.

## Registry setup

- On PyPI, configure trusted publishing for `daijro/browserforge` with
  workflow `data.yml` for `browserforge-data` and `release.yml` for
  `browserforge`. Set the environment to `pypi`. Use a pending trusted
  publisher for a new PyPI project.
  [PyPI trusted publishing](https://docs.pypi.org/trusted-publishers/)
- On npm, configure `daijro/browserforge` with workflow `data.yml` for
  `browserforge-data` and `release.yml` for `browserforge-js`. Set the
  environment to `npm`. If a package needs its first npm release before you
  can configure its trusted publisher, publish the verified tarball from the
  corresponding workflow's build artifact using the package owner's account.
  Rerun the workflow to finish the remaining release steps.
  [npm trusted publishing](https://docs.npmjs.com/trusted-publishers/)

## Library releases

The [release workflow](.github/workflows/release.yml) publishes `browserforge`
to PyPI and `browserforge-js` to npm. It runs after a matching
`vMAJOR.MINOR.PATCH` tag is pushed, and publishes GitHub release notes after
both registry jobs succeed. Production data must already be available on
both registries. Keep the Python package version, `browserforge.__version__`,
and the npm package and lockfile versions in sync.

For a scheduled release, use a commit on the default branch that contains the
release workflows and the desired package versions. Set these GitHub Actions
repository variables.

| Variable | Value |
| --- | --- |
| `LIBRARY_RELEASE_TAG` | The version tag, for example `v2.0.0` |
| `LIBRARY_RELEASE_COMMIT` | The full 40-character commit SHA |
| `LIBRARY_RELEASE_AT` | The earliest publish time in UTC, for example `2027-01-04T15:00:00Z` |

Set the time last to activate the schedule. The
[scheduler](.github/workflows/schedule-release.yml) checks at minute 17 of
each hour. On the first run at or after that time, it verifies the selected
commit and package versions, creates the tag if needed, and starts the
same release workflow from that tag. GitHub can delay scheduled runs.
The scheduler retries failed releases on later checks.
Remove the time variable to cancel a pending schedule or clear it after
the release. Configure one scheduled library release at a time.
[GitHub Actions schedule behavior](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)

## Local verification

```bash
python -m pip install --no-deps -e .
python -m pip install pytest
python -m pytest
python -m scripts.golden --check

python -m scripts.build_data_packages tests/fixtures/release
npm --prefix typescript ci
BROWSERFORGE_COMPACT_FIXTURE="$PWD/build-data/npm" npm --prefix typescript test
```

For a preview of a production data package, run the same build script against
the private release directory with a fresh `--out` path. Give the build output
to the normal package build tools. The fixture package is for local checks.
