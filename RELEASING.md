# Release BrowserForge

Every release publishes `browserforge` to PyPI and `browserforge-js` to npm,
both with the same fingerprint and header model embedded. There is no separate
data package.

## Weekly model releases

CamouBrowser/fp-process rebuilds the fingerprint and header distributions every
Monday at 09:17 UTC from the latest human-classified recording per device in
the rolling 90-day window. Set `FP_PROCESS_READ_TOKEN` in BrowserForge with
read access to upstream release assets.

The [release workflow](.github/workflows/release.yml) checks at 14:29 UTC
every day. When fp-process has a model that no BrowserForge release has shipped
yet, it:

1. runs the Python and TypeScript test suites;
2. downloads the manifest and the three allowlisted public model assets,
   verifies their sizes and SHA-256 hashes, and writes the compact model to
   `browserforge/data/` and `typescript/data/` (both gitignored); when the
   upstream release has a `netprint.tar` asset, its verified catalog is
   written to `netprint/` beside the compact files;
3. generates 100,000 fingerprints from the model, half of them spread over
   every browser, OS and device class it has, and checks each one agrees with
   itself (`browserforge/core/consistency.py`: user agent vs client hints vs
   platform, GPU vs OS, screen vs device, and so on). One contradiction stops
   the release. A second audit of 20,000 fingerprints drawn with
   `gpu="software"` holds software-rendered devices (Microsoft Basic Render
   Driver, SwiftShader, llvmpipe) to the same checks, and the first one also
   requires that no default fingerprint carries a software or virtual GPU. Run
   the same audits on any model with
   `python -m browserforge audit --data <dir> --count 100000` (add
   `--gpu software`);
4. picks the version (see below) and writes it into `pyproject.toml`,
   `browserforge.__version__`, and the npm package and lockfile;
5. builds the wheel, sdist, and npm tarball, installs each in a clean
   environment, and checks fingerprints from each;
6. publishes to PyPI and npm, then creates the `vX.Y.Z` tag and a GitHub
   release titled `BrowserForge X.Y.Z (model YYYY.MM.DD)` with the model files
   attached.

The packages contain conditional distributions, header ordering and, when the
upstream release publishes them, learned network fingerprints (`netprint/`).
The production device recordings stay in the private upstream repository. The
fixture device file in BrowserForge contains generated test data.

## Code releases

Code merged to `main` ships with the next weekly model release. To ship it
sooner, run the release workflow by hand (Actions → Release → Run workflow). A
manual run always releases, with the newest model or the fp-process tag you
enter.

## Versions

Each release is the next patch in the `MAJOR.MINOR` series of the version in
`pyproject.toml`: the first version at or above it that neither PyPI nor npm
has. With `2.0.0` in the repo, releases go `2.0.0`, `2.0.1`, `2.0.2`, and so
on. To start a new series, bump `pyproject.toml`, `browserforge.__version__`,
and the npm package and lockfile versions to `2.1.0` (or `3.0.0`) in a commit.
The version stamped at release time is not committed back.

If PyPI succeeds and npm fails, re-run only the failed jobs from the same run,
so both registries get the same version.

## Registry setup

- On PyPI, configure trusted publishing for `daijro/browserforge` with
  workflow `release.yml` and environment `pypi`.
  [PyPI trusted publishing](https://docs.pypi.org/trusted-publishers/)
- On npm, configure trusted publishing for `browserforge-js` with
  `daijro/browserforge`, workflow `release.yml`, and environment `npm`. If the
  package needs its first npm release before you can configure its trusted
  publisher, publish the verified tarball from the run's `npm` artifact using
  the package owner's account, then re-run the failed jobs.
  [npm trusted publishing](https://docs.npmjs.com/trusted-publishers/)

## Auditing a model before it ships

Run the private upstream workflow with `dry_run` and download its
`browserforge-model-preview` artifact. Pass the extracted directory to either
generator, or write it as compact files with
`python -m scripts.build_data_packages <dir> --out <dir>`. The preview contains
only the verified model assets and their manifest.

## Local verification

```bash
python -m pip install --no-deps -e .
python -m pip install pytest
python -m pytest
python -m scripts.golden --check

python -m scripts.build_data_packages tests/fixtures/release --out build-data/fixture
npm --prefix typescript ci
BROWSERFORGE_COMPACT_FIXTURE="$PWD/build-data/fixture" npm --prefix typescript test
```

Source checkouts have no bundled model. Point `BROWSERFORGE_DATA` at a data
directory, or run `python -m scripts.build_data_packages <fp-process release>`
to embed one locally.
