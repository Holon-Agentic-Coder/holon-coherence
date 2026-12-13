# GitHub Actions Workflows

This directory contains the CI/CD workflows for the `holon-coherence` project.

## Workflows

- `make.yml`: Runs on pushes to `main` and pull requests on `ubuntu-latest`, and on `macos-latest` only for the head of
  each merge queue build window, on the daily schedule and on manual dispatch (see [macOS Gate](#macos-gate)). It verifies
  `uname -m`, `make help`, `make` (default target), tests that Conda is not present, installs Conda, installs the
  `holon` Conda environment from `environment.yml`, and verifies the environment and `uv` installation.
- `docker-build.yml`: Runs on pushes to `main` and pull requests on `ubuntu-latest`. It builds the Docker container via
  `make build-image` using Buildx Bake with multi-architecture caching and verifies image creation.
- `test-hygiene.yml`: Runs on pushes to `main` and pull requests on `ubuntu-latest`. It pulls out all repository hygiene
  into an isolated build: verifying dependencies with `uv sync`, ensuring `uv.lock` is up-to-date, running Ruff linting
  and formatting via `uv run task lint`, type checking in its own `Type check with ty` step (`uv run task typecheck-ty`)
  right after `Lint with Ruff` so a type error is reported under its own name, checking module line budgets against the frozen
  `holon-config/hygiene/module_budgets.json`, checking who applied the `module-budget-change` label (see
  [Module Budget Change Label](#module-budget-change-label)), checking markdown formatting with Prettier, and validating
  cleanup via `uv run task clean`.
- `test-unit.yml`: Runs on pushes to `main` and pull requests on `ubuntu-latest`, and on `macos-latest` only for the
  head of each merge queue build window, on the daily schedule and on manual dispatch (see [macOS Gate](#macos-gate)). It executes
  unit tests (`uv run task test`) with the uv toolchain from `astral-sh/setup-uv`, writing a pytest JUnit report that
  feeds the per-test timing report.
- `test-integration.yml`: Runs on pushes to `main` and pull requests on `ubuntu-latest`. It builds the Docker image via
  `make build-image` and executes integration tests that require Docker services, writing a pytest JUnit report that
  feeds the per-test timing report. For why Docker runs only on Ubuntu, see [macos-docker.md](../macos-docker.md).

## Toolchain Provisioning

`test-unit.yml`, `test-hygiene.yml` and `test-integration.yml` install uv with `astral-sh/setup-uv` at the version
`environment.yml` pins (`uv=`), with the uv cache keyed on `uv.lock`. `uv sync` then installs the interpreter named in
`.python-version`, and every step runs under plain `bash`, with no Conda environment to activate.
`tests/test_ci_toolchain_pins.py` fails when one of these workflows lacks the pinned `setup-uv` step, pins a different
uv version, installs Conda or uses a `bash -el` login shell. Only `make.yml` installs Conda, because it verifies the
`holon` Conda environment from `environment.yml` itself.

## macOS Gate

Both `make.yml` and `test-unit.yml` run an `ubuntu-latest` `gate` job (`macOS gate`,
`permissions: contents: read, pull-requests: read`) ahead of their OS matrix job (`needs: gate`,
`if: ${{ !cancelled() }}`), so only the head of each merge queue build window, the daily schedule and manual dispatch
queue or claim a `macos-latest` runner.

- `macOS legs skipped` (`id: legs_skipped`) runs with
  `if: github.event_name != 'merge_group' && github.event_name != 'schedule' && github.event_name != 'workflow_dispatch'`,
  so it succeeds on `pull_request` and push to `main` and is skipped otherwise.
- On `merge_group` only, `Checkout group head script` sparse-checks out `scripts/ci_macos_group_head.py` and
  `macOS group head check` (`id: group_head`) runs it with the workflow `GITHUB_TOKEN`. The script reads
  `merge_group.head_sha` and `merge_group.base_ref` from the event and makes one GraphQL lookup of
  `repository.mergeQueue(branch).entries`.
- Head-only rule: the check sets `skip=true` only when the run's own entry (matched by `merge_group.head_sha`) appears
  exactly once and an entry at a later position is in a state other than `QUEUED`, i.e. it is building. The last
  building entry of a window tests a tree that contains every earlier entry, so one macOS run per window covers the
  group.
- Fail-closed rule: a missing `GITHUB_TOKEN` or `GITHUB_REPOSITORY`, an unreadable or malformed event, a `base_ref` that
  is not `refs/heads/<branch>`, a GraphQL error, a null repository or queue, a `totalCount` that does not match the
  listed entries, a malformed, missing or duplicated entry, or any transport, HTTP or JSON failure gives `skip=false`,
  so macOS runs. The decision or failure reason is printed as a `::notice::` titled `macOS group head`.
- `outputs.skip` is `steps.legs_skipped.outcome == 'success' || steps.group_head.outputs.skip == 'true'`: `true` on
  `pull_request`, push to `main` and non-head merge queue entries, and `false` on the head of a window, on the daily
  schedule (`17 4 * * *` UTC, on `main`) and on manual dispatch.
- Accepted gap: the decision is taken once, when `gate` runs. A skipped entry can land without a macOS run if every later
  entry leaves the queue, and a macOS-only failure caused by a mid-group entry surfaces only in the head's run. The
  daily scheduled run on `main` catches both.
- When `outputs.skip == 'true'`, the `macos-latest` matrix leg dynamically redirects `runs-on` to `ubuntu-latest` while
  keeping its required branch-protection check name (`make (macos-latest)` or `unit (macos-latest)`) unchanged. If
  `gate` fails, the matrix job still runs (`if: ${{ !cancelled() }}`) and fails closed onto `matrix.os`.
- Inside the matrix job, `macOS gate decision` (`id: macos_gate`) records whether the leg was redirected by `gate`, and
  every expensive or PR timing-gate step requires both `steps.bookkeeping_gate.outputs.skip != 'true'` and
  `steps.macos_gate.outputs.skip != 'true'`. `CI timing gate (record)` and `Upload CI timing record (main only)` also
  require `steps.macos_gate.outputs.skip != 'true'`, so a redirected leg never records or uploads ubuntu timing under the
  macOS leg.
- Per-job bookkeeping skipping is unchanged and still runs inside each matrix leg.

## CI Timing Regression Gate

Every job in every workflow ends with `scripts/ci_timing_gate.py`, a standard-library script run with the runner's
system `python3` (so it works in `make` after Conda is removed and in `docker-build`, which has no Conda).

### What is recorded

- The first step of each job writes `CI_TIMING_STARTED_AT` (epoch seconds) to `$GITHUB_ENV`; the gate measures from
  there to its own start. Runner set-up and post-job clean-up are excluded, so it reads a few seconds below the job
  time shown by GitHub.
- On pushes to `main`, `record` writes `timing.json` (workflow, job, OS, duration, SHA, run id and, for `unit` and
  `integration`, per-test times parsed from the JUnit report) and uploads it as the artefact
  `ci-timing-<job id>-<runner OS>` (for example `ci-timing-unit-Linux`) with 90-day retention. Nothing is written to the
  repository. Manual (`workflow_dispatch`) and scheduled (`schedule`) runs only enforce the ceiling and never enter
  the baseline.
  macOS legs no longer run on push to `main`, so no macOS baseline is uploaded.

### How pull requests are compared

On `pull_request`, `compare` lists the artefacts with the same name, keeps unexpired ones from `main` runs of this
repository (fork branches called `main` are rejected) and takes the most recent 5 (`--baseline-count 5`). The job
fails when:

- its duration exceeds the rolling median by **more than 50 % and more than 30 s** (`--tolerance-percent 50`,
  `--min-delta 30`); exactly +50 % or exactly +30 s passes; or
- its duration exceeds the absolute ceiling of **300 s** (`--ceiling 300`), whatever the baseline or labels say.

With fewer than 5 main records (cold start: the first five main pushes after this gate lands, or after 90 days without
a main push) the relative check is skipped with a notice and only the ceiling applies. An unreachable API or an
unreadable artefact also degrades to a smaller baseline or a cold start, never to a failed job; at most twice the
baseline count of downloads is attempted. A missing start timestamp skips the gate with a notice and records nothing
(the upload then only warns). The gate only runs when every earlier step succeeded, so it never masks a real failure.
All thresholds are flags in the workflow files.

### Why these defaults

The defaults were calibrated on the job wall clock of the 16 successful `main` pushes between 2026-10-09 and 2026-10-24.
The largest job was `unit` on macOS at 130 s; the worst healthy deviations from the median of the previous five runs
were +38 %/+24 s (`unit` ubuntu), +31 %/+22 s (`integration`) and +28 %/+26 s (`unit` macOS). Each stays under at least
one of the two thresholds, so replaying the window produces no failures, while doubling the latest `unit` ubuntu job (53
s to 106 s) fails. The 300 s ceiling is more than double the largest job.

For jobs whose median is at or below 30 s (for example `make` on ubuntu, at 29 s on the latest `main` run, and at times
`docker-build`, whose runs ranged from 25 s to 63 s) a doubling stays within the 30 s floor, so only the ceiling catches
them. This is deliberate: those jobs are dominated by runner and network noise. Once a job's median is above 30 s, as
for `docker-build` at 39 s on the latest `main` run, it fails when it grows by more than both 50 % and 30 s.

### Reading the report

- The step log and the job summary show the verdict line, for example `CI timing unit (Linux): pass, 62 s`.
- Annotations: `notice` for informational messages (cold start, unreadable artefacts), `warning` for an accepted
  regression and `error` for a failure, stating the duration, median, percentage, absolute delta and both thresholds.
- For `unit` and `integration`, a table lists up to 10 tests (`--test-limit 10`) that grew by more than 50 % and more
  than 5 s against their own median (`--test-tolerance-percent 50`, `--test-min-delta 5`), largest absolute delta
  first, with columns `test`, `median`, `current`, `delta` and `change`, plus a count of new tests without a baseline.
  The table never changes the result on its own; on failure it is appended to the error annotation.

### Accepting a deliberate slow-down

Add the label `timing-regression-accepted` to the pull request and re-run the failed job. Labels are read live from the
API, so a re-run honours a label added after the first run. A relative failure then becomes a warning naming the
label. The label never overrides the ceiling, which can only change by editing `--ceiling` in the workflow file.

Not every failure is a slow-down worth accepting. When `docker-build` fails after its Buildx cache was evicted or
invalidated, the cold cache is transient: re-run the job first, and add the label only if a warm-cache re-run still
fails.

### Permissions

The gate needs `actions: read` (artefact listing) and `pull-requests: read` (labels). `make`, `test-hygiene` and
`test-unit` gain exactly these; `docker-build` and `test-integration` already hold `actions: write` for the Buildx
cache and gain only `pull-requests: read`. The token is passed through the step environment and never printed, and it
is not forwarded to the blob-storage redirect when an artefact is downloaded.

`test-hygiene` also holds `issues: read` so `Check module budget label actor` can list the pull request's issue events
and read the label actor's collaborator permission. The token is passed through the step environment, sent only as an
unredirected `Authorization` header and never printed.

## Module Budget Change Label

`Check module line budgets` runs `scripts/check_module_budgets.py --verify-base`, which rejects any change to
`holon-config/hygiene/module_budgets.json` that relaxes a budget compared with the base branch. Only the maintainer may
relax a budget, so a pull request that changes the config passes only when both of these hold:

- an intent row added by the pull request (to `holon-knowledge/ledger/intents.jsonl` or a file under
  `holon-knowledge/ledger/pending/intents/`) carries a non-empty `module_budget_change` string recording the
  maintainer's instruction; and
- the last `labeled` event for the `module-budget-change` label, with no later `unlabeled` event, was performed by a
  `User` account (not a `Bot` or `Organization`) with `admin` permission on the repository. `write` or `maintain` is
  not enough.

When the label is on the pull request, the budgets step receives `HOLON_ALLOW_MODULE_BUDGET_CHANGE=1`. This skips only
the comparison with the base config; over-limit modules and overrides that point at missing modules still fail. Only
the exact value `1` enables the bypass.

The next step, `Check module budget label actor`, runs `scripts/check_module_budget_label_actor.py` with the runner's
system `python3`. If the config is unchanged it exits 0 without any API call. Otherwise it reads the issue events (all
pages) and the label actor's collaborator permission live from the API and fails closed on any missing, malformed or
unauthorised answer. Because the authorisation is checked against live data, a stale event payload can only make the
freeze stricter.

`github.event.pull_request.labels` is captured when the run is triggered, and re-runs reuse that payload. After adding
the label, push a commit or close and reopen the pull request so the budgets step sees it. On `push` and
`workflow_dispatch` the label check does not run and the full freeze applies.

## Key Configuration: Conda Package Resolution in `make.yml`

When `make.yml` sets up Conda, packages are resolved from the `conda-forge` channel via `environment.yml`.

### Conda Package Format (`use-only-tar-bz2: false`)

The `setup-miniconda` action includes:

```yaml
use-only-tar-bz2: false
```

## Reusable Actions

- `.github/actions/ci-timing-gate`: Reusable composite action eliminating duplicated shell blocks for recording job
  start epochs and verifying job runtimes against maximum duration budgets.
  - **Prerequisite:** `actions/checkout` must execute before invoking this action so the local composite action definition exists on disk.
  - **Inputs:**
    - `phase`: Required. `'start'` writes `CI_JOB_START_EPOCH` (and `CI_TIMING_STARTED_AT` for backward compatibility) to `$GITHUB_ENV`; `'check'` invokes the runtime budget checker script (`scripts/check_ci_runtime_budget.py`).
    - `max-seconds`: Optional (default: `'300'`). Maximum allowed runtime threshold in seconds.

  ```yaml
  - name: Checkout repository
    uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # why: v7

  - name: CI Timing Gate (Start)
    uses: ./.github/actions/ci-timing-gate
    with:
      phase: start

  # ... job execution steps ...

  - name: CI Timing Gate (Check <= 5 min)
    if: always()
    uses: ./.github/actions/ci-timing-gate
    with:
      phase: check
      max-seconds: "300"
  ```

- `.github/actions/docker-pull`: Reusable composite action to pull images from GHCR mirror with automatic fallback to
  public upstream registry and local re-tagging. Note: Workflows using this action require `packages: write` permissions
  to push images to the GHCR mirror on fallback.

  ```yaml
  - uses: ./.github/actions/docker-pull
    with:
      image_name: mitmproxy/mitmproxy:12.2.3
      github_token: ${{ secrets.GITHUB_TOKEN }}
  ```

## Standards Alignment

All workflows in this repository conform to the standard Holon modular CI/CD architecture derived from
[`agentic-knowledge-base/.github`](https://github.com/thomashan/agentic-knowledge-base/tree/main/.github).
