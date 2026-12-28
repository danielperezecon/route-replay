# Contributing to Route Replay

Use a separate branch and open one focused pull request per change. Describe the problem, how to reproduce it with fictional inputs, the expected and actual output or exit code, and the checks you ran.

- Use only fictional fixtures. Keep real exports, logs, screenshots, identifiers, credentials and generated reports out of commits, pull requests and test output. Do not post sensitive vulnerability details in public issues or pull requests.
- Share routing and evaluation logic between the installed CLI and source scripts. Preserve JSON contracts, exit codes and redacted diagnostics.
- Run `python3 -B verify.py` offline. For packaging changes, also install the built wheel in a fresh virtual environment and run `route-replay demo` and `route-replay demo history` from outside the checkout.
- Submit only material you have the right to offer under the project's [MIT License](LICENSE). Disclose AI assistance and external sources, including where they were used, and retain applicable attribution and license notices.

The maintainer reviews behavior, tests, privacy and rights before explicitly merging. CI does not replace that review.
