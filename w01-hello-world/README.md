# w01-hello-world

The smallest workflow: it logs a greeting and the SDK version. Use it to test your setup, and copy its layout for
each level (`wNN-<name>/pyproject.toml`, `src/wNN_<name>/workflow.py`).

```bash
uv sync --directory w01-hello-world
uv run --directory w01-hello-world workflow
uv run scripts/deploy.py w01-hello-world
uv run scripts/run.py start w01-hello-world --follow
```
