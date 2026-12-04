# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Command line interface.

The CLI is not a toy: it is the scripting interface for the project and the
easiest way to contribute a protocol capture (see ``prnreset capture``).

Commands
--------
``models``     list the supported printer models
``show``       print the full manifest of a model
``detect``     list printers on USB and, optionally, on the network
``read``       read the counters of a connected printer
``backup``     capture a backup of the maintenance storage
``reset``      reset one or more counters (dry-run by default)
``backups``    list and compare saved backups
``capture``    record a raw USB/TCP exchange to help build a manifest
``canon-probe`` open a Canon maintenance session and read what can be read
``canon-dataset`` collect the read-only sessions the counter analysis needs
``canon-analyse`` analyse a collected dataset and try to crack the codec
``doctor``     diagnose the environment (USB backend, drivers, permissions)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from rich.console import Console
from rich.table import Table

from prnreset.core import i18n
from prnreset.core.audit import AuditLog
from prnreset.core.backup import Backup, BackupError, default_backup_name, diff_payloads
from prnreset.core.discovery import (
    discover_http,
    discover_network,
    discover_snmp,
    discover_usb,
    discover_usbprint,
)
from prnreset.core.driver import get_driver
from prnreset.core.manifest import ManifestError, build_registry
from prnreset.core.models import CounterKind
from prnreset.core.paths import backups_dir
from prnreset.core.safety import RiskLevel, SafetyError, SafetyPolicy
from prnreset.core.session import PrinterSession, build_transport
from prnreset.core.transport import TransportError
from prnreset.version import __version__

console = Console()

__all__ = ["build_parser", "main"]


# --------------------------------------------------------------------- setup


def _policy(args: argparse.Namespace) -> SafetyPolicy:
    policy = SafetyPolicy(audit=AuditLog())
    if getattr(args, "live", False):
        # Arming happens only after a device is known; the CLI arms it right
        # before the write, for the exact device in question.
        policy.require_backup = True
    if getattr(args, "allow_unverified", False):
        policy.allow_unverified_recipes = True
    return policy


def _confirm(title: str, body: str, risk: RiskLevel) -> bool:
    console.print()
    console.rule(f"[bold red]{title}")
    console.print(body)
    console.print(f"[bold]Risk level:[/bold] {risk.name}")
    try:
        answer = input(
            f"{i18n.t('cli.confirm')} [{i18n.t('cli.yes')}/{i18n.t('cli.no')}] > "
        ).strip()
    except EOFError:
        return False
    return answer.lower() in ("y", "yes", "o", "oui")


def _registry():
    registry = build_registry()
    for path, message in registry.report.errors:
        console.print(f"[yellow]manifest error[/yellow] {path}: {message}")
    return registry


# ------------------------------------------------------------------ commands


def cmd_models(args: argparse.Namespace) -> int:
    if args.database:
        return _cmd_database_models(args)

    registry = _registry()
    table = Table(title="Supported models")
    table.add_column("ID")
    table.add_column("Brand")
    table.add_column("Model")
    table.add_column("Counters", justify="right")
    table.add_column("Status")

    for manifest in registry.all():
        status = "[green]verified[/green]" if manifest.verified else "[yellow]unverified[/yellow]"
        table.add_row(
            manifest.id,
            manifest.brand,
            manifest.display_name,
            str(len(manifest.counters)),
            status,
        )
    console.print(table)
    console.print(f"[dim]{len(registry.manifests)} model(s) loaded[/dim]")
    return 0


def _cmd_database_models(args: argparse.Namespace) -> int:
    """List the models of the maintenance databases."""
    query = (args.search or "").strip()
    brand = (args.brand or "all").lower()

    shown = 0

    if brand in ("all", "epson"):
        from prnreset.core.epson_db import database

        db = database()
        profiles = db.search(query) if query else [db.get(name) for name in db.names]
        profiles = [profile for profile in profiles if profile is not None]
        shown += len(profiles)

        table = Table(title=f"Epson maintenance database — {len(profiles)} model(s)")
        table.add_column("Model")
        table.add_column("Counters")
        table.add_column("Read key")
        table.add_column("Source")
        for profile in profiles:
            table.add_row(
                profile.name,
                ", ".join(counter.id for counter in profile.counters) or "-",
                profile.read_key.hex(),
                profile.source,
            )
        console.print(table)

    if brand in ("all", "canon"):
        from prnreset.core.canon_db import database as canon_database

        canon_db = canon_database()
        canon_profiles = (
            canon_db.search(query) if query else [canon_db.get(name) for name in canon_db.names]
        )
        canon_profiles = [profile for profile in canon_profiles if profile is not None]
        shown += len(canon_profiles)

        table = Table(title=f"Canon service-mode database — {len(canon_profiles)} model(s)")
        table.add_column("Series")
        table.add_column("Procedure")
        table.add_column("Taps")
        table.add_column("Vendor support")
        for canon_profile in canon_profiles:
            procedure = canon_db.procedure(canon_profile.procedure)
            taps = procedure.taps if procedure is not None else "-"
            table.add_row(
                canon_profile.name,
                canon_profile.procedure,
                str(taps),
                ", ".join(canon_profile.support) or "-",
            )
        console.print(table)

    if shown == 0:
        console.print(f"[yellow]no model matches {query!r}[/yellow]")
        return 1
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    registry = _registry()
    manifest = registry.resolve(args.model)
    if manifest is None:
        console.print(f"[red]no model matches {args.model!r}[/red]")
        return 1
    if args.json:
        console.print_json(json.dumps(manifest.model_dump(mode="json"), ensure_ascii=False))
        return 0

    console.print(f"[bold]{manifest.display_name}[/bold]  ({manifest.id})")
    console.print(f"Brand: {manifest.brand}")
    console.print(
        f"USB:   {manifest.usb.vid + ' ' + ', '.join(manifest.usb.pids) if manifest.usb else 'n/a'}"
    )
    console.print(f"Status: {'verified' if manifest.verified else 'unverified'}")
    console.print()

    if manifest.service_mode.steps:
        console.rule("Service mode")
        for step in manifest.service_mode.steps:
            text = step.get(i18n.current_language()) or step.get("en", "")
            console.print(f"  • {text}")

    console.rule("Counters")
    table = Table()
    table.add_column("ID")
    table.add_column("Label")
    table.add_column("Kind")
    table.add_column("Offset")
    table.add_column("Writable")
    for counter in manifest.counters:
        table.add_row(
            counter.id,
            manifest.localized(counter.label, i18n.current_language()),
            counter.kind.value,
            "n/a" if counter.offset is None else f"0x{counter.offset:X}",
            "yes" if counter.writable else "no",
        )
    console.print(table)
    return 0


def cmd_detect(args: argparse.Namespace) -> int:
    devices = discover_usb()
    if args.usbprint:
        devices.extend(discover_usbprint())
    if args.network:
        hosts = [h.strip() for h in args.network.split(",") if h.strip()]
        devices.extend(discover_network(hosts))
    if args.snmp:
        hosts = [h.strip() for h in args.snmp.split(",") if h.strip()]
        devices.extend(discover_snmp(hosts))
    if getattr(args, "http", None):
        hosts = [h.strip() for h in args.http.split(",") if h.strip()]
        devices.extend(discover_http(hosts))

    if not devices:
        console.print("[yellow]no printer found[/yellow]")
        return 1

    table = Table(title="Detected printers")
    table.add_column("Kind")
    table.add_column("Identifier")
    table.add_column("Description")
    table.add_column("Manufacturer")
    table.add_column("Serial")
    for device in devices:
        table.add_row(
            device.kind,
            device.identifier,
            device.description,
            device.manufacturer,
            device.serial,
        )
    console.print(table)
    return 0


def _open_session(args: argparse.Namespace) -> PrinterSession | None:
    """Open a session from ``--device`` (``kind:identifier``) or ``--host``."""
    registry = _registry()

    if getattr(args, "host", None):
        return _open_network_session(args, registry)

    raw = getattr(args, "device", None)
    if not raw:
        console.print("[red]pass --device (kind:identifier) or --host (SNMP)[/red]")
        return None

    kind, _, identifier = raw.partition(":")
    if not identifier:
        console.print("[red]invalid --device, expected kind:identifier[/red]")
        return None

    from prnreset.core.discovery import DiscoveredDevice

    device = DiscoveredDevice(
        kind=kind,
        identifier=identifier,
        description=identifier,
    )

    manifest = None
    for candidate in registry.all():
        if kind == "usb" and candidate.usb:
            vid_text, _, pid_text = identifier.partition(":")
            if candidate.usb.vid.lower() == vid_text.lower() and (
                not candidate.usb.pids or pid_text.lower() in candidate.usb.pids
            ):
                manifest = candidate
                break
    if manifest is None and args.model:
        manifest = registry.resolve(args.model)
    if manifest is None:
        console.print("[red]no manifest for this device; pass --model[/red]")
        return None

    try:
        transport = build_transport(device, manifest)
        session = PrinterSession(
            device=device,
            manifest=manifest,
            driver=get_driver(manifest),
            transport=transport,
            policy=_policy(args),
        )
        session.connect()
    except (TransportError, ManifestError) as exc:
        console.print(f"[red]{exc}[/red]")
        return None
    return session


def _manifest_lane(manifest) -> str:
    """Which network lane a manifest wants to be read through.

    The manifest knows where its counters live: a page of the embedded web
    server, an SNMP OID or a PJL command.
    """
    kinds = {counter.kind for counter in manifest.counters}
    if CounterKind.HTTP in kinds:
        return "http"
    if CounterKind.SNMP in kinds:
        return "snmp"
    if manifest.brand.lower() == "epson":
        # The EPSON-CTRL frame is only spoken over SNMP (encoded into an
        # OID) or over USB (IEEE 1284.4). Raw TCP does not carry it.
        return "snmp"
    return "tcp"


def _open_network_session(args: argparse.Namespace, registry) -> PrinterSession | None:
    """Open a session on a printer reachable over the network.

    Three lanes are tried, in the order the manufacturers make them
    available: PJL over TCP/9100 (the identity channel of most network
    printers), the Epson vendor channel over SNMP, and the embedded web
    server. When the model is known, the manifest picks the lane.
    """
    from prnreset.core.discovery import (
        DiscoveredDevice,
        probe_host,
        probe_http_host,
        probe_snmp_host,
    )

    host = args.host
    port = args.port or 161
    community = args.community or "public"
    protocol = getattr(args, "protocol", "auto") or "auto"

    manifest = registry.resolve(args.model) if args.model else None
    device: DiscoveredDevice | None = None

    if manifest is None:
        if protocol in ("auto", "tcp"):
            probed = probe_host(host)
            if probed is not None:
                manifest = registry.resolve(probed.product or probed.description)
                device = probed

        if manifest is None and protocol in ("auto", "snmp"):
            probed = probe_snmp_host(host, community=community, port=port)
            if probed is not None:
                manifest = registry.resolve(probed.product)
                device = probed

        if manifest is None and protocol in ("auto", "http"):
            probed = probe_http_host(host)
            if probed is not None:
                manifest = registry.resolve(probed.product)
                device = probed

        if manifest is None:
            console.print(
                f"[red]no printer answered on {host}[/red]\n"
                "Check that the printer is on the network, and try another "
                "channel with --protocol (tcp, snmp or http)."
            )
            return None

    if device is None:
        lane = protocol if protocol != "auto" else _manifest_lane(manifest)
        if lane == "http":
            base = f"http://{host}"
            device = DiscoveredDevice(
                kind="http",
                identifier=base,
                description=manifest.display_name,
                manufacturer=manifest.brand.capitalize(),
                product=manifest.model,
                extra={"host": host, "base_url": base},
            )
        elif lane == "snmp":
            device = DiscoveredDevice(
                kind="snmp",
                identifier=f"{host}:{port}",
                description=manifest.display_name,
                manufacturer=manifest.brand.capitalize(),
                product=manifest.model,
                extra={"host": host, "port": port, "community": community},
            )
        else:
            pjl_port = manifest.network.pjl_port
            device = DiscoveredDevice(
                kind="tcp",
                identifier=f"{host}:{pjl_port}",
                description=manifest.display_name,
                manufacturer=manifest.brand.capitalize(),
                product=manifest.model,
                extra={"host": host},
            )

    try:
        transport = build_transport(device, manifest)
        session = PrinterSession(
            device=device,
            manifest=manifest,
            driver=get_driver(manifest),
            transport=transport,
            policy=_policy(args),
        )
        session.connect()
    except (TransportError, ManifestError) as exc:
        console.print(f"[red]{exc}[/red]")
        return None
    return session


def cmd_read(args: argparse.Namespace) -> int:
    session = _open_session(args)
    if session is None:
        return 1
    try:
        readings = session.refresh_counters()
    finally:
        session.close()

    table = Table(title=f"Counters — {session.manifest.display_name}")
    table.add_column("ID")
    table.add_column("Value", justify="right")
    table.add_column("Threshold", justify="right")
    table.add_column("State")
    for reading in readings:
        counter = session.manifest.counter(reading.counter_id)
        threshold = "-" if counter is None or counter.threshold is None else str(counter.threshold)
        state = f"[red]{reading.error}[/red]" if reading.error else "[green]ok[/green]"
        table.add_row(reading.counter_id, str(reading.value), threshold, state)
    console.print(table)
    return 0


def cmd_backup(args: argparse.Namespace) -> int:
    session = _open_session(args)
    if session is None:
        return 1
    try:
        backup = session.take_backup(tool_version=__version__)
        path = backups_dir() / default_backup_name(session.manifest.id, session.device.device_key)
        backup.write(path)
    except TransportError as exc:
        console.print(f"[red]{exc}[/red]")
        return 1
    finally:
        session.close()

    console.print(f"[green]backup saved[/green] {path}")
    console.print(f"sha256: {backup.header.payload_sha256}")
    return 0


def cmd_reset(args: argparse.Namespace) -> int:
    session = _open_session(args)
    if session is None:
        return 1

    policy = session.policy
    policy.confirmation = _confirm
    if args.live:
        policy.arm(session.device.device_key)
        console.print(f"[bold red]LIVE MODE[/bold red] for {session.device.device_key}")
    else:
        console.print("[yellow]DRY-RUN MODE[/yellow] — nothing will be written")

    try:
        if session.backup is None:
            try:
                session.take_backup(tool_version=__version__)
                console.print("[dim]backup taken before the operation[/dim]")
            except TransportError as exc:
                console.print(f"[red]backup failed: {exc}[/red]")
                return 1

        for counter_id in args.counter:
            try:
                outcome = session.write_counter(
                    counter_id,
                    physical_part_replaced=args.physical_replaced,
                    on_leased_or_shared_device=args.leased,
                    owner_consent=args.owner_consent,
                )
            except SafetyError as exc:
                console.print(f"[red]refused: {exc}[/red]")
                continue
            except TransportError as exc:
                console.print(f"[red]{counter_id}: {exc}[/red]")
                continue

            if outcome.dry_run:
                console.print(
                    f"[yellow]dry-run[/yellow] {counter_id}: "
                    f"{outcome.previous_value} → {outcome.new_value}"
                )
            elif outcome.applied:
                mark = "[green]ok[/green]" if outcome.verified else "[yellow]unverified[/yellow]"
                console.print(
                    f"{mark} {counter_id}: {outcome.previous_value} → {outcome.new_value}"
                )
            else:
                console.print(f"[red]{counter_id}: {outcome.message}[/red]")
    finally:
        session.close()
    return 0


def cmd_backups(args: argparse.Namespace) -> int:
    directory = backups_dir()
    files = sorted(directory.glob("*.prnbak"))
    if not files:
        console.print("[yellow]no backup found[/yellow]")
        return 0

    if args.compare:
        if len(args.compare) != 2:
            console.print("[red]--compare takes exactly two files[/red]")
            return 1
        try:
            first = Backup.read(Path(args.compare[0]))
            second = Backup.read(Path(args.compare[1]))
        except BackupError as exc:
            console.print(f"[red]{exc}[/red]")
            return 1
        report = diff_payloads(first.payload, second.payload)
        console.print(f"{report.changed_count} byte(s) differ — {report.summary()}")
        for diff in report.changed[:100]:
            console.print(f"  0x{diff.offset:04X}: {diff.before:02X} → {diff.after:02X}")
        return 0

    table = Table(title="Backups")
    table.add_column("File")
    table.add_column("Model")
    table.add_column("Date")
    table.add_column("Size", justify="right")
    for path in files:
        try:
            backup = Backup.read(path)
        except BackupError:
            continue
        table.add_row(
            path.name,
            backup.header.display_name,
            backup.header.created_iso,
            str(len(backup.payload)),
        )
    console.print(table)
    return 0


def cmd_capture(args: argparse.Namespace) -> int:
    """Record the raw exchange with a printer to help build a manifest."""
    from prnreset.core.captures import capture_exchange

    try:
        result = capture_exchange(
            kind=args.transport_kind,
            identifier=args.target,
            payload=Path(args.command).read_bytes() if args.command else None,
            duration=args.duration,
        )
    except (TransportError, OSError) as exc:
        console.print(f"[red]{exc}[/red]")
        return 1

    console.print(f"[green]capture saved[/green] {result.path}")
    console.print(f"[dim]{result.summary}[/dim]")
    return 0


def cmd_canon_probe(args: argparse.Namespace) -> int:
    """Open a Canon maintenance session and read what can be read.

    The probe is read-only: it opens a session, reads the live keyword,
    reads the device descriptor register and checks it against the value
    it is known to have. It proves the transport works end to end.
    """
    from prnreset.core.canon_cipher import CanonCipher
    from prnreset.core.canon_db import database
    from prnreset.core.canon_session import CanonSession
    from prnreset.core.usbprint import UsbPrintTransport

    db = database()

    method_number = 3
    series = ""
    profile = None
    if args.model:
        profile = db.resolve(args.model)
        if profile is None:
            console.print(f"[red]no Canon series matches {args.model!r}[/red]")
            return 1
        series = profile.name
        if profile.method is not None:
            method_number = profile.method

    method = db.method(method_number)
    if method is None:
        console.print(f"[red]the catalogue carries no method {method_number}[/red]")
        return 1
    if not method.is_encryption_3:
        console.print(
            f"[red]the {series or 'selected series'} uses the functor-{method.functor} "
            "transform, which is not reverse engineered: only the functor-3 "
            "transform is implemented.[/red]"
        )
        return 1
    if profile is not None and len(profile.methods()) > 1:
        console.print(
            f"[yellow]the {series} has several cipher methods "
            f"({', '.join(str(m) for m in profile.methods())}), depending on the "
            f"firmware; the method {method_number} is used[/yellow]"
        )

    console.print(
        "[yellow]the printer must be in service mode[/yellow] — follow the "
        "procedure of the procedure page before running this"
    )

    transport = UsbPrintTransport(path=args.interface, timeout=args.timeout)
    try:
        transport.open()
    except TransportError as exc:
        console.print(f"[red]{exc}[/red]")
        return 1

    session = CanonSession(transport, CanonCipher(method))
    try:
        probe = session.probe(length=args.length)
    except TransportError as exc:
        console.print(f"[red]{exc}[/red]")
        return 1
    finally:
        transport.close()

    table = Table(title="Canon maintenance session — read-only probe")
    table.add_column("Step")
    table.add_column("Result")
    table.add_row("session keyword", probe.keyword.hex(" "))
    table.add_row("bound keyword", probe.bound_keyword.hex(" "))
    table.add_row("firmware version", probe.version.hex(" ") if probe.version else "-")
    if probe.descriptor is not None:
        mark = (
            "matches the known value"
            if probe.descriptor.matches_known
            else "DIFFERENT from the known value"
        )
        table.add_row(
            "descriptor 0x84",
            f"{probe.descriptor.decoded.hex(' ')} ({mark})",
        )
    table.add_row(
        "counter 0x8c (raw, not decoded)",
        probe.counter_raw.hex(" ") if probe.counter_raw else "-",
    )
    console.print(table)
    console.print("[dim]read-only: no maintenance counter was written[/dim]")
    return 0


def cmd_canon_dataset(args: argparse.Namespace) -> int:
    """Collect the read-only sessions the counter analysis needs.

    Every session is read-only: the session is opened, the keyword is
    read, and the two status registers are read. No maintenance counter
    is written.
    """
    from prnreset.core.canon_cipher import CanonCipher
    from prnreset.core.canon_dataset import collect_dataset, write_dataset
    from prnreset.core.canon_db import database
    from prnreset.core.canon_session import CanonSession
    from prnreset.core.usbprint import UsbPrintTransport

    db = database()

    method_number = 3
    series = ""
    if args.model:
        profile = db.resolve(args.model)
        if profile is None:
            console.print(f"[red]no Canon series matches {args.model!r}[/red]")
            return 1
        series = profile.name
        if profile.method is not None:
            method_number = profile.method

    method = db.method(method_number)
    if method is None:
        console.print(f"[red]the catalogue carries no method {method_number}[/red]")
        return 1
    if not method.is_encryption_3:
        console.print(
            f"[red]the {series or 'selected series'} uses the functor-{method.functor} "
            "transform, which is not reverse engineered: only the functor-3 "
            "transform is implemented.[/red]"
        )
        return 1

    console.print(
        "[yellow]the printer must be in service mode[/yellow] — follow the "
        "procedure of the procedure page before running this"
    )

    transport = UsbPrintTransport(path=args.interface, timeout=args.timeout)
    try:
        transport.open()
    except TransportError as exc:
        console.print(f"[red]{exc}[/red]")
        return 1

    session = CanonSession(transport, CanonCipher(method))
    try:
        with console.status(f"collecting {args.count} read-only sessions…"):
            rows = collect_dataset(
                session,
                args.count,
                length=args.length,
                pause=args.pause,
            )
    except TransportError as exc:
        console.print(f"[red]{exc}[/red]")
        return 1
    finally:
        transport.close()

    write_dataset(args.output, rows)

    good = sum(1 for row in rows if row.descriptor_ok)
    table = Table(title="Canon readback dataset")
    table.add_column("Sessions")
    table.add_column("Value", justify="right")
    table.add_row("collected", str(len(rows)))
    table.add_row("passing the 0x84 oracle", f"{good}/{len(rows)}")
    table.add_row("written to", str(args.output))
    console.print(table)

    if good < len(rows):
        console.print(
            "[yellow]some sessions failed the descriptor oracle: the printer was "
            "not really in service mode, or the connection dropped. The failing "
            "rows are kept but flagged.[/yellow]"
        )
    console.print(
        "[dim]read-only: no maintenance counter was written. Analyse the dataset "
        f"with: prnreset canon-analyse {args.output}[/dim]"
    )
    return 0


def cmd_canon_analyse(args: argparse.Namespace) -> int:
    """Analyse a dataset and try to crack the counter codec.

    The analysis is offline: it reads a dataset of sessions and never
    touches a printer.
    """
    from prnreset.core.canon_crack import analyse_counter
    from prnreset.core.canon_dataset import read_dataset
    from prnreset.core.canon_db import database

    if not args.dataset.exists():
        console.print(
            f"[red]no dataset at {args.dataset}[/red] — collect one with prnreset canon-dataset"
        )
        return 1

    try:
        rows = read_dataset(args.dataset)
    except (OSError, ValueError, KeyError) as exc:
        console.print(f"[red]the dataset could not be read: {exc}[/red]")
        return 1

    method = None
    if args.model:
        profile = database().resolve(args.model)
        if profile is None:
            console.print(f"[red]no Canon series matches {args.model!r}[/red]")
            return 1
        method = database().method(profile.method)

    report = analyse_counter(rows, method)

    table = Table(title="Canon counter codec — analysis")
    table.add_column("Step")
    table.add_column("Result")
    table.add_row("sessions", str(report.rows))
    table.add_row("passing the 0x84 oracle", f"{report.good_rows}/{report.rows}")
    table.add_row(
        "descriptor codec",
        "consistent" if report.descriptor_consistent else "INCONSISTENT",
    )
    table.add_row(
        "positions understood",
        f"{sum(1 for p in report.positions if p.explained)}/{len(report.positions)}",
    )
    if report.vector_formulas:
        table.add_row("whole-vector candidates", ", ".join(report.vector_formulas))
    if report.plaintext is not None:
        table.add_row("plaintext", report.plaintext.hex(" "))
        table.add_row("counter value", str(report.counter_value))
    console.print(table)
    console.print(report.verdict)

    if args.table:
        detail = Table(title="Relative key, position by position")
        detail.add_column("Position")
        detail.add_column("Constant")
        detail.add_column("Explained by")
        for finding in report.positions:
            detail.add_row(
                str(finding.position),
                "yes" if finding.constant else "no",
                finding.formula or "-",
            )
        console.print(detail)

    return 0 if report.cracked else 2


def cmd_doctor(args: argparse.Namespace) -> int:
    console.rule("Environment")
    console.print(f"Platform:  {sys.platform}")
    console.print(f"Python:    {sys.version.split()[0]}")

    try:
        import usb.backend.libusb1 as libusb1

        backend = libusb1.get_backend()
        console.print(f"libusb1:   {'ok' if backend else 'not available'}")
    except Exception as exc:
        console.print(f"libusb1:   [red]unavailable ({exc})[/red]")
        console.print(
            "           Install the libusb filter driver or Zadig for raw USB access.",
            style="dim",
        )

    console.rule("USB devices")
    devices = discover_usb()
    if not devices:
        console.print("[yellow]no USB printer detected[/yellow]")
    else:
        table = Table()
        table.add_column("VID:PID")
        table.add_column("Product")
        table.add_column("Manufacturer")
        for device in devices:
            table.add_row(device.identifier, device.product, device.manufacturer)
        console.print(table)

    console.rule("Manifests")
    registry = _registry()
    console.print(f"loaded: {len(registry.manifests)}")
    for path, message in registry.report.errors:
        console.print(f"[yellow]{path}: {message}[/yellow]")
    return 0


# -------------------------------------------------------------------- parser


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="prnreset",
        description="Unified maintenance counter service for printers.",
    )
    parser.add_argument("--version", action="version", version=f"prnreset {__version__}")
    parser.add_argument(
        "--lang",
        default=None,
        choices=i18n.available_languages(),
        help="interface language",
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_models = sub.add_parser("models", help="list supported models")
    p_models.add_argument(
        "--database",
        action="store_true",
        help="list the models of the maintenance databases instead",
    )
    p_models.add_argument("--search", help="filter the database models by name")
    p_models.add_argument(
        "--brand",
        choices=("all", "epson", "canon"),
        default="all",
        help="which maintenance database to list (default: all)",
    )
    p_models.set_defaults(func=cmd_models)

    p_show = sub.add_parser("show", help="show a model manifest")
    p_show.add_argument("model", help="model id, name or alias")
    p_show.add_argument("--json", action="store_true", help="output raw JSON")
    p_show.set_defaults(func=cmd_show)

    p_detect = sub.add_parser("detect", help="list printers")
    p_detect.add_argument("--network", help="comma-separated hosts or CIDR ranges (TCP)")
    p_detect.add_argument("--snmp", help="comma-separated hosts or CIDR ranges (SNMP)")
    p_detect.add_argument(
        "--http",
        help="comma-separated hosts or CIDR ranges (embedded web server)",
    )
    p_detect.add_argument(
        "--usbprint",
        action="store_true",
        help="list the Windows USB printer interfaces",
    )
    p_detect.set_defaults(func=cmd_detect)

    p_read = sub.add_parser("read", help="read counters")
    p_read.add_argument("--device", help="kind:identifier, e.g. usb:04b8:0106")
    p_read.add_argument("--host", help="printer address reachable over the network")
    p_read.add_argument("--port", type=int, help="SNMP port (default 161)")
    p_read.add_argument("--community", help="SNMP community string (default public)")
    p_read.add_argument(
        "--protocol",
        choices=("auto", "tcp", "snmp", "http"),
        default="auto",
        help="network channel to use (default: the one the model asks for)",
    )
    p_read.add_argument("--model", help="model id when auto-detection fails")
    p_read.set_defaults(func=cmd_read)

    p_backup = sub.add_parser("backup", help="capture a backup")
    p_backup.add_argument("--device")
    p_backup.add_argument("--host")
    p_backup.add_argument("--port", type=int)
    p_backup.add_argument("--community")
    p_backup.add_argument("--protocol", choices=("auto", "tcp", "snmp", "http"), default="auto")
    p_backup.add_argument("--model")
    p_backup.set_defaults(func=cmd_backup)

    p_reset = sub.add_parser("reset", help="reset counters")
    p_reset.add_argument("counter", nargs="+", help="counter id(s)")
    p_reset.add_argument("--device")
    p_reset.add_argument("--host")
    p_reset.add_argument("--port", type=int)
    p_reset.add_argument("--community")
    p_reset.add_argument("--protocol", choices=("auto", "tcp", "snmp", "http"), default="auto")
    p_reset.add_argument("--model")
    p_reset.add_argument(
        "--live",
        action="store_true",
        help="actually write (otherwise dry-run)",
    )
    p_reset.add_argument(
        "--physical-replaced",
        action="store_true",
        help="confirm the pad/box/kit was physically replaced",
    )
    p_reset.add_argument(
        "--leased",
        action="store_true",
        help="the device is leased or billed by page count",
    )
    p_reset.add_argument(
        "--owner-consent",
        action="store_true",
        help="with --leased: you own the device, or its owner agreed to the reset",
    )
    p_reset.add_argument(
        "--allow-unverified",
        action="store_true",
        help="allow a recipe that is not verified by the community",
    )
    p_reset.set_defaults(func=cmd_reset)

    p_backups = sub.add_parser("backups", help="list or compare backups")
    p_backups.add_argument("--compare", nargs=2, help="two backup files to compare")
    p_backups.set_defaults(func=cmd_backups)

    p_capture = sub.add_parser("capture", help="record a raw exchange")
    p_capture.add_argument(
        "--transport",
        dest="transport_kind",
        choices=("usb", "tcp"),
        default="usb",
        help="transport to capture on",
    )
    p_capture.add_argument("--target", required=True, help="usb:VID:PID or host:port")
    p_capture.add_argument("--command", help="file containing the bytes to send")
    p_capture.add_argument("--duration", type=float, default=3.0)
    p_capture.set_defaults(func=cmd_capture)

    p_probe = sub.add_parser(
        "canon-probe",
        help="open a Canon maintenance session and read what can be read",
    )
    p_probe.add_argument(
        "--model",
        help="the Canon series, to pick the cipher method (for instance g6020)",
    )
    p_probe.add_argument(
        "--interface",
        help="path of the USB printer interface (default: the first one)",
    )
    p_probe.add_argument(
        "--length",
        type=int,
        default=64,
        help="length of the replies to read (default 64)",
    )
    p_probe.add_argument(
        "--timeout",
        type=float,
        default=3.0,
        help="timeout of the USB transfers, in seconds",
    )
    p_probe.set_defaults(func=cmd_canon_probe)

    p_dataset = sub.add_parser(
        "canon-dataset",
        help="collect the read-only sessions the Canon counter analysis needs",
    )
    p_dataset.add_argument(
        "--count",
        type=int,
        default=40,
        help="number of read-only sessions to run (default 40)",
    )
    p_dataset.add_argument(
        "--output",
        type=Path,
        default=Path("captures") / "canon-codec.json",
        help="where to write the dataset (default captures/canon-codec.json)",
    )
    p_dataset.add_argument(
        "--model",
        help="the Canon series, to pick the cipher method (for instance g6020)",
    )
    p_dataset.add_argument(
        "--interface",
        help="path of the USB printer interface (default: the first one)",
    )
    p_dataset.add_argument(
        "--length",
        type=int,
        default=64,
        help="length of the replies to read (default 64)",
    )
    p_dataset.add_argument(
        "--timeout",
        type=float,
        default=3.0,
        help="timeout of the USB transfers, in seconds",
    )
    p_dataset.add_argument(
        "--pause",
        type=float,
        default=0.05,
        help="pause between two sessions, in seconds (default 0.05)",
    )
    p_dataset.set_defaults(func=cmd_canon_dataset)

    p_analyse = sub.add_parser(
        "canon-analyse",
        help="analyse a collected Canon dataset and try to crack the counter codec",
    )
    p_analyse.add_argument(
        "dataset",
        nargs="?",
        type=Path,
        default=Path("captures") / "canon-codec.json",
        help="the dataset to analyse (default captures/canon-codec.json)",
    )
    p_analyse.add_argument(
        "--model",
        help="the Canon series the dataset comes from (for the cipher tables)",
    )
    p_analyse.add_argument(
        "--table",
        action="store_true",
        help="print the relative key table, position by position",
    )
    p_analyse.set_defaults(func=cmd_canon_analyse)

    p_doctor = sub.add_parser("doctor", help="diagnose the environment")
    p_doctor.set_defaults(func=cmd_doctor)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.lang:
        i18n.set_language(args.lang)
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        console.print("\n[yellow]interrupted[/yellow]")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
