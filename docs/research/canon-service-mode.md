# Canon service mode and the obfuscated vendor protocol

This note records what is known about Canon's maintenance channel, what this
project does with it, and what it deliberately does **not** do.

It exists for three reasons:

1. the **service-mode procedure** is the part a repairer needs first, and it
   differs from one Canon family to the next;
2. the vendor protocol is **obfuscated**, and the counter register has not
   been identified in a portable way — so the honest answer for Canon is not
   yet "here is your reset", but "here is how to get into service mode, here
   is how the channel works, and here is what is still missing";
3. a decision that is not written down gets reinvented, badly, by the next
   contributor.

## Sources

| Work | Licence | What it contributes here |
|---|---|---|
| [`CiRIP/ez-reset`](https://github.com/CiRIP/ez-reset) | AGPL-3.0 | The per-family service-mode procedures and the structure of the vendor protocol (`CANON-IPL`). |
| [`Jesssullivan/canon-megatank-reset`](https://github.com/Jesssullivan/canon-megatank-reset) | Zlib (code), CC-BY-4.0 (documentation) | The transport, the session handshake, the cipher, the commit behaviour — all measured on a real PIXMA G6020. |

Everything the upstream measured is marked **(G6020-observed)**. The method
generalises; the specific numbers are model-specific.

## (a) The error

`5B00` — *ink absorber is full* — is raised by the firmware when the
waste-ink absorber counter, a value in the printer's EEPROM, crosses a
threshold. The counter grows as the firmware parks ink in the absorber.

The counter is the only thing that raises the error. A printer whose sponge
is clean but whose counter is full is a printer that does not print; that is
the situation this whole note is about.

**Replace or drain the absorber before resetting the counter.** Resetting
lets the printer print again; if the absorber really is full, printing risks
ink overflow.

## (b) Entering service mode

Service mode is a **device-side firmware state entered by a front-panel
button sequence**. There is no "enter service mode" request on the wire:
until a person has pressed the buttons, every resetter is inert.

The upstream catalogue documents **seven families**, each with its own
sequence. They are imported into `resources/db/canon.json` and shown in the
procedure page:

| Family | Bouton maintenu | Bouton à presser | Appuis | Séries |
|---|---|---|---|---|
| `canon-st5` | reprise/annulation | marche, puis reprise/annulation | 5 | MG5100, MG5200 |
| `canon-sy5` | marche | reprise/annulation | 5 | TS6300, TS7330, TS7400 |
| `canon-se5` | reprise/annulation | marche, puis reprise/annulation | 5 | MG5500, MG5600, MG5700, MB2000, MB2100, MB2700, MB5400, GM2000, TS6000, MX470, MX490, G1000, G2000, G3000, G4000 |
| `canon-sc5` | zone LCD « reprise/annulation » | marche, puis zone LCD | 5 | TS8000, TS8130, TS8230, TS8300, TS8330, TS8430, TS8530, TS8630, TR8500, TR8630, TS9500 |
| `canon-sh5` | zone LCD « copie » | marche, puis zone LCD « stop/annulation » | 5 | TS9100 |
| `canon-sr5` | marche | reprise/annulation | 5 | TS5000, TS5100, TS6130, TS700, G1010, G2010, G3010, G4010, G5000, G6000 |
| `canon-sr6` | marche | reprise/annulation | **6** | G7000 |

Two warnings come with almost every family:

* **The number of taps is exact.** A different number starts a mode that is
  *indistinguishable* from service mode but does not answer service
  commands. The operator sees a printer that looks right and is not.
* **The mode can be blocked.** On the `se5`, `sr5` and `sr6` families, if the
  error LED stays on (not blinking) and the power LED is off at the end, the
  service mode was blocked. The upstream catalogue knows of only one remedy:
  replacing the EEPROM chip.

The upstream field guide gives the generic shape of the sequence (power off,
hold Stop/Resume, press and hold Power, release Stop, tap Stop ~5–6 while
still holding Power, release Power) — the *shape* is common, the *count* is
not. That is exactly why the per-family table above exists.

## (c) The sign that the sequence worked

The decisive, scriptable signal is that **the printer re-enumerates with a
different USB identity** (G6020-observed):

| Mode | PID | Interfaces |
|---|---|---|
| Normal | `04a9:1865` | 6 interfaces, including a still-image (usbscan) interface |
| **Service** | **`04a9:12fe`** | a **single** printer-class interface |

The service PID is **model-specific** — do not hard-code `12fe`. This
project knows two sets:

* `0x0092`–`0x0095`, from the PIXMA G3411 (see
  `resources/manifests/canon/pixma-g3411.yaml`);
* `0x12fe`, from the PIXMA G6020.

The endpoint and interface numbers change with the mode, so the device has to
be re-enumerated after entry rather than reusing the normal-mode handles.

## (d) The transport — vendor control transfers

The maintenance channel is **EP0 vendor control transfers**, reproducing what
Windows' `usbprint.sys` emits for its `VENDOR_SET_COMMAND` and
`VENDOR_GET_COMMAND` IOCTLs:

| Direction | `bmRequestType` | `bRequest` | `wValue` | `wIndex` | Data stage |
|---|---|---|---|---|---|
| **SET** (host → device) | `0x41` (vendor, interface, OUT) | `frame[0]` | `(frame[1] << 8) \| frame[2]` | `0x0000` | **the whole frame, verbatim** |
| **GET** (device → host) | `0xC1` (vendor, interface, IN) | `frame[0]` | `(frame[1] << 8) \| frame[2]` | `0x0000` | reply of the requested length |

On Windows, the tools reach this through `DeviceIoControl`:
`IOCTL 0x220038` (VENDOR_SET → control-OUT `0x41`) and `IOCTL 0x22003c`
(VENDOR_GET → control-IN `0xC1`). The whole input buffer is the OUT data
stage, with `wLength = len(frame)`.

Two gotchas that cost the upstream weeks:

* **Do not strip the prefix.** The first three bytes of the frame seed
  `bRequest` and `wValue` *and* remain the first three bytes of the data
  stage. Attempts that split the header from the payload STALL.
* **One page.** `usbprint.sys` caps a control buffer at 4096 bytes; a larger
  read fails with `ERROR_CRC`. Clamp the request, or read in page-sized
  chunks.

This project already has the Windows `USBPRINT` backend
(`src/prnreset/core/usbprint.py`), which opens the printer interface through
`GUID_DEVINTERFACE_USBPRINT` with no driver replacement, and it already
performs `DeviceIoControl`. The vendor transfers would be a small addition
on top of it.

## (e) The session

The maintenance exchange is an ordered handshake. Recognising its *shape* is
what lets you talk to a model whose command bytes differ:

```
1. set_session   SET 0x81 ...      opens a session
2. get_keyword   GET 0x82          the device returns a live per-session keyword
3. set_command   SET 0x85 ...      the maintenance command (operand)
4. get_command   GET 0x86          poll for the status / completion reply
```

* The keyword of step 2 is **fresh for every session** (G6020: three bytes,
  e.g. `e4 7c 5a`). It keys the obfuscation of the commands.
* A read is **"prime then read"**: send the frame, *then* read the reply. A
  cold read with nothing armed times out.
* `get_command` (`0x86`) answers **empty by design** on the G6020. An empty
  read is not a failure, and it is not a confirmation either: an
  acknowledgement is acceptance, not commit.

The command bytes may differ per model; identify them by **role**, not by
assuming the G6020 numbers.

## (f) The obfuscation

Expect at least **two** layers, and do not assume one cipher covers
everything.

**At rest — the template database.** The vendor tool ships its model
database inside an encrypted `APP.BIN` container: strip the footer →
3DES-EDE3-CBC (a zero key and IV built from empty strings) → strip the
padding → inflate → `devices.xml`. The per-model command tables come out of
that decrypted file.

**In motion — the frames.** The maintenance frames are run through a
*functor-3 envelope*, XOR-enciphered by a *functor-2* transform seeded with
the bound session keyword. The decisive correction the upstream made was a
**buffer-role swap**: the transform's subject is the 20-byte envelope and its
seed is the bound keyword — not the other way round. With that fix, the
genuine 23-byte `set_command` (`85 00 00 || 20-byte ciphertext`) is
reproduced **byte-exact (23/23)** against the captured wire frames. The
transform is invertible, so the firmware decrypts our ciphertext back into a
legitimate command.

The upstream measured one more practical truth: on the G6020, the device
acknowledged **plain** operand frames, so a working clear may need no cipher
at all — but the genuine frames are ciphered, and relying on the plain path
would be relying on an undocumented tolerance.

## (g) The counter registers

Service-mode status reads come back obfuscated with the live keyword:

* `0x84` — a **constant device/status descriptor**, not the live counter: its
  decoded plaintext is identical before and after a clear. Its codec is a
  simple keyword-XOR stream, cracked (40/40 byte-exact over random
  keywords, validated out of sample).
* `0x8c` — the **more likely counter register** (it varies independently),
  but its codec is **nonlinear** in all three keyword bytes and is **not
  cracked**.

This is the point where the work stops, and it is the reason this project
does not offer a Canon reset yet: **the value cannot be read back**.

The method to find it on a new model is documented by the upstream and is
worth repeating here, because it is the method, not the answer, that
transfers:

1. enumerate the read commands and read each register over several sessions
   of constant state — the keyword changes, a given register's plaintext
   should not;
2. crack the per-register read codec enough to compare plaintexts;
3. issue a clear (only once the write path is trusted), shut the printer
   down cleanly, and re-read: the register whose decoded value **drops** is
   the counter;
4. cross-check the operand against the model's template database.

## (h) The commit

The clear is **not** committed by the writes alone, and **not** by an abrupt
unplug. It is committed by a **clean power-button shutdown** (G6020-observed):
release the USB handle, then power the printer off with the button, so that
the firmware parks the printhead and flushes the cleared EEPROM page. An
unplug skips the flush and the 5B00 comes back.

This is also why the vendor tool refuses to "just save" the reset by cutting
the power.

## (i) The structure of the `CANON-IPL` block

The upstream catalogue carries the whole vendor protocol description in one
XML block. It is worth documenting, because it is the map of the territory.

**Statuses** — the completion code of a command:

| Code | Meaning |
|---|---|
| `0x00` | the chosen device command completed successfully |
| `0x01` | the printer is not ready to execute the selected command |
| `0xFF` | the command is not supported by the selected printer |

**Commands** — the five opcodes and their direction:

| Name | Direction | Prefix |
|---|---|---|
| `set_session` | set | `0x81 0x00 0x00 0x03` |
| `get_version` | get | `0x8A 0x00 0x00 0x00` |
| `get_keyword` | get | `0x82 0x00 0x00 0x00` |
| `get_command` | get | `0x86 0x00 0x00 0x00` |
| `set_command` | set | `0x85 0x00 0x00 0x00` |

**Functions** — what the commands do. Every waste operation is a *selector*
followed by a *clear*:

| Label | Selector | Clear |
|---|---|---|
| `common` | `0x10 0x07 0x7C` | `0x0D 0x00 0x00` |
| `platen` | `0x10 0x07 0x7C` | `0x0D 0x01 0x00` |
| `black` | `0x10 0x07 0x7C` | `0x0D 0x03 0x00` |
| `color` | `0x10 0x07 0x7C` | `0x0D 0x04 0x00` |
| `away` | `0x10 0x07 0x7C` | `0x0D 0x05 0x00` |
| `home` | `0x10 0x07 0x7C` | `0x0D 0x06 0x00` |
| `query` (normal) | `0x10 0x07 0x7C` | `0x15` |

**This table is the cross-validation of the whole note.** The upstream
project recovered the `common` clear from the wire, on a real G6020, without
ever seeing this catalogue: `85 00 00 00 00 10 07 7c` (selector) then
`85 00 00 00 00 0d 00 00` (clear). The catalogue's `common` row is exactly
that pair. Two independent routes — a wire capture and a decrypted template
database — agree on the operand bytes.

**Printers** — one row per series, with the firmware range it applies to,
the cipher *method*, and the operations the vendor tool advertises:

```xml
<model>MG5100 series<min>0x00</min><max>9000</max><method>1</method>
       <support>query;waste:common</support></model>
```

A series may have several rows: the `MG5500` series is split into a
`0x00–0x2030` row (method 2) and a `0x2040–0x9000` row (method 3). The row
whose range covers the firmware of the printer is the one that applies. The
`support` list is the set of absorber rows the series can clear: `common`,
`platen`, `black`, `color`, `away`, `home`.

The firmware versions are **four-digit hexadecimal numbers**, written
sometimes with the `0x` prefix and sometimes without: the `<information>`
table settles the ambiguity by spelling the same ranges out (`0000 - 9000`,
`1020 - 9000`). This project imports them as hexadecimal — reading `2030`
as decimal would put the MG5500 on the wrong cipher method for every
firmware.

**Information** — the firmware-range table, with up to three ranges per
model, used to pick the row.

**Resolution / encoders** — the cipher tables themselves: the handler and
functor identifiers, the keyword transform (`codes`, `index`, `value`) and
the command transform (five index arrays, seven code arrays and the shift
tables). This is the machine form of the functor-2/functor-3 description of
section (f).

## (j) What this project implements — and what it does not

**Implements:**

* the service-mode procedure of every family, in French and English, with
  the warnings of the manufacturer (`resources/db/canon.json`, generated by
  `tools/build_canon_db.py`);
* the per-series vendor capabilities (method, firmware range, supported
  absorber rows), stored with their provenance;
* the detection of the service-mode USB PID shift, for the models whose
  service PID is documented;
* a manifest per series, so that `prnreset show g6020` gives the procedure
  of the G6000 series;
* **the transport** (section d): the vendor control transfers, on top of the
  Windows `USBPRINT` backend — `src/prnreset/core/canon_usb.py`, with the
  `VENDOR_SET` / `VENDOR_GET` IOCTLs added to
  `src/prnreset/core/usbprint.py`;
* **the cipher** (section f): the functor-3 envelope and the functor-2
  transform, with the cipher tables imported from the catalogue —
  `src/prnreset/core/canon_cipher.py`;
* **the session** (section e): the `set_session` → `get_keyword` handshake,
  the bare read headers, and the readback registers — 
  `src/prnreset/core/canon_session.py`;
* **the `0x84` readback codec** (section g), which is cracked —
  `src/prnreset/core/canon_codec.py`;
* a **read-only probe**, `prnreset canon-probe`, that opens a session, reads
  the live keyword, reads the descriptor register and checks it against the
  value it is known to have.

**Does not implement, on purpose:**

* **the write.** The counter cannot be read back (section g), and this
  project's safety model requires a verified read-back after every write. A
  Canon reset would therefore be an unverifiable write, which is exactly what
  this project refuses to do. `CanonSession.set_command` raises
  `CanonWriteRefused` rather than leaving a trap for the next contributor;
* **the `0x8c` codec.** The replies of the counter register can be captured
  but not interpreted, so the counter has no value to show.

The counter is still **declared** in the manifest, with its label and its
threshold, and marked as not reachable: the user sees what the machine
holds, and sees plainly that this project cannot read it yet.

### The cross-validation of the cipher

The cipher tables come from the **catalogue** (`CANON-IPL` → `<encoders>`);
the expected frames come from the **wire**, captured by the upstream project
on a real G6020. The two have to agree, byte for byte:

| Frame | Keyword | Expected | Reproduced |
|---|---|---|---|
| `set_session` | template default `4D B6 AB 00` | `81 00 00 9a 4d c7 5b …` | yes |
| `set_command` selector | template default | `85 00 00 9a 4d c7 5b …` | yes |
| `set_command` clear | template default | `85 00 00 9a 4d c7 5b …` | yes |
| `set_command` selector | live `e4 7c 5a 00` | `85 00 00 db bb 00 67 …` | yes |
| `set_command` clear | live `e4 7c 5a 00` | `85 00 00 4d bb 00 67 …` | yes |
| `set_command` selector | `11 22 33 44` | `85 00 00 70 7e aa 7a …` | yes |
| `set_command` clear | `11 22 33 44` | `85 00 00 70 7e aa 7a …` | yes |

Seven frames, seven exact matches (`tests/test_canon_cipher.py`). The
readback codec is checked the same way, against a captured `0x84` reply and
its keyword (`tests/test_canon_codec.py`).

**This is not a hardware validation.** The frames are the ones the vendor
tool emits — reproduced from the catalogue's tables — and the readback codec
is checked against a capture. Neither proves that a printer accepts them.
That is what the probe is for, and it still needs a printer.

### The two lanes

The upstream project observes **two transports** for the same maintenance
payload, and they must not be confused:

| Lane | Setup | Data stage | Payload |
|---|---|---|---|
| **usbprint** (Windows, `usbprint.sys`) | `bmRequestType 0x41` / `0xC1`, recipient = interface | the **whole frame**, prefix included | enciphered |
| **raw WinUSB** (the vendor tool) | `bmRequestType 0x40`, recipient = device | the payload only | clear |

This project implements the **usbprint lane**, because it is the one a
Windows application reaches through the printer driver, and because the
byte-exact ground-truth frames were captured on it. The raw-WinUSB lane
appears in the upstream's `ctrl-reset-sample-20260601` capture, where the
absorber reset is `bmRequestType 0x40 / bRequest 0x85 / data 00 03 01 03 07`.

### The counter codec, and the data it needs

The `0x8c` reply is obfuscated with the per-session keyword. The upstream
established that it is **not** a per-byte keyword XOR, addition or
multiplication, that it is **not** GF(2)-linear in the three keyword bytes,
and that no LCG, GF(256) or permutation matches. It recovered the `0x84`
codec the same way, from a dataset of 40 sessions.

**That dataset was never published.** It lived in `/tmp` on the author's
machine, and the upstream repository carries the capture *script* but not
the capture *data*. So the counter codec cannot be cracked from the
published material alone — it needs a printer.

This project therefore ships both halves of the missing tool:

* `prnreset canon-dataset --count 40` runs the read-only sessions and
  writes the dataset (`src/prnreset/core/canon_dataset.py`). Every session
  is checked against the known `0x84` codec, so a half-open session is
  flagged instead of poisoning the analysis. The format is the upstream's,
  so the datasets are interchangeable.
* `prnreset canon-analyse` reads a dataset and tries to crack the codec
  (`src/prnreset/core/canon_crack.py`). It works **offline**, on the
  cancellation that makes the problem tractable: if the reply is a constant
  plaintext hidden under a key that depends on the keyword, the plaintext
  cancels out between two sessions, and the *relative* key of every
  position can be computed without knowing it. A family of candidate key
  schedules is then tested against that table, and the ones that hold are
  reported by name.

When no candidate holds, the analysis still publishes the relative key
table: it is the raw material a human needs to recognise the schedule.

## (k) Open points

* **Which register holds the absorber counter?** `0x8c` is the candidate;
  its codec is not cracked. Until it is, no value can be read.
  The toolchain to crack it is shipped (`canon-dataset`, `canon-analyse`);
  what is missing is a printer to collect the data.
* **The model-to-series mapping.** The catalogue only knows series. The
  mapping of a specific model to its series is documented upstream for the
  G6020 (→ G6000 series) and is the only one this project asserts. Every
  other mapping has to be established from a source before it is added.
* **The service PID of every model.** Two sets are known; the others have
  to be measured, by enumerating before and after the button sequence.
* **The blocked-service-mode case.** The only documented remedy is replacing
  the EEPROM chip. Whether the block can be lifted another way is open.
* **The older cipher methods.** 40 of the 43 series use the method 3, whose
  transform is implemented. The MG5100 and the MG5200 series use the method
  1, and the MG5500 series uses the method 2 below the firmware `0x2030`
  (the method 3 above it): those need a different transform, which is not
  reverse engineered. The cipher refuses them rather than guessing.

  The firmware ranges of the catalogue are **hexadecimal** four-digit
  numbers — the `<information>` table spells them out (`0000 - 9000`,
  `1020 - 9000`) — and they are imported as such.
* **Hardware validation.** The transport, the cipher and the readback codec
  are validated against published captures, not against a printer.

## See also

* `resources/db/canon.json` — the generated database: the procedures, the
  capabilities, the command prefixes and the cipher tables.
* `tools/build_canon_db.py` — the generator, and the guard that fails the
  build when the upstream procedure no longer contains the phrases the
  transcription was made from.
* `src/prnreset/core/canon_cipher.py` — the obfuscation of the commands.
* `src/prnreset/core/canon_codec.py` — the obfuscation of the readback
  registers.
* `src/prnreset/core/canon_dataset.py` — the collection of the readback
  sessions.
* `src/prnreset/core/canon_crack.py` — the offline analysis of the counter
  codec.
* `src/prnreset/core/canon_usb.py` — the vendor control transfers.
* `src/prnreset/core/canon_session.py` — the session, and the refusal to
  write.
* `docs/research/epson-counter-decoding.md` — the same discipline applied to
  Epson, where the counter *is* readable.
* `NOTICE.md` — the attribution of both upstream works.
