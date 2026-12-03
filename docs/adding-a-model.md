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
| `http` | embedded web interface | Needs `url` + `regex` or `json_path` |
| `custom` | brand-specific driver code | Needs a driver module |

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
