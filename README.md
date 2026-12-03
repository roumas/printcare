# prn-reset-hub

**Unified maintenance-counter service for printers.**

Most open-source "printer counter reset" projects are one Python script per
brand, mostly in English, with no backup, no verification and no UI. This
project aims to be the opposite: **one interface**, **one manifest format**,
**one safety model**, and a community knowledge base that survives firmware
updates.

```
┌──────────────────────────────────────────────────────────────┐
│  Détection  →  Compteurs  →  Procédures  →  Sauvegardes      │
│      ↓            ↓             ↓              ↓             │
│  USB / TCP / SNMP / HTTP   manifests   guided steps   backups │
└──────────────────────────────────────────────────────────────┘
```

---

## What it does

- **Detect** printers over USB, and over the network (TCP/9100 + PJL, SNMP,
  HTTP). The local networks are searched **on their own** when the window
  opens: a printer that is plugged into the wall is reachable without the
  user having to know its address.
- **Identify** them via `@PJL INFO ID`, USB VID/PID and vendor strings.
- **Read** maintenance counters: waste-ink pages, total pages, toner level,
  drum life, waste-box level, developer unit, fuser.
- **Explain** how each manufacturer expects the machine to be controlled:
  service-mode entry procedure, LED states, vendor protocol notes, known-good
  firmware versions.
- **Back up** the raw maintenance storage before any write, and **diff** two
  backups byte by byte.
- **Reset** counters, with read-back verification, a mandatory backup and an
  append-only audit log.

### Coverage

**Epson.** The maintenance parameters of **1 346 models** are shipped in two
machine-readable databases, merged and cross-validated at load time: the
parameters that decide what gets written to the printer — the EEPROM read key,
the write key and the reset map — agree between the two independent upstream
catalogues for every model they describe in common. The human layer — the
procedure, the labels, the warnings — stays in the YAML manifests, and a
manifest is generated on the fly for the models that do not have one yet.

The counters are readable **over the network**: Epson encodes the `EPSON-CTRL`
command frame into a dotted OID, so a plain SNMP GET performs the request.
No service mode, no driver replacement, no cable. The values have been
compared with the reference implementation on a real XP-700 and are
identical (`22.73 %` / `0.07 %` on both sides).

See [docs/research/epson-counter-decoding.md](docs/research/epson-counter-decoding.md)
for how the counters are decoded and why.

**Canon.** The **service-mode entry procedure** of the seven Canon families
and the vendor protocol capabilities of **43 series** are shipped in
`resources/db/canon.json`. The procedure is the part that decides whether the
repair goes well: the number of button taps counts exactly, and a wrong count
starts a mode that *looks* like service mode but answers nothing.

The **read-only** half of the vendor protocol is implemented: the vendor
control transfers, the session handshake, the obfuscation of the commands,
and the codec of the device descriptor register. `prnreset canon-probe` opens
a session on a printer in service mode, reads the live keyword and checks
the descriptor against the value it is known to have.

The **counter** register (`0x8c`) is still encrypted with a codec that has
not been cracked, and cracking it needs data only a printer can produce.
Both halves of that toolchain are shipped: `prnreset canon-dataset` collects
the read-only sessions, and `prnreset canon-analyse` tries to crack the
codec offline and reports what it found.

**Canon has no write path yet, and this is deliberate.** Canon's maintenance
protocol is obfuscated, and the register that holds the absorber counter has
not been identified in a portable way: the counter cannot be read back after a
write. This project's safety model requires a verified read-back after every
write, so it does not offer a Canon reset yet. The counter is declared and
labelled, and marked as not reachable — plainly, in the interface.

See [docs/research/canon-service-mode.md](docs/research/canon-service-mode.md)
for the transport, the handshake, the cipher and what is still missing.

**Lexmark.** The laser side of the toolbox: the state of the consumables is
read in the **Embedded Web Server**, the web interface every networked
Lexmark has had for twenty years. The supply page is parsed as a document —
not scraped with a regular expression — because its labels follow the
language of the printer: the parser recognises the French and the English
ones and reports canonical part keys.

On the CX510de generation, the EWS exposes **no** maintenance page and
**no** reset endpoint: the maintenance-kit counter is reset from the
diagnostic menu of the machine, and that procedure is documented in the
manifest rather than automated. A read-back is possible (`SuppliesStatus.html`
goes back to 100 %), which is exactly what the safety model would require —
but there is no write to verify.

See [docs/research/lexmark-ews.md](docs/research/lexmark-ews.md) for the
measurements, the page structure and what is still missing.

### How the network lane is chosen

A printer on the network can answer on four channels, and they do not carry
the same thing. The manifest says where its counters live, and the lane
follows from that — the tool never guesses:

| What the manifest declares | Lane | What travels |
|---|---|---|
| `kind: http` counters | HTTP (port 80) | the embedded web server pages |
| `kind: snmp` counters | SNMP (port 161) | the Printer MIB objects |
| the Epson brand | SNMP (port 161) | the `EPSON-CTRL` frame, encoded into an OID |
| anything else | TCP (port 9100) | `@PJL INFO …` |

Two details are worth knowing. The Epson rule is a brand rule, not a
counter rule: the `EPSON-CTRL` frame is only spoken over SNMP (encoded into
an OID) or over USB (IEEE 1284.4), so raw TCP would only ever time out.
And the SNMP client speaks both v1 and v2c, because some firmwares answer
only one of them — the XP-700 answers v1 only, the CX510de answers both.

The three lanes are probed in parallel, each in its own thread, and the
table is filled as the answers come in. The scan is bounded to the local
networks, it can be stopped, and it is always reported — never silent.

## Design principles

### 1. The manifest is the source of truth

Adding a printer model should be a YAML file, not a code change.

```yaml
id: epson.et-2750
brand: epson
model: "ET-2750"
display_name: "Epson EcoTank ET-2750"
usb:
  vid: "0x04B8"
  pids: ["0x0106", "0x0113"]
service_mode:
  required: true
  steps:
    - fr: "Maintenez le bouton « Alimentation » et appuyez sur « Arrêt » pendant 5 secondes."
    - en: "Hold the « Power » button and press « Stop » for 5 seconds."
counters:
  - id: waste_ink_pages
    label: { fr: "Pages depuis le remplacement du tampon", en: "Pages since pad replacement" }
    kind: eeprom
    offset: 280
    encoding: uint32_be
    threshold: 19000
    writable: true
    write_offset: 280
    write_value: 0
verified: false
```

Counter descriptions are localized in the manifest, so the French and English
interfaces describe the exact same thing.

### 2. Safety is the default, not a setting

- Writes are **simulated** until live mode is explicitly armed.
- Arming is **scoped to one device**: connecting to another printer disarms it.
- A **verified backup is mandatory** before any write.
- Refusing to write a byte counter unless the **physical consumable has been
  replaced** (this is the single most common way to destroy an inkjet).
- **Leased or page-billed devices** are flagged: manipulating their counters
  can breach a service contract.
- Every decision is written to an **append-only JSONL audit log**.

### 3. Never claim more than you know

A manifest carries a `verified: false` flag. Unverified recipes are refused
unless the user explicitly enables them. When a protocol has not been
captured yet, the driver says so instead of writing blindly.

### 4. Multi-language from day one

Translations are plain JSON files (`resources/i18n/fr.json`, `en.json`) with no
code generation, so the CLI and the GUI share the exact same strings.

---

## Installation

```powershell
git clone https://github.com/OWNER/prn-reset-hub.git
cd prn-reset-hub
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[gui,dev]"
```

Then:

```powershell
prnreset-gui      # desktop interface
prnreset doctor   # diagnose USB backend, drivers, permissions
```

Without activating the environment, `run-gui.bat` does the same thing from a
double-click, using the `.venv` in the repository.

### Standalone executable

To hand the application to someone who has no Python, build it:

```powershell
.\scripts\build.ps1
```

The result is `dist\prn-reset-hub.exe`, a single file that bundles the
interpreter, Qt, the model databases, the manifests, the translations and the
stylesheet. Building takes a few minutes; the extract-on-start cost of a
one-file build is a few seconds.

Pass `-OneDir` to get a folder instead (`dist\prn-reset-hub\`): it starts
faster and is easier to inspect, at the price of several files to copy.
`-SkipTests` skips the test suite when iterating on the packaging only.

The executable is not signed, so Windows SmartScreen may warn on first launch
("More info" then "Run anyway"); that is expected for a self-built binary.

### Windows USB driver

Raw USB access to a printer interface requires **WinUSB** (or libusbK) instead
of the default print driver. Without it, access is denied even as
Administrator. `prnreset doctor` prints the exact steps, and
`scripts\install_usb_driver.ps1` automates it.

---

## Command line

```powershell
prnreset models                                  # list supported models
prnreset models --database --brand canon         # list the maintenance databases
prnreset show et-2750                           # full manifest of a model
prnreset show g6020                             # procedure of the Canon G6000 series
prnreset detect --network 192.168.1.0/24        # find printers (TCP/PJL)
prnreset detect --http 192.168.1.0/24           # find printers (embedded web server)
prnreset read   --device usb:04b8:0106          # read counters
prnreset read   --host 192.168.1.48             # read a network printer
prnreset read   --host 192.168.1.48 --protocol http   # force one channel
prnreset backup --device usb:04b8:0106          # capture a backup
prnreset reset waste_ink_pages --device usb:04b8:0106             # dry-run
prnreset reset waste_ink_pages --device usb:04b8:0106 --live \
        --physical-replaced                      # real write
prnreset backups --compare a.prnbak b.prnbak    # byte-level diff
prnreset capture --target 04b8:0106             # record a raw exchange
prnreset canon-probe --model g6020              # read-only Canon session probe
prnreset canon-dataset --count 40               # collect the codec dataset
prnreset canon-analyse                          # crack the counter codec offline
```

`prnreset capture` is the contribution tool: it records what actually goes over
the wire, which is the missing piece needed to turn a manifest from
*unverified* to *verified*.

---

## Project layout

```
src/prnreset/
├── core/
│   ├── models.py      manifest schema (strict, pydantic)
│   ├── manifest.py    loader, registry, fuzzy matching, community DB
│   ├── codec.py       byte encode/decode, masked writes
│   ├── safety.py      the safety policy
│   ├── backup.py      snapshot format, diff, restore
│   ├── audit.py       append-only audit trail
│   ├── session.py     manifest + driver + transport + policy
│   ├── transport.py   the Transport interface
│   ├── usb.py         PyUSB transport + Windows driver guidance
│   ├── tcp.py         raw TCP (port 9100)
│   ├── http.py        embedded web interface
│   ├── snmp.py        SNMP v1/v2c client and transport, no external dependency
│   ├── epson_snmp.py  the EPSON-CTRL frame carried by an SNMP OID
│   ├── lexmark.py     Lexmark EWS client and supply-page parser
│   ├── pjl.py         PJL command builder and parser
│   ├── escp.py        ESC/P command notation
│   └── drivers/       one module per brand
├── ui/                PySide6 desktop application
├── resources/
│   ├── manifests/     the model database (YAML)
│   ├── db/            the machine-readable maintenance databases
│   ├── i18n/          fr.json, en.json
│   └── style.qss
└── cli.py
```

---

## Contributing a printer model

1. Run `prnreset capture --target <VID:PID>` while the vendor utility talks to
   the printer.
2. Write a manifest in `src/prnreset/resources/manifests/<brand>/<model>.yaml`.
3. Set `verified: false` until someone else confirms it on their hardware.
4. Open a PR including the capture file and the manifest.

See `docs/adding-a-model.md` and `docs/reverse-engineering.md`.

---

## Legal scope

This tool is for **repairing equipment you own or are authorised to maintain**.

- Resetting a counter without replacing the physical part can permanently
  damage the printer.
- Manipulating counters on leased or page-billed devices can breach a service
  contract or constitute billing fraud.
- Bypassing vendor access controls may be illegal in your jurisdiction.
- Printing and service agreements in the EU are strengthened by Directive
  2019/771 (right to repair).

In France, the relevant criminal provisions are articles 323-1 to 323-7 of
the Code pénal (unauthorised access to information systems) and the data
protection rules of the RGPD / CNIL.

The project ships with safety rails precisely because the line between
"repair" and "fraud" is the user's responsibility, not the tool's.

---

## License

**GNU Affero General Public License v3.0** (`AGPL-3.0-only`). See
[LICENSE](LICENSE).

The project is AGPL-licensed because the Epson maintenance database it
ships derives from databases published under EUPL-1.2 and AGPL-3.0; EUPL-1.2
explicitly lists AGPL-3.0 among the compatible licences. The upstream
projects, and what each of them contributed, are itemised in
[NOTICE.md](NOTICE.md).
