# AGENTS.md

Client of the iHeartRadio API. User docs: [docs/index.md](docs/index.md).

## Setup and tests

```bash
uv venv
source .venv/bin/activate
uv pip install --prerelease=allow -e '.[test]'
.venv/bin/python -m pytest --ignore=test/test_live.py
ruff check .
```

`test/test_live.py` sends requests to iHeartRadio. A plain `pytest` runs it too.

## Layout

| Path | Content |
| :--- | :--- |
| `pyheartradio/__init__.py` | the client |
| `pyheartradio/models.py` | dataclasses |
| `pyheartradio/errors.py` | error classes |

## Rules

- Branches: `dev` for work, `master` for releases.
- Do not edit `pyheartradio/version.py`. The release workflow sets it.
- Docs examples in a `python` block run offline in CI. A live example is a `py` block.
