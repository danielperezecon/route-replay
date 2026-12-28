# Proposed offline CI

This is a proposal, not an installed workflow. If approved separately, place the reviewed workflow under `.github/workflows/` and run one read-only Linux check on pull requests into `main` and pushes to `main`.

```yaml
name: Offline verification
on:
  pull_request:
    branches: [main]
  push:
    branches: [main]
permissions:
  contents: read
concurrency:
  group: offline-verify-${{ github.event.pull_request.number || github.ref }}
  cancel-in-progress: ${{ github.event_name == 'pull_request' }}
jobs:
  offline-verify:
    runs-on: ubuntu-24.04
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2
        with:
          persist-credentials: false
          fetch-depth: 1
          submodules: false
      - name: Run the offline gate
        run: |
          python3 --version
          python3 -B verify.py
```

Checkout needs network access; the verification command uses no network. Use the runner's Python and system time-zone data. Confirm the checkout pin, Python version and fork-run approval policy before enabling the workflow. Review workflow changes before allowing untrusted runs.

Do not add secrets, write permissions, dependency installation, caches, artifact uploads or publication. This one job does not verify each supported Python version or replace a separate fresh-wheel check for packaging changes.
