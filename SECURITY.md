# Security policy

## Reporting a vulnerability

If you find a way to make the tool write to a printer without a backup,
without the confirmation, or to the wrong device, **do not open a public
issue**. Use GitHub's private vulnerability reporting, or email the
maintainer.

Please include:

- the steps to reproduce,
- what the expected behaviour is,
- the version or commit.

You will get an acknowledgement within a week and a fix or a mitigation plan
within a month.

## Scope

In scope:

- bypassing the backup requirement,
- bypassing the physical-replacement confirmation,
- writing to a device other than the confirmed one,
- making the tool write to a device outside the user's scope,
- losing a backup or corrupting a dump,
- leaking personal data contained in a dump or in the audit log.

Out of scope:

- the tool being used on a printer the user does not own (that is a legal
  question, not a vulnerability),
- incorrect offsets in a community-contributed manifest (please open a normal
  issue),
- physical damage caused by ignoring the warnings.
