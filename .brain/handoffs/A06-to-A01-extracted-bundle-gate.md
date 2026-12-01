# A06 extracted-bundle import gate

From the repository root, after generating a workflow, use the locked workflow interpreter:

```sh
w01-hello-world/.venv/bin/python -m nightshift.compiler.check_bundle ./wNN-generated
```

Replace the directory with the actual generated package. Exit 0 means the configured flow loaded and the checked sibling imports resolved. Exit 1 reports an import, packaging or timeout error. The default probe deadline is 30 seconds.

The probe uses only the organizer's local identity, entrypoint and ZIP-building functions. It uses a temporary simulation-set marker and a private extraction directory. A fresh interpreter starts with isolated mode, site startup disabled and the locked interpreter's installed dependencies. Prefect loads the ZIP entrypoint from the extraction root with use_placeholder_flow=False. The generated src directory stays off the import path. Imported shared modules must come from the extracted shared library. The probe resolves statically named relative imports, including imports inside function bodies, under Prefect's actual package name. It also checks package sources for self-absolute imports. It starts no workflow and uses no provider or instrument connection.

A fresh A03/A04/A09 reader request selected C4, E9 and G12 at 492 nm and requested wavelength_nm and mean. The actual compiler emitted its fixture-bound reader workflow. The extracted entrypoint passed through the standard CLI and reported that execution requires a local reader fixture. The mock fixture host now supplies its run-local Guardian adapter only when explicitly available. The isolated package imports with no host installed, and fixture dispatch without a bound host still raises. Platform-target guard obligations and native SDK decorators are unchanged.

The regression uses a temporary generated reader package. A deferred sibling-relative phase import passed. A self-absolute phase import failed even with the package src supplied through parent PYTHONPATH. A missing sibling failed before workflow execution. A module only available through src also failed at the actual Prefect loader instead of producing a placeholder flow. The existing mock execution tests now load their decorated entrypoint from its file path.

Verification on nightshift/A06 at 896666d:

```sh
qa_home=$(mktemp -d)
env -i HOME="$qa_home" TMPDIR="$qa_home" PATH="/usr/bin:/bin" PREFECT_HOME="$qa_home/prefect" w01-hello-world/.venv/bin/python -m pytest -q --tb=short --color=no tests/a06
```

38 tests passed. The import gate establishes packaging and file-path import behavior for reviewed code. Live credentials, operator interactions and hardware behavior are outside this check. A01 can review and commit the A06-only worktree diff.
