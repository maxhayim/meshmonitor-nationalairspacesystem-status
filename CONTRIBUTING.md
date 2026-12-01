# Contributing to National Airspace System Status

Thank you for your interest in contributing to National Airspace System Status! We welcome contributions from the community and want to make the process clear and straightforward.

## Ways to Contribute

- Report bugs or request features using [GitHub Issues](https://github.com/maxhayim/meshmonitor-nationalairspacesystem-status/issues).
- Improve documentation (README, docs/, code comments, examples).
- Submit Pull Requests (PRs) with bug fixes, improvements, or new features.

## Code Style

- Follow **PEP 8** (Python style guide) for clean, consistent code.
- Add comments where needed for clarity.
- Use docstrings for functions, classes, and modules.
- Keep things simple (KISS principle). The script uses the **Python standard library only**; a new runtime dependency needs a strong reason and a compatible license.
- Keep Python 3.8 compatibility.
- Keep mesh messages short (200 characters max) and emoji-led.
- Never invent data: no guessed delays, end times, or closures. Report only what the FAA or AviationWeather.gov publishes, and label cached data as cached.
- Do not add aircraft tracking. That belongs to MeshMonitor and Sky and Sea Alert (companion projects).

## Pull Request Guidelines

1. **Fork** the repository.
2. Create a new branch for your feature or bugfix:
   ```bash
   git checkout -b feature/my-new-feature
   ```
3. Commit changes with clear, descriptive messages.
4. Run the tests (below) and make sure they pass.
5. Update `CHANGELOG.md` and the docs when behavior or configuration changes.
6. Open a Pull Request and describe your changes.

## Tests

```bash
pip install -r requirements-dev.txt
python3 -m pytest -q
```

The suite is fully offline. Use fixtures in `tests/fixtures/` or mocked responses, never live API calls. New features need tests.

## Icon

`docs/assets/logo.svg` is the editable master. After changing it, regenerate the PNG and favicon files:

```bash
pip install pillow
python3 tools/build_icons.py
```

## Community

We value respectful collaboration. By contributing, you agree to follow our [Code of Conduct](CODE_OF_CONDUCT.md).

Thank you for helping make this project welcoming!
