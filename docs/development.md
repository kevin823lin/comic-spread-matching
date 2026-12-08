# Development

The library provides image features, seam evidence, and chapter-level page grouping. Applications supply ordered images and chapter boundaries and consume the returned evidence and groups.

## Environment and tests

Use a project virtual environment with Python 3.11 or later. CI covers Windows and Linux on Python 3.11 and 3.13, with Pillow 11.3.0 pinned for the minimum-version jobs.

```powershell
uv venv --python 3.13
uv pip install --python .venv/Scripts/python.exe -e ".[dev]"
.venv/Scripts/python.exe -B -m unittest discover -s tests -v
```

Run the synthetic tests before and after changes to sampling or scoring. Preserve documented sampling rules, thresholds, and candidate selection. Compare complete and pruned decisions including anchors, methods, scores, effective parity, reasons, groups, and sides; coverage is expected to differ.

Batch analysis defaults to sequential execution. Process workers use spawn with a submission and result buffer bounded by the worker count. Tests cover ordering, failure propagation, mixed supported inputs, and equivalence to sequential results.

## Static typing

The development extra pins mypy. Run both the package check and the public consumer example:

```powershell
.venv/Scripts/python.exe -m mypy
.venv/Scripts/python.exe -m mypy --no-incremental tests/typing_api.py
```

The package check covers every source module and checks function bodies. The consumer example imports only the public API and uses `assert_type` to verify return types and serialization interfaces. CI installs the package normally before the separate consumer check, exercising its published typing information.

## Phase profiling

`benchmarks/profile_analysis.py` measures source reads, image headers, pixel decoding, feature extraction, method statistics and decisions, candidate search with evidence assembly, and pairing. It also measures the public end-to-end analysis independently. Separated phases reuse resident intermediate data; their sum is not an application pipeline time.

Provide ordered image paths grouped by chapter in an ignored JSON configuration:

```json
{"chapters": [["/path/to/synthetic-first.png", "/path/to/synthetic-second.png"]], "output": "tmp/local-tests/phase-report.json"}
```

```powershell
.venv/Scripts/python.exe benchmarks/profile_analysis.py tmp/local-tests/phase-config.json
```

The tool warms up once, alternates full and pruned analysis order over three measured rounds, and checks that replayed evidence produces the same analysis result. Reports include work counts and runtime versions. Keep configurations containing actual source filenames and all local reports in ignored directories.

## Installing a pinned revision

To install a specific published Git revision into an environment, replace `COMMIT_SHA` with its full commit ID:

```powershell
uv pip install --python .venv/Scripts/python.exe "comic-spread-matching @ git+https://github.com/kevin823lin/comic-spread-matching.git@COMMIT_SHA"
```

Consumers manage their own dependency declarations and lock files. Editable checkout, Git revision, and released package installations expose the same Python API.

## Local image data

Public tests use synthetic images. Local image datasets supplement them with regression and performance measurements. Keep sources read-only.

All real image/archive filenames, source paths, selections, annotations, caches, reports, previews, and notes belong under ignored `tmp/local-tests/` or `.agent/scratch/`. Public code and documentation use synthetic names. Load local selections from ignored configuration; do not embed them in test code.

Git ignores paths, not sensitive text. Check ignored output locations and inspect the staged diff before committing.

## Release checks

Build the wheel and source distribution:

```powershell
uv build
```

Inspect both distributions, install the wheel into a clean environment, and run the tests against the installed package. Include `LICENSE`, `NOTICE`, the third-party Apache license, and `py.typed` in distributions. Keep English and Traditional Chinese README examples synchronized.

Project-owned code uses MIT.

RGB sampling and matching retain their Apache-2.0 provenance; the distribution license expression includes both.

Scope attribution to the adapted functions, rather than labeling the independent strip and chapter policies as Mihon implementations.
## Publishing a version

`.github/workflows/publish.yml` runs when a `vX.Y.Z` tag is pushed. Ordinary branch pushes run tests without publishing.

The tag must match `project.version` in `pyproject.toml`, and its commit must be in the repository's default-branch history. The workflow runs the test matrix, builds and checks the distributions, and tests the built wheel before handing those same files to the publishing job.

Before building, the publishing workflow converts relative README links to GitHub URLs under the release tag. Each PyPI release therefore links to its matching documentation. The repository README keeps relative links.

Configure a GitHub environment named `pypi`. In PyPI's Trusted Publisher form, use:

| Field | Value |
|---|---|
| PyPI project name | `comic-spread-matching` |
| Owner | `kevin823lin` |
| Repository name | `comic-spread-matching` |
| Workflow name | `publish.yml` |
| Environment name | `pypi` |

For the first release, add a pending publisher in the PyPI account's Publishing page. This does not upload a release or reserve the project name; the first successful publication creates the project.

Once release changes are merged and verified, a matching version tag selects that commit for publication. For version `0.1.0`, the tag is `v0.1.0`. The publishing job uses OIDC through Trusted Publishing, so it needs no stored PyPI API token.

See the [PyPI pending-publisher guide](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/) for account setup.
