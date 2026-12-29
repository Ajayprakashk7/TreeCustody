# Contributing

TreeCustody intentionally keeps the first release small and free of runtime dependencies.

1. Use a trusted local Git and Python 3.11+.
2. Read README.md and SECURITY.md; preserve read-only behavior.
3. Add a regression test using temporary synthetic repositories; never test using private source or production credentials.
4. Run `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v`.
5. Run `sh examples/demo.sh` and verify its documented exit codes.
6. Provide OS, Python and Git versions and the result, without posting private receipt data.

Useful future contributions: verify additional Git/Python versions and Linux distributions; test more SHA-256 Git cases; verify additional versions, including oldest supported Git/Python; broaden race and path-encoding fixtures; and test integration with different coding workflows. Changes to scope must preserve fail-closed behavior. Do not add paid services or mandatory dependencies. Do not claim isolation or atomicity.
