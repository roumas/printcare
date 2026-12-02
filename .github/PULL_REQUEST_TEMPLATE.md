## What to check

- [ ] The manifest loads without errors (`prnreset show <model>`).
- [ ] Every counter has a label in French **and** English.
- [ ] The service-mode steps are physically accurate and ordered.
- [ ] The offsets are confirmed on real hardware, or `verified: false` is set.
- [ ] No serial number or other unique identifier appears in the files.
- [ ] `pytest` passes.
- [ ] `ruff check .` and `ruff format --check .` pass.
- [ ] The capture file (if any) does not contain personal data.

## Description

<!-- What does this change, and why? -->

## Hardware used for testing

<!-- Brand, model, firmware version. The physical part was / was not replaced. -->

## Checklist

- [ ] Tests added or updated
- [ ] Documentation updated
- [ ] Translations updated (both `fr.json` and `en.json`)
