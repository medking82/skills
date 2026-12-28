# Upstream Sync

Two upstreams feed the maintained `/design` package through GitHub Actions. These
are the configured six-hour schedules; a local workflow file does not establish
that it is published, enabled, or successfully running on GitHub.

| Stage | Workflow And Repository | UTC Schedule | Malaysia Schedule |
| --- | --- | --- | --- |
| Emil → Skills | `Sync upstream` in `medking82/skills` | 00:17, 06:17, 12:17, 18:17 | 08:17, 14:17, 20:17, 02:17 |
| Impeccable → Personal Fork | `Sync Personal Fork` in `medking82/impeccable` | 00:07, 06:07, 12:07, 18:07 | 08:07, 14:07, 20:07, 02:07 |
| Personal Fork → Bundle | `Sync Impeccable References` in `medking82/skills` | 00:37, 06:37, 12:37, 18:37 | 08:37, 14:37, 20:37, 02:37 |

The workflows also accept manual dispatch on their repository's `main` branch.
The two Skills workflows share `sync-upstream-main` concurrency with cancellation
disabled. Staggered times are not a dependency guarantee: a delayed fork run can
leave the bundle stage one cycle behind. The next run checks the latest fork head.

## Emil Merge And Rebuild

[`sync-upstream.yml`](../.github/workflows/sync-upstream.yml) checks
`emilkowalski/skills:main`. It runs regression tests, prepares a merge, rebuilds
combined references with the fork's trusted `scripts/build-design-skill.py`, then
validates metadata, bundle freshness and the full regression suite before a normal push. Generated references
and their manifest are committed with the merge. An already-merged upstream is a no-op.

Upstream changes under `skills/`, root Markdown files, Markdown under `docs/`, and
the root `LICENSE` are eligible. Top-level scripts, tests, hooks, workflows, and
other automation remain outside the automatic path. New modes are bundled and
indexed with their descriptions and invocation policies. Missing core routes,
generated-file drift, invalid metadata, and merge conflicts halt publication and
abort the merge.

Git cannot follow text the fork moves into another file, so `RELOCATED_UPSTREAM_FILES`
in `scripts/sync-upstream.py` can map an upstream file to the fork's reference. It is
empty since 2026-12-28: upstream 2.0.0 rewrote `emil-design-eng`, and the fork now keeps
that file in place with small edits instead of a separate `craft-guide.md`. When
only mapped files conflict, the sync keeps the fork's entrypoint and applies the same
upstream patch to the reference; any hunk without matching context still stops the
sync. Add a mapping whenever the fork moves upstream text into another file.

A mode retired upstream needs its row moved to the replacement, and its name removed from
`MODES` in `scripts/build-design-skill.py`.

A new upstream mode also needs a row in the `/design` router table: the Windows
updater rejects a published package whose router does not link every bundled guide,
and the post-merge regression suite stops the sync until the row exists.

The fork retains the iPhone Home Screen web-app profile in
[`apple-design`](../skills/apple-design/SKILL.md), Codex-compatible frontmatter,
and invocation policies in `agents/openai.yaml`. Fork-only commits remain in history.

## Impeccable Fork And Bundle

`sync-personal-fork.yml` fetches `pbakaus/impeccable:main` and records a merge that
preserves fork history. The merge keeps the fork's entire `.github/workflows` tree
byte for byte, including when upstream adds, changes, renames, or deletes files in
that directory. Conflicts elsewhere abort publication. The job uses the repository
`GITHUB_TOKEN` with `contents: write` and treats upstream as source data. Review
and apply any desired changes to the fork's workflows in a separate commit.

[`sync-impeccable.yml`](../.github/workflows/sync-impeccable.yml) checks out the
personal fork as data. Root-anchored non-cone sparse patterns materialize the entire
`.agents/skills/impeccable/` tree, root `.gitattributes`, `LICENSE`, and `NOTICE.md`.
The source checkout uses `core.autocrlf=false` and retains upstream attributes:
ordinary text stays LF, while the Windows `.cmd` launcher stays CRLF. Manual source
checkouts must use the same policy (`git clone -c core.autocrlf=false ...`); do not
snapshot a checkout converted by a Windows-global `core.autocrlf=true` setting.
The importer also canonicalizes UTF-8 text line endings before hashing: LF for
ordinary text, CRLF for `.cmd`, and unchanged bytes for binary data. This prevents
platform checkout differences from being misclassified as executable updates.
The ancestry
API comparison must be `ahead:0` or `identical:0` relative to the commit recorded in
`skills/impeccable/upstream/source.json`. History rewrites, divergence, and API
failures halt the import.

The importer checks provenance and ownership before writing. The scheduled workflow
follows the user's personal fork, including changes to its scripts, agents and
attribution files, by passing `--allow-code-updates`. It treats that fork as source
data; it does not execute the imported scripts during sync. Upstream
`agents/openai.yaml` is excluded and cannot replace the bundle's invocation policy.
All combined references are rebuilt and the full test suite must pass. The commit includes the
owned snapshot and entire generated references directory, keeping every rebuilt
mode consistent with the manifest.

GitHub's temporary repository token is passed only to the ancestry API check and
publication. Importer, builder, tests, and merge commands receive no token environment.
Checkout credential persistence is disabled; no extra secret or personal token is
needed. Every push is normal: a concurrent remote update rejects publication
without rewriting history, and the next run starts from the new `main`.

## Failure Notices

All three workflows share the
[`upstream-sync-notice`](../.github/actions/upstream-sync-notice/action.yml) action,
referenced from this repository's `main`. A `notice` job runs before `sync` and a
`mark` job after a failed `sync`; neither receives a token permission, and the `sync`
job's steps, gates and permissions are unchanged. The first failed run of a workflow in
a UTC day turns red, so GitHub sends one failure email. Later scheduled runs that day
still retry the sync, but a repeat failure leaves the workflow run green; the `sync` job
itself still shows as failed and carries a notice. A success needs no reset. A manual
run always reports its own failure. If the `notice` job itself fails, the sync still
runs under its own repository and branch guard and reports normally. The marker is an
Actions cache entry named
`upstream-sync-notice-<workflow>-<date>`.

A blocked pipeline therefore means one email per day, not one every six hours. When
checking health, read the latest `sync` job result, not only the run conclusion.

## Review And Recovery

Inspect the failed step and exact upstream diff before retrying:

- Workflow/top-level automation changes: reconcile manually in a clean review
  checkout, preserving the personal sync workflow and trusted validation code.
  The Impeccable fork sync already preserves its workflow tree automatically.
- Impeccable snapshot failures: inspect the fork SHA, ownership and failing tests.
  Direct invocations require `--allow-code-updates` for script, agent or attribution
  changes; the scheduled workflow uses it for the configured personal fork.
- History rewrites, ownership drift, or conflicts: reconcile source commits and owned
  files explicitly. Do not delete manifests or force-push to bypass checks.

Publish reviewed changes through the repository process, then manually dispatch the
affected workflow to verify recovery. Revert a merge using the fork's first parent
as mainline after inspecting its parents; revert a snapshot commit normally. Preserve
later work. Disable the specific workflow in Actions when pausing a stage.

## Windows Delivery And Observable Health

GitHub publication and local installation are separate. The enrolled
[Windows design updater](codex-design-sync.md) follows published `medking82/skills`
every 30 minutes and at current-user logon. It atomically refreshes only the combined
package and stops on local drift. Its hidden launcher uses the actual `python.exe`;
changes to the updater implementation require reinstalling its trusted runtime helper.
The disabled shared SOP updater is separate.

Check each stage's latest completed `sync` job result and published commit.
Compare the bundle's Impeccable source SHA with the personal fork head, and check
`skills/design/references/sources.json` hashes. A successful no-op is healthy only
when the relevant source is represented; an old green run is not evidence of freshness.

On Windows, inspect `%USERPROFILE%\.codex\design-sync\last-run.json` for `enrolled`,
`updated`, `unchanged`, or `attention`, alongside its timestamp and details. Inspect
`state.json`, Task Scheduler's last result, and `launcher-error.log` for startup
failures. Preserve enrollment state when resolving drift. GitHub delays, disabled
schedules, a signed-out Windows user, and a stopped task can interrupt delivery.
Adding workflow files alone does not verify those runtime conditions.

The design routing contract keeps every mode choice, including unresolved ones, with
the main LLM; no external routing helper is consulted. Maintenance does not change that
contract or the user's Title Case preference for visible English UI copy.

## Local Validation

Run the builder freshness check and full suite from the canonical Windows checkout
through the hidden runner:

```powershell
$repo = 'C:\github\SOP\skills'
$runner = 'C:\Users\Marck\.codex\bin\invoke-hidden.ps1'
$python = (Get-Command python.exe -CommandType Application).Source
& $runner -FilePath $python -ArgumentList @('-B', 'scripts/build-design-skill.py', '--check') -WorkingDirectory $repo
& $runner -FilePath $python -ArgumentList @('-B', '-m', 'unittest', 'discover', '-s', 'tests') -WorkingDirectory $repo
```

`tests/test_impeccable_workflows.py` runs the real workflow shell using native Git
Bash on Windows (bash on Linux), offline synthetic repositories, mocked API replies,
and local bare publication targets. It covers ancestry rejection, complete shallow
sparse checkout, preserved history, no-op repeats, retention of the fork's workflow
tree (including modify/delete conflicts), aborts on conflicts outside that tree,
complete generated-reference staging, and concurrent push rejection. No
credential or GitHub mutation is needed. Fork-specific tests use the canonical
sibling workflow, or `IMPECCABLE_FORK_WORKFLOW`; they explicitly skip if unavailable
in a Skills-only CI checkout. Hosted Actions still require a real run to verify
permissions and scheduling.

The Emil tests cover accepted-source rebuilds, trusted builder preservation,
new-mode propagation, rollback after metadata failure, dirty checkouts, and
concurrent pushes. `scripts/sync-upstream.py` never pushes; reproduce a failure in
a clean disposable `main` checkout, not one containing user work.
