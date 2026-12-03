# NOTICE

`prn-reset-hub` is free software distributed under the **GNU Affero General
Public License, version 3** (`AGPL-3.0-only`). The full text is in
[LICENSE](LICENSE).

This project would not exist without the reverse-engineering work of the
open-source community. This file records every upstream work whose **code or
data** has been incorporated, together with its licence and the exact
contribution.

---

## 1. Why AGPL-3.0

The Epson maintenance database shipped in `src/prnreset/resources/db/epson.json`
derives from databases published under the **European Union Public Licence
1.2** (EUPL-1.2) and the **GNU Affero General Public License 3** (AGPL-3.0).

EUPL-1.2 is a strong copyleft licence: redistributing a derived work carries
the EUPL obligations. The appendix of EUPL-1.2 lists **AGPL-3.0** among the
licences compatible with it, and the appendix of AGPL-3.0 lists **GPL-3.0**
(and therefore EUPL-1.2, which is a GPL-3.0-equivalent licence) among the
licences it is compatible with. Redistributing the merged database under
AGPL-3.0-only therefore satisfies every upstream obligation at once.

The choice of AGPL-3.0 also allows the project to vendor the D4 (IEEE 1284.4)
implementation and the Windows `USBPRINT` backend of `ez-reset`, which is
itself AGPL-3.0.

---

## 2. Works whose code was incorporated

### CiRIP/ez-reset — AGPL-3.0

- Source: <https://github.com/CiRIP/ez-reset>
- Upstream commit used: `13c02c441d147bb01e34b215b5aa824c9f6fa6f1`
- Copyright (c) 2025–2026 CiRIP

Contribution:

- the **IEEE 1284.4 (D4) session implementation** (`src/prnreset/core/d4.py`),
  adapted to this project's transport interface;
- the **Windows `USBPRINT` backend** (`src/prnreset/core/usbprint.py`), which
  opens a USB printer interface through `GUID_DEVINTERFACE_USBPRINT` without
  replacing the driver;
- the **`EPSON-CTRL` control channel** running over D4
  (`src/prnreset/core/epson_usb.py`);
- the **device catalogue** `src/ez_reset/devices.xml`, whose per-model service
  channel, waste-counter cells, reset values and completion masks are
  redistributed in `src/prnreset/resources/db/epson-ezreset.json` (see
  section 3).

### rene-aguirre/pywinusb — BSD-3-Clause

- Source: <https://github.com/rene-aguirre/pywinusb>
- Copyright (c) 2008–2012 RENE F. AGUIRRE

Contribution: the `USBPRINT` IOCTL numbers and the `GUID_DEVINTERFACE_USBPRINT`
definition, as vendored by `ez-reset` in
`src/ez_reset/win_usbprint/winapi.py` and carried over into
`src/prnreset/core/usbprint.py`. The BSD notice is reproduced verbatim in the
header of that file.

### Onur Kesim — epson-l3251-usb-reset — AGPL-3.0

- Source: <https://github.com/onur-kesim/epson-l3251-usb-reset>

Contribution: the protocol-level reference for reaching the Epson
`EPSON-CTRL` EEPROM service command over USB on Windows using only `ctypes`
(no `pywin32`), and the write-key encoding rule.

### p20f/reinkpy-epson-usb — AGPL-3.0

- Source: <https://github.com/p20f/reinkpy-epson-usb>

Contribution: the cross-check of the `EPSON-CTRL` framing and of the D4
socket name (`EPSON-CTRL`) used by the USB channel.

---

## 3. Works whose data was incorporated

### Ircama/epson_print_conf — EUPL-1.2

- Source: <https://github.com/Ircama/epson_print_conf>
- Copyright (c) 2024–2025 Ircama

Contribution: the **verified model profiles** — per-model EEPROM read key,
write key, waste-counter addresses, reset values and counter dividers — for
the models it covers, and the description of the `EPSON-CTRL` EEPROM service
command. Redistributed in `src/prnreset/resources/db/epson.json`.

### atufi/reinkpy — AGPL-3.0

- Source: <https://codeberg.org/atufi/reinkpy>

Contribution: the **wide model coverage** — EEPROM addresses and access keys
for more than one thousand Epson models. Redistributed in
`src/prnreset/resources/db/epson.json`.

### MAkcanca/epson-waste-reset — EUPL-1.2

- Source: <https://github.com/MAkcanca/epson-waste-reset>
- Upstream commit used: `e1d0f2ef020031bac19102f3d8817e891e3088b0`
- Copyright (c) MAkcanca

Contribution: the **merged and cross-validated database** from which
`src/prnreset/resources/db/epson.json` is generated (1 271 models), and the
published protocol reference (frame layout, OID encoding, EEPROM answer
format, counter decoding convention) that
`src/prnreset/core/epson_ctrl.py` implements.

The upstream project ships no `LICENSE` file; its `NOTICE.md` states that
redistributing the derived `models.py` carries EUPL-1.2 obligations. This
project honours those obligations by releasing the derived database under
AGPL-3.0-only, which EUPL-1.2 explicitly allows.

### CiRIP/ez-reset — AGPL-3.0 (device catalogue)

- Source: <https://github.com/CiRIP/ez-reset>
- Upstream file used: `src/ez_reset/devices.xml`
- Upstream commit used: `13c02c441d147bb01e34b215b5aa824c9f6fa6f1`
- Copyright (c) 2025–2026 CiRIP

Contribution: the **device catalogue** — the per-model service channel (EEPROM
read key and write key), the waste-counter cells, the reset values and the
completion masks — for 1 026 Epson models. Redistributed in
`src/prnreset/resources/db/epson-ezreset.json`.

The catalogue is parsed by `tools/build_ezreset_db.py`, which follows the
conventions of the reference generator of `Ircama/epson_print_conf`
(`parse_devices.py`): the `<entry>` elements of a counter are concatenated,
the `<max>` element gives the full scale (`max / 100`), and the `<keyword>`
element is stored one byte above the raw write key.

Two catalogues describe the same printers. The imported one is **merged** with
the primary database at load time (`src/prnreset/core/epson_db.py`): the
parameters that decide what gets written — the read key, the write key and the
reset map — always come from the primary database, and the two agree on them
for every single model. The counters come from the description that knows the
most cells and the most full scales.

### Jesssullivan/canon-megatank-reset — Zlib (code), CC-BY-4.0 (documentation)

- Source: <https://github.com/Jesssullivan/canon-megatank-reset>
- Copyright (c) 2026 Jess Sullivan

Contribution: the **Canon 5B00 service-mode procedure** (the button
combination, the serial-entry screen and the error-code semantics) and the
counter-reset sequence for the Canon MegaTank / G-series models.

---

## 4. Projects consulted for their findings, not incorporated

The following works were read while researching the protocols. No code and no
data from them were copied into this repository; they are credited because
their published findings and field reports are the reason several procedures
in this project are known to work at all.

| Project | Licence | What it contributed |
|---|---|---|
| [Damnitbran/padzero](https://github.com/Damnitbran/padzero) | AGPL-3.0 | The dry-run-by-default safety model and the "counter ≠ part" distinction that this project reproduces. |
| [devmosman/MaintenanceCounterUtility](https://github.com/devmosman/MaintenanceCounterUtility) | EUPL-1.2 | The Windows/USB access pattern based on `ctypes` and the standard library only. |
| [9M2PJU/9M2PJU-Canon-PIXMA-GSeries-Tool](https://github.com/9M2PJU/9M2PJU-Canon-PIXMA-GSeries-Tool) | GPL-3.0 | The Canon G-series service-mode entry sequence. |
| [leecher1337/pixma](https://github.com/leecher1337/pixma) | No licence declared | Prior work on Canon PIXMA firmware internals. |

`leecher1337/pixma` declares no licence. It was read for research only and
nothing from it was reused.

---

## 5. Reproducing the derived database

The Epson database is generated, never hand-edited:

```console
$ python tools/build_epson_db.py --source path/to/epson-waste-reset/models.py
$ python tools/build_ezreset_db.py --source path/to/ez-reset/devices.xml
```

The script embeds the upstream URLs, licences and commit hashes, and writes
them into the `_meta.provenance` block of the generated file so that the
provenance travels with the data.

The two databases can be compared at any time:

```console
$ python tools/build_ezreset_db.py --verify
```

The report states, for every model described by both catalogues, whether the
read key, the write key, the reset map and the counter cells agree. The
parameters that decide what gets written to the printer agree for **every**
model.
