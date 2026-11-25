# Use FaultLab in continuous integration

FaultLab's verdicts are deterministic evaluations of saved evidence, so they drop into CI the
same way unit-test results do. There are two layers.

## 1. Host checks on every push (included)

`.github/workflows/tests.yml` runs on GitHub's Windows runners with no QNX installation:

- the evaluator, registry, packaging, testbed and workbench tests (`python -m unittest discover -s tests`);
- the browser-model tests (`node --test tests/ui-*.test.cjs`);
- the deployment-storage checks.

These prove that the evaluation rules behave as specified on constructed evidence, including
evidence that must not pass.

## 2. Native qualification on a QNX target (self-hosted)

Native runs need the licensed QNX SDK and a target, so they run on your own machine as a GitHub
Actions self-hosted runner (or any CI agent) that can reach the target:

```yaml
# .github/workflows/qnx-qualification.yml (example; runs on your own Windows host)
name: QNX qualification
on: workflow_dispatch
jobs:
  qualify:
    runs-on: [self-hosted, windows, qnx]
    timeout-minutes: 60
    steps:
      - uses: actions/checkout@v4
      - name: Build for QNX 8
        run: .\scripts\build.ps1
      - name: Run the 13-scenario matrix and check every expected outcome
        run: python host\qualify.py --target ${{ vars.QNX_TARGET }} --tag ci
      - name: JUnit for every run
        if: always()
        run: |
          Get-ChildItem artifacts -Directory -Filter 'ci-*' | ForEach-Object {
            python host\report.py $_.FullName --format junit }
      - uses: actions/upload-artifact@v4
        if: always()
        with:
          name: faultlab-evidence
          path: artifacts/ci-*
```

`host/qualify.py` exits non-zero if any run misses its expected outcome. That includes an
intentionally unbounded baseline that fails for the wrong reason, so a regression in either the
code under test or the fault injector fails the job. Each run directory keeps its raw
`events.jsonl`, `report.json`, `junit.xml` and a manifest with SHA-256 hashes of the deployed
binaries.

For a single service, `.\scripts\run-service.ps1 -Service <id>` writes `junit.xml` next to the
report; its exit code is the verdict (0 PASS, 1 FAIL, 2 INCONCLUSIVE).

## Reading results in CI

- **FAIL**: a contract was violated by the code under test. Keep the evidence; fix the code.
- **INCONCLUSIVE** with `"attribution": "testbed"`: the [testbed probe](TESTBED.md) measured a
  platform stall that fully accounts for the violation. Re-run on a quieter host; do not treat
  it as a pass.
- **INCONCLUSIVE** otherwise: evidence is incomplete (lost record, aborted run, missing fault).
  The run proves nothing either way.
