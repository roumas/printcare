# Contributing

Thanks for considering a contribution. This project is small and the bar for
a pull request is low: **one printer model, correctly documented, is a real
contribution.**

## Getting started

```powershell
git clone https://github.com/OWNER/prn-reset-hub.git
cd prn-reset-hub
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[gui,dev]"
```

```powershell
.\scripts\run.ps1 -Cli doctor
.\scripts\run.ps1
```

## The two kinds of contribution

### A. A printer model (no code)

This is the most useful kind, and the easiest.

1. Follow [docs/adding-a-model.md](docs/adding-a-model.md).
2. Add the YAML manifest.
3. Add a capture file if you implemented a raw protocol.
4. Open a PR.

You do not need to touch Python.

### B. A protocol or a driver (code)

1. Open an issue first describing the model and the protocol. This avoids
   duplicated effort.
2. Add a module under `src/prnreset/core/drivers/`.
3. Register it with the `@register_driver` decorator.
4. Add tests.

## Code style

```powershell
ruff format .
ruff check .
mypy src/prnreset
```

- Type hints everywhere.
- Docstrings on public functions: one line saying what it does, then the
  "why" if it is not obvious.
- Comments explain **why**, not **what**.
- Keep the code boring. This project is maintained by one person.

## Tests

Every change needs a test. Tests must not require hardware: use the captured
fixtures in `tests/fixtures/` or the fake transports.

```powershell
pytest
pytest --cov=prnreset --cov-report=term-missing
```

The tests in `tests/test_safety.py` encode the guarantees the project makes to
its users. **A failure there is a safety bug, not a test bug.**

## Translations

Strings live in `src/prnreset/resources/i18n/fr.json` and `en.json`. Both
files must have the same keys.

To add a language, copy `en.json`, translate the values, and add the language
to `i18n.available_languages()` (it is discovered automatically from the file
names).

The French translation is the reference for the tone: plain, technical, and
never hiding a risk behind a euphemism.

## Commit messages

```
add Kyocera ECOSYS M2040dn counter manifest

The toner level and drum life are readable over SNMP using the
Printer MIB marker supplies table. No write path yet.
```

## Code of conduct

Be decent. Assume good faith. A disagreement about a protocol is a technical
discussion, not a personal one.

## License

Contributions are accepted under the **GNU Affero General Public License v3.0**
(`AGPL-3.0-only`). See [LICENSE](LICENSE).

The AGPL was chosen because the shipped Epson maintenance database derives
from work published under EUPL-1.2 and AGPL-3.0. EUPL-1.2 lists AGPL-3.0
among its compatible licences, so releasing under AGPL-3.0 satisfies every
upstream obligation at once.

If you contribute code that is itself derived from another project, say so
in the pull request and add the corresponding attribution to
[NOTICE.md](NOTICE.md), together with the upstream licence and the commit you
started from.
