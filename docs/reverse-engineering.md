# Reverse engineering a printer maintenance protocol

This document describes how to find the offset of a counter and how to capture
the exchange with a vendor tool.

**Scope.** Everything here applies to a printer you own or are authorised to
maintain. Capturing traffic from a vendor tool running on your own machine and
on your own printer is ordinary interoperability work. Reimplementing a
protocol you reverse engineered is a different matter from circumventing an
access control such as a service password: the project asks you to mark
clearly which is which.

---

## 1. Capture the USB exchange

### Option A — USBPcap (works without touching the vendor tool)

1. Install [USBPcap](https://www.usb.org/software/usbcap) and Wireshark.
2. Plug the printer in, let the vendor tool see it.
3. Start a capture on the printer's USB interface.
4. Reproduce the action in the vendor tool (read the counter, then reset it).
5. Stop the capture and export the relevant frames.

Look for bulk transfers on the endpoint the tool uses (usually an
interrupt or bulk OUT endpoint on the vendor-specific interface).

### Option B — replay with our own tool

Once you know the byte sequence, reproduce it with:

```powershell
prnreset capture --transport usb --target 04b8:0106 --command payload.bin
```

`prnreset capture` writes a JSON file with the request and the response in
hexadecimal, which is what you paste into a manifest or an issue.

### Option C — reverse the vendor tool

The vendor tools (Epson Adjustment Program, Canon Service Tool) are Windows
executables that speak the protocol. Static analysis of the binary is often
faster than sniffing, because the command structure is plain data in the
executable.

Useful tools: **Ghidra** (free), **IDA**, **Binary Ninja**, and **x64dbg**
for dynamic tracing.

What to look for:

| Target | Typical indicator |
|---|---|
| The command buffer | A large `memset`/`memcpy` into a stack buffer, or a `sprintf` with a format string like `"%c%c%c%c%02X"` |
| The command id | A constant near the buffer, e.g. `0x1F` for a read, `0x20` for a write |
| The payload length | A `len` field, often at offset 2 or 4 of the packet |
| The checksum | An XOR or CRC loop right before the write call |
| The USB write | A call to `WriteFile` / `WritePipe` / the WinUSB equivalent |

For a managed-code tool (a .NET or Java service tool), a decompiler is enough:
look for the byte-array initialisation.

In this workspace, the **REA** reverse-engineering agent can drive this work:
it can locate the command buffers and the constant tables in a binary and
report the call graph around them.

### Dynamic tracing with x64dbg

1. Set a breakpoint on `WriteFile` (or the WinUSB `WinUsb_WritePipe` wrapper).
2. Run the vendor tool and trigger the action.
3. When the breakpoint hits, dump the buffer and its length.

This gives you the exact bytes for one specific action, which is often enough
to identify the command structure.

---

## 2. Find the counter offset

### Method A — differential dump (best)

1. Reset a counter to a known value (for example 0) with the vendor tool.
2. Dump the storage.
3. Print a few pages so the counter moves.
4. Dump again.
5. Diff the two dumps: every byte that changed is a candidate.

```powershell
prnreset backups --compare before.prnbak after.prnbak
```

For a waste-ink counter that increments by 1 per page, a single page changes
exactly one 4-byte field. That field is your offset.

### Method B — search for the value

If the counter is near a round number (18000, 19000, 20000), search the dump
for that value in both endiannesses:

```powershell
prnreset tools\search_value.py dump.bin 19000
```

```python
import struct

data = open("dump.bin", "rb").read()
for value in (19000,):
    for pattern, name in (
        (struct.pack("<I", value), "uint32_le"),
        (struct.pack(">I", value), "uint32_be"),
        (struct.pack("<H", value), "uint16_le"),
        (struct.pack(">H", value), "uint16_be"),
    ):
        offset = data.find(pattern)
        while offset >= 0:
            print(f"0x{offset:04X} {name} {value}")
            offset = data.find(pattern, offset + 1)
```

### Method C — increment and observe

Print exactly one page and compare. This removes the ambiguity of method B,
where the same byte pattern can appear in unrelated fields.

---

## 3. Confirm the write direction

Do not assume that writing zero to the counter offset is the whole protocol.
Many manufacturers:

- use a **checksum** over the block and refuse a write if it does not match,
- use a **checksummed command** rather than a raw block write,
- store the counter in **two mirrored places** and require both to be updated,
- re-derive the counter from other fields on the next boot.

The reliable way to find out is to capture what the vendor tool actually sends.

---

## 4. Documenting the capture

A capture file looks like this:

```json
{
  "captured_at": "2026-12-03T14:22:10",
  "kind": "usb",
  "target": "04b8:0106",
  "sent": "1f1000...",
  "sent_bytes": 256,
  "received": "...",
  "received_bytes": 512,
  "received_ascii": "..."
}
```

Attach it to the pull request together with:

- the printer model and firmware,
- the action you performed (read counter / reset counter),
- the interpretation of each field.

Never include the serial number or any other unique identifier in a public
issue. The project's audit helper can redact it:

```powershell
prnreset tools\redact.py capture.json
```

---

## 5. What is out of scope

- Bypassing a service password or a firmware signature check.
- Anything involving a printer you do not own and are not authorised to test.
- Defeating a copy-protection scheme that has no repair purpose.

The project ships with a `verified: false` flag precisely so that the
difference between "documented by the community" and "invented by me" stays
visible to the person running the tool.
