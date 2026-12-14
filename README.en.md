# AItest

[简体中文](README.md) · [MIT](LICENSE)

Parse an API specification, draft pytest cases with an optional model, and inspect the results in HTML.

![AItest example](docs/preview.png)

## Try it without a model

Use Python 3.12 from the repository root. The [spec](examples/library.yaml) describes eight operations. The [five checks](examples/checks/test_library.py) inspect the document locally without sending requests to an API.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install ".[test]"
aitest parse -i examples/library.yaml
aitest run -t examples/checks --no-open
```

Open `examples/checks/report.html`. To see a failure, change a response code in a copy of the spec and rerun the checks. Run the full suite with `python -m pytest -q tests examples/checks`.

## Optional generation

Set `AITEST_LLM_BASE_URL`, `AITEST_LLM_MODEL` and, if needed, `AITEST_LLM_API_KEY`. The default endpoint is on loopback port 11434. Even `aitest generate -i examples/library.yaml --dry-run` sends input to the configured model. Use `aitest generate -i examples/library.yaml -o output` to write drafts. Review generated Python, target URLs and side effects before running trusted tests in an isolated environment. Integration tests require a separate test service.

## License

[MIT](LICENSE). Keep the copyright and license notices when redistributing the software.
