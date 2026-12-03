# Epson waste counters: how the value is decoded

This note records how the maintenance counters of an Epson inkjet are read,
and why this project reads them the way it does. It exists because two
independent catalogues describe the same printers, and because one element of
the upstream format — the `<filter>` — is documented but never applied. A
decision that is not written down is a decision that gets reinvented, badly,
by the next contributor.

## The channel: SNMP, and the version field that was wrong

Epson exposes the `EPSON-CTRL` command frame over the network by encoding it
into a dotted OID: each byte of the frame becomes one arc of the OID,
appended to the vendor base `1.3.6.1.4.1.1248.1.2.2.44.1.1.2.1`. A plain
SNMP GET then performs the request and returns the answer as an
OctetString. This is the channel that works **without any service mode,
without any driver change and without any physical button**.

The printers of the XP/ET families speak **SNMPv1 only**: a v2c GET gets no
answer at all.

Which brings up the bug that was hiding in this project's own client. The
`version` field of an SNMP *message* is `0` for SNMPv1 and `1` for SNMPv2c,
while the `version` argument of the client is `1` for v1 and `2` for v2c.
The client was writing the argument straight into the message, so:

* `version=1` (meant: SNMPv1) put a `1` on the wire — that is, **v2c**;
* `version=2` (meant: SNMPv2c) put a `2` on the wire — an **invalid**
  version, which every agent ignores.

The result was that neither mode worked, and the fallback
"try v2c, then v1" of `EpsonCtrlSnmpTransport` tried v2c twice. The fix is
one line — the message field is `version - 1` — and it is now covered by
`tests/test_snmp.py::test_the_version_field_is_the_wire_version`.

### What the fix changed

With the corrected client, the **XP-700** of the test bench answers:

```console
$ prnreset read --host 192.168.0.40
            Counters — Epson XP-700
┌──────────────────┬───────┬───────────┬───────┐
│ ID               │ Value │ Threshold │ State │
├──────────────────┼───────┼───────────┼───────┤
│ main_waste       │ 22.73 │       100 │ ok    │
│ borderless_waste │  0.07 │       100 │ ok    │
└──────────────────┴───────┴───────────┴───────┘
```

and the values are **identical** to the ones the reference implementation
prints for the same printer at the same moment:

```console
$ python reset_epson.py read --host 192.168.0.40
Auto-detected model: XP-700 (reported 'XP-700 Series')
Waste-ink counters for XP-700:
  main_waste            22.73 %
  borderless_waste       0.07 %
```

The profile is the same on both sides — same cells, same dividers
(`84.5` and `29.03`), same read and write keys — which confirms the
decoding conventions described below on real hardware rather than on paper.

> A correction worth keeping: an earlier version of the notes for the
> Lexmark said the CX510de "only answers SNMPv1". That conclusion came from
> the same bug: what was measured was the *client* talking v2c. The
> CX510de answers in v1 **and** in v2c. See
> `docs/research/lexmark-ews.md`.

## The two catalogues

| Project | Licence | Role |
|---|---|---|
| `MAkcanca/epson-waste-reset` (merging `Ircama/epson_print_conf` and `atufi/reinkpy`) | EUPL-1.2 | Primary database, 1 271 models. |
| `CiRIP/ez-reset` | AGPL-3.0 | Imported catalogue, 1 026 models. |

Both describe the same three things per model:

* the **EEPROM read key** — two bytes that open a read of a cell;
* the **EEPROM write key** — eight bytes that authorise a write;
* the **waste counters** — the cells they occupy, their full scale, and the
  values that reset them.

The two agree on the read key, the write key and the reset map for **every**
model they describe in common. They do not always cut the counters the same
way, and they do not always know the same full scale. The merge rules are
described in `src/prnreset/core/epson_db.py`; this note covers the decoding
itself.

## The cells of a counter

The upstream catalogue writes a counter as a list of cells:

```xml
<counter>
    <entry>0x30 0x31</entry>
    <entry>0x2F<filter>0x0F -1 254</filter></entry>
    <max>6346</max>
</counter>
```

Three things have to be extracted from it.

### The order of the cells

**Every `<entry>` is appended, in document order.** The reference generator of
`epson_print_conf` (`parse_devices.py`) does exactly that:

```python
if ncounter.tag == "entry":
    if "oids" in waste:
        waste["oids"] += text_to_bytes(ncounter.text)
    else:
        waste["oids"] = text_to_bytes(ncounter.text)
```

This matters: the ET-2750 counter is written `<entry>0x30 0x31</entry>` then
`<entry>0x2F</entry>`, and the resulting cell list is `[48, 49, 47]` — **not**
the numerical order `[47, 48, 49]`. The hand-written manifest
`resources/manifests/epson/et-2750.yaml` carries that list, and the driver
refuses to write when the manifest and the database disagree on it.

### The value of the counter

The cells are assembled by **reversing the list and reading it as a
big-endian integer**. Both upstream readers do the same thing:

```python
# epson_print_conf / epson-waste-reset
level_b10 = int("".join(reversed(level)), 16)
```

With the cell list `[48, 49, 47]`, the most significant byte is therefore the
one at address 47, and the least significant one the one at address 48. This
project implements it in `EpsonCounterProfile.decode`.

`ez-reset` assembles its counters the other way round — it uses the **first**
`<entry>` only and reads it little-endian. That is a different reading of the
same catalogue, and it is the reason this project follows the `epson_print_conf`
convention: it is the one that reproduces the *values* published by the
reference implementation for the models it covers (the ET-2750 main counter,
for instance, reads 109.13 % at full scale).

### The full scale

The `<max>` element gives the value the counter reaches when the pad is full.
It is divided by 100 so that the result is a percentage:

```python
waste["divider"] = int(ncounter.text) / 100
```

A counter without a `<max>` is reported as a raw count, not as a percentage.

## The `<filter>`: documented, never applied

Some counters share one cell with another counter. The `<filter>` element
describes how the shared cell is split:

```xml
<counter><entry>0x30 0x31</entry><entry>0x2F<filter>0x0F -1 254</filter></entry>…</counter>
<counter><entry>0x32 0x33</entry><entry>0x2F<filter>0xF0 -1 379</filter></entry>…</counter>
```

Both counters read the cell at `0x2F`, one with the mask `0x0F` and the other
with `0xF0`: the two counters own the two nibbles of that byte.

**No upstream implementation applies the filter.**

* `parse_devices.py` copies it into its output only when it is run with
  `--full`, and the generated configuration never reads it back.
* `epson_print_conf` reads the cells listed in `oids` and assembles them; it
  knows nothing about masks.
* `ez-reset` uses the first `<entry>` only, and ignores the rest of the
  counter, filter included.

This project therefore **does not apply the filter either**. The counter is
assembled from the whole cell, exactly as every upstream reader does. The
filter is imported as documentation (`EpsonCounterProfile.filter_note`) and is
never used to compute a value.

### Why not implement it

Implementing the filter would mean reading the same cell twice, once per
nibble, and assembling two different counters from two different halves of
one byte. Nothing upstream does that, and there is no reference value to
check the result against: no upstream project publishes the value it
*expects* for a given printer state. Guessing the encoding and presenting the
result as a percentage would be worse than following the convention every
implementation follows, especially since a wrong percentage sends the user to
buy a pad that does not need replacing.

The open question is therefore recorded rather than answered: **does the byte
at `0x2F` really hold two nibbles, or is the mask a remnant of an older
encoding?** Settling it needs a printer whose counters are known, which this
project does not have. Until then, the values shown are the ones the
reference implementations show.

## The completion step

Some families (the L12x, L32xx, L42xx and L5xx series) keep an overflow flag
next to the counters. Zeroing the counters is not enough: the printer keeps
reporting the pad as full. The catalogue describes the fix as a *close* step:

```xml
<close>
    <query>0x100 $byte</query>
    <var>$byte : $byte 0xFE &</var>
    <write>0x100 $byte</write>
</close>
```

which reads as: read the byte at `0x100`, clear every bit of the mask `0xFE`,
write it back. Only bit 0 is cleared — the other bits belong to another state
and must be preserved.

`epson_print_conf` implements it in `_commit_waste_reset`, and reads the cell
again after the counters have been written so that the mask is applied to the
*current* value. The write is verified by reading the cell back, because an
acknowledgement is not proof.

This project implements the same step (`EpsonDriver._apply_commit`), imports
the masks with the catalogue (140 models), and includes the cell in the
backup.

## Summary of the conventions

| Question | Answer | Reference |
|---|---|---|
| Which cells make up a counter? | Every `<entry>`, in document order | `parse_devices.py` |
| How is the value assembled? | Reversed list, big-endian | `epson_print_conf`, `epson-waste-reset` |
| How is the percentage computed? | `raw / (max / 100)`, rounded to two decimals | `epson_print_conf` |
| What does `<filter>` do? | Nothing: it is never applied upstream | — |
| What clears the overflow flag? | Read the cell, mask it, write it back, read it again | `epson_print_conf` |
| Which SNMP version do the inkjets speak? | v1 only (the v2c GET gets no answer) | measured on an XP-700 |
