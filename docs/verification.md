# Verification evidence

Recorded on 2026-12-02 using Python 3.12.2 on arm64 macOS. The project-local
virtual environment contains the complete pinned development/build dependency
set. The application runtime uses standard-library modules only.

| Check | Observed local result |
| --- | --- |
| Ruff lint and formatting | PASS |
| pytest with subprocess-inclusive branch coverage | 56 passed, 2 skipped; 58 collected |
| `pip check` | PASS: no broken requirements |
| `pip-audit` against the complete pinned development lock | PASS: 39 dependencies, zero known vulnerabilities reported |
| Source archive and wheel builds | PASS |
| Fresh installed-wheel verification | PASS |
| Actual synthetic terminal demonstration | PASS; conflict correctly preserved |

## Test scope and platform skips

The suite contains 12 real CLI cases, 15 injected-failure cases and 31 core
planning/application cases. It verifies dry-run preservation, nested and empty
file copies, hash equality, repeat no-op, same-size content conflicts, source
changes, destination appearance, quotas, overlap, unsafe components, symlinks,
special files, Unicode/casefold collisions, and immutable plan validation.

Failure tests exercise short/EINTR/zero writes, failed reads, corrupt temporary
bytes, fsync and link failures, publication races, temporary ownership lookup
failure, and cleanup/close errors after publication. They assert that existing
source/destination bytes remain intact and that retained files are reported.

Two within-tree collision fixtures are skipped on the local filesystem because
it aliases the requested case/Unicode spellings rather than permitting two
distinct entries. Cross-tree collision cases run successfully. The skips are
explicit capability limits, not passing tests. Linux CI runs the same suite;
its actual result belongs to the publication checkpoint.

## Actual measured coverage

Coverage.py 7.18.0 measured application code while executing the tests and the
real CLI subprocesses. Its configured subprocess patch collects child execution
and merges it into the report; no CLI coverage is inferred from unit tests.

- Statements: **418/464 = 90.09%**.
- Branch outcomes: **133/168 = 79.17%**.
- Combined statement/branch measurement: **87.18%**.

The distinction matters: the combined percentage is not the statement-only
percentage. [verification.json](verification.json) retains the actual totals.
No artificial coverage threshold or fabricated sanitizer result is used. Some
rare OS identity/close failures and boundary branches remain unexercised.

This is a pure Python project; C ASan, UBSan and TSan runs are not claimed.

## Dependency and distribution verification

`requirements-dev.txt` pins all 39 development/build packages, including
transitive dependencies and pip. The audit uses that complete exact-version
lock with `--no-deps --disable-pip --strict`; separate `pip check` validates the
installed environment's consistency. The audit reported no known
vulnerabilities on the recorded date, not a guarantee against every future or
unknown vulnerability. No findings were ignored.

`python -m build --no-isolation` uses the pinned local build backend and creates
both `project100_safe_sync-0.1.0.tar.gz` and
`project100_safe_sync-0.1.0-py3-none-any.whl`. The installed check creates a fresh
runtime venv, installs the wheel without dependencies or index access, removes
PYTHONPATH, and verifies the imported package resides inside that venv. From an
owned scratch working directory, it exercises isolated module execution and the
installed `p100-sync` console script, dry-run preservation, actual copying, byte
equality and repeat no-op behavior.

## Demonstration, CI and retained evidence

[demo.txt](demo.txt) captures actual CLI execution. Owned scratch root paths are
abbreviated, and root/ok JSON fields are omitted as declared in the transcript.
The apply command exits 1 because a real synthetic conflict is preserved while
another missing file is successfully copied. This is expected and verified.

The GitHub workflow recreates the Python 3.12 environment from the lock and runs
quality checks, tests/coverage, dependency checks/audit, builds, fresh installed
verification and the demo. Local results do not establish remote success.
The exact published SHA, matching Linux workflow and clean macOS checkout
evidence are recorded separately during release verification.

Raw local logs are in `build/release-evidence/`; full coverage and audit JSON
are in `build/coverage.json` and `build/audit.json`. The workflow uploads these
results and built distributions. Learning flags remain false.
