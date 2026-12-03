# Adding a printer model

A model is a YAML manifest. No Python is required unless the brand needs a
protocol that the generic transports cannot express.

## 1. Find the identity

Plug the printer in and run:

```powershell
prnreset detect
prnreset doctor
```

Note the `VID:PID`. Over the network, `prnreset detect --network 192.168.1.0/24`
gives the PJL identity string.

## 2. Copy an existing manifest

```powershell
Copy-Item src\prnreset\resources\manifests\epson\et-2750.yaml `
          src\prnreset\resources\manifests\<brand>\<model>.yaml
```

The file name convention is `<brand>\<model-slug>.yaml`. The `id` field must be
`<brand>.<model-slug>`.

## 3. Fill in the identity block

```yaml
id: epson.et-2750
brand: epson
model: "ET-2750"
display_name: "Epson EcoTank ET-2750"
aliases:
  - "et2750"
usb:
  vid: "0x04B8"
  pids:
    - "0x0106"
  interface: 0
```

`aliases` feed the fuzzy lookup, so `prnreset show et2750` finds the model.

## 4. Describe the service mode

This is the part users actually need. Write one entry per physical action,
in order, in **both** languages.

```yaml
service_mode:
  required: true
  steps:
    - fr: "Éteignez l'imprimante."
    - en: "Turn the printer off."
    - fr: "Maintenez « Alimentation » et appuyez sur « Arrêt » pendant 5 secondes."
    - en: "Hold « Power » and press « Stop » for 5 seconds."
  detect:
    fr: "La LED alimentation clignote orange."
    en: "The power LED blinks orange."
```

Guidance for good instructions:

- One physical action per step.
- Always mention **how long** to hold a button.
- Always mention **what to look for** afterwards (LED colour, screen message).
- Write for someone who has never opened this printer.

## 5. Declare the counters

```yaml
counters:
  - id: waste_ink_pages
    label:
      fr: "Pages depuis le remplacement du tampon"
      en: "Pages since pad replacement"
    kind: eeprom
    offset: 280
    encoding: uint32_be
    threshold: 19000
    writable: true
    write_offset: 280
    write_value: 0
```

### Counter kinds

| kind | How it is read | Notes |
|---|---|---|
| `eeprom` | from a raw storage dump | Needs `offset` + `encoding` |
| `flash` | from a raw storage dump | Same, for flash-backed models |
| `pjl` | `@PJL INFO ...` over USB or TCP | Needs `pjl_command` |
| `snmp` | SNMP GET | Needs `oid`; uses the `Printer MIB` for lasers |
| `http` | embedded web interface | Needs `url` + `regex`, `json_path` or `parser` |
| `custom` | brand-specific driver code | Needs a driver module |

### Reading a web page that is not a flat document

Some vendor interfaces describe their state in a structured page: the
Lexmark supply page, for instance, lists the consumables in three
different tables and labels them in the language of the printer. A regular
expression cannot keep the association between a part and its value.

For those pages, name the parser and say what to read:

```yaml
  - id: maintenance_kit
    label:
      fr: "Kit de maintenance — durée de vie restante (%)"
      en: "Maintenance kit — life remaining (%)"
    kind: http
    url: "/cgi-bin/dynamic/printer/SuppliesStatus.html"
    parser: lexmark-supplies
    selector: maintenance_kit
    field: life_percent
```

* `parser` names the extraction strategy implemented by the brand driver;
* `selector` chooses the item in the parsed document (the canonical part
  key);
* `field` chooses the value to report (`life_percent`, `pages_remaining`,
  `status`, `serial`, `capacity`, `kind`).

The manifest says **what** to read; the driver says **how**. A new parser
is a small piece of code in `core/<brand>.py`, and it is worth writing one
rather than pushing a fragile regex into a YAML file.

### Encodings

Always specify `encoding` explicitly. Guessing endianness is the number one
source of "the tool wrote garbage" reports.

`uint8`, `uint16_le`, `uint16_be`, `uint32_le`, `uint32_be`, `int32_le`, `ascii`.

### Thresholds

`threshold` is the value at which the manufacturer considers the part
consumed. The UI highlights the counter when it approaches it.

## 6. Explain the vendor control mode

```yaml
protocol:
  pjl: true
  read_strategy: eeprom_dump
  write_strategy: eeprom_patch
  eeprom_access: "Commande propriétaire Epson, à capturer avec l'outil de service."
  notes:
    fr: "L'offset varie selon le firmware : vérifiez avant d'écrire."
    en: "The offset varies by firmware: verify before writing."
```

This text is displayed verbatim in the procedure page. Use it to warn about
known traps.

## 7. Set the verification flag

```yaml
verified: false
```

Leave it `false` until **someone other than the author** confirms it works on
their own hardware. The GUI and the CLI both show the difference, and the
safety policy refuses unverified recipes unless the user explicitly opts in.

## 8. Test it

```powershell
prnreset show et-2750
prnreset read --device usb:04b8:0106 --model epson.et-2750
```

Add a test in `tests/test_manifest.py` if the model exposes anything unusual.

## 9. Open the pull request

Include:

- the manifest file,
- a capture file produced by `prnreset capture` if you implemented a raw
  protocol,
- the printer model and firmware version you tested on,
- whether the physical part was actually replaced.

## Offsets: how to find them

See [reverse-engineering.md](reverse-engineering.md).

## Epson: the YAML manifest is not always needed

Epson has more than one thousand models, and the maintenance parameters of
each of them — the EEPROM read key, the write key, the cells of the counters
and the values that reset them — live in a **database**, not in the YAML
manifests:

- `src/prnreset/resources/db/epson.json` — the primary database, merged and
  cross-validated upstream;
- `src/prnreset/resources/db/epson-ezreset.json` — the parameters imported
  from the `ez-reset` device catalogue.

Both are loaded and merged at runtime, so **a model that is in the database
already works**: `prnreset show l3150` resolves it, and the interface
generates a manifest for it on the fly. The YAML manifest is only needed to
describe what the database cannot: the physical procedure, the labels, the
warnings, the thresholds.

So, for an Epson model:

| Situation | What to do |
|---|---|
| The model is in the database | Nothing. It already works, with generic labels. |
| The model is in the database but the procedure is unclear | Write the YAML manifest to document it. |
| The model is in neither database | Add its parameters to the catalogue, then regenerate the database with `tools/build_ezreset_db.py`. |
| You verified the parameters on your own printer | Correct the database, and say so in the pull request: the two catalogues are compared by `tools/build_ezreset_db.py --verify`. |

The decoding conventions — the order of the cells, the big-endian assembly,
the full scale, and the `<filter>` element that no upstream implementation
applies — are written down in
[research/epson-counter-decoding.md](research/epson-counter-decoding.md).

## Canon: the procedure comes from a database too

Canon works the other way round. The thing a repairer needs first is not a
counter address but the **service-mode entry procedure**, and the upstream
device catalogue already documents it for every Canon family. It lives in
`src/prnreset/resources/db/canon.json`:

- `procedures` — the ordered physical steps of each family, in French and in
  English, with the warnings of the manufacturer and the upstream wording
  they were transcribed from;
- `functions` — the vendor operations (the selector and the clear of each
  waste-ink row);
- `models` — the series, the procedure that applies to them, and the vendor
  capabilities (firmware range, cipher method, supported rows).

So a Canon series **already works**: `prnreset show g6020` resolves the G6000
series and shows its procedure, and the interface generates a manifest for it
on the fly.

### Adding a series

The catalogue only knows *series*. To map a specific model to its series,
establish the mapping from a source and add it to `MODEL_ALIASES` in
`tools/build_canon_db.py`, then regenerate:

```console
$ python tools/build_canon_db.py --source path/to/ez-reset/devices.xml
```

### Changing a procedure

The upstream procedures are prose. They are transcribed by hand into the
`PROCEDURES` table of `tools/build_canon_db.py`, and each transcription
declares the phrases that must still be found in the upstream English text
(`expect`). When the upstream catalogue changes a procedure, the build **fails**
and the transcription is revisited:

```
$ python tools/build_canon_db.py --source path/to/ez-reset/devices.xml
ValueError: CANON-SR5: the upstream procedure no longer contains the phrase ...
```

That guard is the whole point: the machine data is imported, and the human
layer is checked against it.

### Why there is no write path

Canon's maintenance protocol is obfuscated, and the register that holds the
absorber counter has not been identified in a portable way — the counter
cannot be read back after a write. This project's safety model requires a
verified read-back after every write, so the Canon driver declares
`supports_write = False` and the generated manifests mark the counter as not
readable and not writable.

Implementing the write path means implementing the vendor control transfers,
the session handshake, the cipher and **the read codec of the counter
register**. The first three are done; the fourth is the open point.

### The read-only probe

The transport, the cipher and the readback codec of the descriptor register
are implemented, and a probe drives them:

```console
$ prnreset canon-probe --model g6020
```

The printer has to be in **service mode** first — follow the procedure of
the series. The probe then opens a session, reads the live keyword, reads
the `0x84` descriptor register and checks it against the value it is known
to have. It writes nothing: the only frame it sends that changes anything
is the session open, which does not touch the maintenance counters.

The cipher method comes from the catalogue, through the series:

| Method | Transform | Series |
|---|---|---|
| 1 | functor-2 | MG5100, MG5200 |
| 2 | functor-2 | MG5500 below firmware `0x2030` |
| 3 | functor-3 | the other 40 series |

Only the **functor-3** transform is implemented: the older ones are not
reverse engineered, and the cipher refuses them rather than guessing.

The firmware ranges of the catalogue are four-digit **hexadecimal** numbers
(the `<information>` table spells them out), and they decide which method
applies.

### Collecting the data the counter codec needs

The absorber counter lives in the register `0x8c`, and its reply is
encrypted with the per-session keyword. The codec has not been cracked: the
upstream project ruled out a per-byte keyword XOR, addition and
multiplication, a GF(2)-linear key schedule, and an LCG or GF(256)
keystream — but the dataset it used to reach those conclusions was never
published.

The dataset is the missing piece, and a printer is the only thing that can
produce it:

```console
$ prnreset canon-dataset --count 40 --output captures/canon-codec.json
$ prnreset canon-analyse captures/canon-codec.json --table
```

The collection is **read-only**: the only frame that leaves the host is the
session open, which touches the printer's session state and not its
maintenance counters. Each session is checked against the known `0x84`
codec, so a row that comes from a half-open session is flagged rather than
silently poisoning the analysis.

The analysis is **offline** and exploits the one property that makes the
problem tractable: if the reply is a constant plaintext hidden under a key
that depends on the keyword, the plaintext cancels out when two sessions
are compared. The *relative* key of every position can then be computed
without knowing it, and a family of candidate key schedules is tested
against that table.

The dataset format is the upstream's, so a dataset collected here can be
analysed with the upstream script, and the other way round.

### If you want a Canon model described by hand

Write a YAML manifest in `src/prnreset/resources/manifests/canon/`, as for any
other brand — it takes precedence over the generated one. It is the right
place for the labels, the warnings and the details the database cannot know:
the service-mode USB PID of that model, the threshold of the counter, the
absorber rows it actually supports.
