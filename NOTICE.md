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

### CiRIP/ez-reset — AGPL-3.0 (Canon catalogue)

- Source: <https://github.com/CiRIP/ez-reset>
- Upstream file used: `src/ez_reset/devices.xml`
- Upstream commit used: `13c02c441d147bb01e34b215b5aa824c9f6fa6f1`
- Copyright (c) 2025–2026 CiRIP

Contribution: the **Canon part of the device catalogue** — the service-mode
entry procedure of the seven Canon families (`CANON-ST5`, `CANON-SY5`,
`CANON-SE5`, `CANON-SC5`, `CANON-SH5`, `CANON-SR5`, `CANON-SR6`), and the
`CANON-IPL` description of the vendor protocol: the command set, the status
codes, the per-series capabilities (firmware range, cipher method, supported
absorber rows), the operation table (the selector and the clear of each
waste-ink row), and the **cipher tables** of the three methods (the keyword
selector, the index and code arrays, the shift programs and the function
blocks). Redistributed in `src/prnreset/resources/db/canon.json` for 43 Canon
series.

The catalogue stores the procedures as prose fragments. They are transcribed
into ordered, localized steps by `tools/build_canon_db.py`, which refuses to
regenerate the database when the upstream text no longer contains the phrases
the transcription was made from.

The cipher tables are **cross-validated against the wire**: the frames they
produce are compared with the frames the `canon-megatank-reset` project
captured from a real PIXMA G6020, and all of them match byte for byte
(`tests/test_canon_cipher.py`).

### Jesssullivan/canon-megatank-reset — Zlib (code), CC-BY-4.0 (documentation)

- Source: <https://github.com/Jesssullivan/canon-megatank-reset>
- Copyright (c) 2026 Jess Sullivan

Contribution: the **reverse engineering of the Canon vendor maintenance
protocol**, as measured on a real PIXMA G6020:

- the **service-mode entry** and the **USB re-enumeration signal** that tells
  the button sequence was registered (the printer changes identity, for
  instance from `04a9:1865` to `04a9:12fe`);
- the **transport** — vendor control transfers on EP0 (`bmRequestType` `0x41`
  out, `0xC1` in, `bRequest = frame[0]`, `wValue = frame[1] << 8 | frame[2]`,
  the whole frame verbatim in the data stage) and the Windows `usbprint.sys`
  IOCTLs `0x220038` / `0x22003c` that carry them. Implemented in
  `src/prnreset/core/canon_usb.py` and `src/prnreset/core/usbprint.py`;
- the **session handshake** (`set_session` → `get_keyword` → `set_command` →
  `get_command`) and the fact that the per-session keyword keys the
  obfuscation of the frames. Implemented in
  `src/prnreset/core/canon_session.py`;
- the **cipher** — the functor-3 envelope and the functor-2 transform seeded by
  the bound keyword, with the two buffer roles (the envelope is the subject,
  the keyword is the seed). Implemented in
  `src/prnreset/core/canon_cipher.py`, an adaptation of the upstream
  `src/canon_megatank/protocol/wicreset.py` and
  `src/canon_megatank/protocol/servicemode_transport.py`;
- the **readback codec** of the `0x84` descriptor register — a keyword-XOR
  stream with a fixed selection table — recovered by the upstream from 40
  captured sessions. Implemented in `src/prnreset/core/canon_codec.py`;
- the **dataset format** of the readback sessions (`{i, kw, r84, r8c,
  ok84}`), which the upstream's analysis script consumes. Implemented in
  `src/prnreset/core/canon_dataset.py`, so the datasets are
  interchangeable;
- the **negative results** on the `0x8c` counter codec — not a per-byte
  keyword XOR, addition or multiplication, not GF(2)-linear in the three
  keyword bytes, and no LCG, GF(256) or permutation match. The offline
  analysis that reproduces them, and that goes beyond them, is in
  `src/prnreset/core/canon_crack.py`;
- the **commit behaviour** — a reset is only committed by a clean power-button
  shutdown, not by unplugging the printer.

The upstream code is distributed under the **Zlib** licence, which is
compatible with the AGPL-3.0 of this project; the documentation is
distributed under **CC-BY-4.0**, whose attribution requirement this file and
the headers of the adapted files satisfy.

The upstream project also recovered, from a wire capture and independently of
any catalogue, the `common` waste-ink operation — selector `10 07 7c` then
clear `0d 00 00`. That pair is exactly what the `CANON-IPL` operation table
of the `ez-reset` catalogue lists, which is the cross-validation of the whole
Canon part of this project.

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

The **Lexmark** support was not derived from any third-party code: the
measurements were taken on the machine itself, with read-only requests, and
are written down in `docs/research/lexmark-ews.md`. Lexmark's own
documentation — the *Embedded Web Server Administrator's Guide* and the
CX510 interactive guide — was used as the reference for the reset procedure
and for the fact that the maintenance page of the recent EWS generations
does not exist on the CX510 one.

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

The Canon database is generated the same way:

```console
$ python tools/build_canon_db.py --source path/to/ez-reset/devices.xml
```

The two databases can be compared at any time:

```console
$ python tools/build_ezreset_db.py --verify
$ python tools/build_canon_db.py --verify
```

The first report states, for every model described by both catalogues, whether
the read key, the write key, the reset map and the counter cells agree. The
parameters that decide what gets written to the printer agree for **every**
model. The second report lists the Canon series, the procedure that applies to
each of them and the vendor operations the catalogue advertises.
