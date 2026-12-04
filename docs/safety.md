# Safety model

This document explains what the tool protects against, and what it cannot
protect against.

## The two ways to ruin a printer

### 1. Resetting a counter without replacing the part

This is the most common and most destructive mistake. A waste-ink counter
exists to stop the printer when the absorber pad is saturated. Zeroing the
counter tells the printer it has a fresh pad. The printer keeps printing.
Ink eventually runs down the pad, past the waste tubes, onto the electronics.

The failure is silent at first and then catastrophic: the mainboard is often
not recoverable.

**The tool refuses this by default.** Writing a byte counter requires the
operator to confirm that the physical consumable was replaced. The check is
in `SafetyPolicy.check_write`, not in the UI, so the CLI is protected too.

### 2. Resetting a counter on someone else's printer

On a leased or page-billed device, the counter is a billing instrument.
Changing it can breach the maintenance contract and, depending on the
jurisdiction and the intent, amount to fraud.

The tool cannot detect this on its own, so it asks, explicitly, and records
the answer in the audit log.

## The guarantees

| Guarantee | Where it is enforced |
|---|---|
| Writes are simulated by default | `SafetyPolicy.dry_run` defaults to `True` |
| Arming is scoped to one device | `SafetyPolicy.arm(device_key)`, checked again by `SafetyPolicy.check_write` for every live write |
| A verified backup is mandatory | `SafetyPolicy.require_backup` |
| The backup must come from the printer being written | `WriteRequest.backup_matches_device`, checked by `SafetyPolicy.check_write` |
| A leased or shared printer needs the owner's consent | `WriteRequest.owner_consent`, asked each time by the GUI, `--owner-consent` in the CLI |
| Physical replacement must be confirmed | `SafetyPolicy.check_write` |
| Unverified recipes are refused | `SafetyPolicy.allow_unverified_recipes` |
| Every decision is logged | `SafetyPolicy.audit` -> `AuditLog` |
| A write is verified by read-back | `Driver.write_counter` re-reads the counter |
| A backup is checksummed | `Backup.verify()` (SHA-256) |

## The audit log

Located at `%LOCALAPPDATA%\prnreset\audit.jsonl` (Windows).

One JSON object per line, append-only. Each entry records the timestamp, the
action, the outcome, the device key, the manifest id and the details.

```
{"ts":1764772000.5,"action":"write_check","outcome":"approved","device":"usb:04b8:0106",
 "manifest":"epson.et-2750","details":{"counters":["waste_ink_pages"],"risk":"LOW",
 "dry_run":false,"verified_recipe":true,"physical_part_replaced":true}}
```

This file is evidence. If a printer misbehaves after a procedure, this is the
first thing to look at.

## The backup format

`.prnbak` files are self-describing:

```
"PRNRST01" | uint32 header length | UTF-8 JSON header | raw payload
```

The header records the manifest, the device key, the creation date, the
payload size and its SHA-256. A restore refuses to write a backup captured
from a different device.

Backups live in `%LOCALAPPDATA%\prnreset\backups\`.

**A dump can contain personal data**: serial numbers, MAC addresses, network
settings, sometimes activation keys. Do not attach a dump to a public issue
without sanitising it.

## What the tool does not do

- It does not prevent you from ignoring every warning.
- It cannot tell whether the part you replaced is the right one.
- It cannot repair a printer that has already been damaged.
- It does not make an unauthorised test lawful.

## Legal

Use the tool on equipment you own or are explicitly authorised to maintain.

In France, the relevant provisions are articles 323-1 to 323-7 of the Code
pénal (unauthorised access to an information system) and the data protection
rules of the RGPD and the CNIL. Circumventing a vendor's access controls can
fall under the same articles.

In the EU, Directive 2019/771 strengthens the right to repair, which is the
legitimate use case this project is built around: keeping a printer working
instead of throwing it away because a $15 pad reached a counter.

## Reporting a safety issue

If you find a way to make the tool write without a backup, without
confirmation, or to the wrong device, open a private security advisory
rather than a public issue. See `SECURITY.md`.
