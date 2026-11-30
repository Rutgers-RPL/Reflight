"""Read scenario settings and validate flight data before starting Renode."""

import csv
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
import math
from pathlib import Path

from .outputs.packets import PacketDefinition, decoded_filename, load_packet_definition
from .schema import ConfigError, _mapping, _string, input_file, output_name, peripheral, read_yaml

NANOSECONDS = 1_000_000_000
MAX_TICKS = (1 << 63) - 1


@dataclass(frozen=True)
class Source:
    path: Path
    time_column: str


@dataclass(frozen=True)
class Sensor:
    source: str | None
    columns: dict[str, str]
    bias: dict[str, float]
    noise: dict[str, float]


@dataclass(frozen=True)
class Telemetry:
    peripheral: str
    file: str
    packet: PacketDefinition | None


@dataclass(frozen=True)
class Flash:
    image: Path | None
    export: str | None


@dataclass(frozen=True)
class Scenario:
    duration_ns: int | None
    random_seed: int
    sources: dict[str, Source]
    sensors: dict[str, Sensor]
    directory: Path
    telemetry: Telemetry | None
    gpio: dict[str, str]
    flash: dict[str, Flash]


@dataclass(frozen=True)
class FlightTable:
    path: Path
    columns: dict[str, int]
    end_ns: int


def _number(value, where: str) -> float:
    if type(value) in (int, float):
        try:
            if math.isfinite(value):
                return float(value)
        except OverflowError:
            pass
    raise ConfigError(f"{where} must be a finite number")


def _duration(value) -> int:
    where = "simulation.duration_s"
    _number(value, where)
    ticks = int(Fraction(str(value)) * NANOSECONDS)
    if not 0 < ticks <= MAX_TICKS:
        raise ConfigError(f"{where} must fit in positive virtual nanoseconds")
    return ticks


def _resolve(directory: Path, value, where: str) -> Path:
    return (directory / _string(value, where)).resolve()


def load_scenario(path: Path) -> Scenario:
    path = path.resolve()
    root = _mapping(read_yaml(path), "scenario", ("simulation",),
                    ("simulation", "sources", "sensors", "outputs", "flash"))
    sim = _mapping(root["simulation"], "simulation", (), ("duration_s", "random_seed"))
    duration = _duration(sim["duration_s"]) if "duration_s" in sim else None
    seed = sim.get("random_seed", 0)
    if type(seed) is not int or not 0 <= seed <= 2**31 - 1:
        raise ConfigError("simulation.random_seed must be a nonnegative 32-bit signed integer")

    sources = {}
    for name, value in _mapping(root.get("sources", {}), "sources").items():
        where = f"sources.{_string(name, 'source name')}"
        item = _mapping(value, where, ("csv_path", "time_column"), ("csv_path", "time_column"))
        sources[name] = Source(_resolve(path.parent, item["csv_path"], f"{where}.csv_path"),
                               _string(item["time_column"], f"{where}.time_column"))

    sensors = {}
    for name, value in _mapping(root.get("sensors", {}), "sensors").items():
        where = f"sensors.{peripheral(name, 'sensor')}"
        item = _mapping(value, where, (), ("source", "columns", "bias", "noise"))
        source = _string(item["source"], f"{where}.source") if "source" in item else None
        if source is not None and source not in sources:
            raise ConfigError(f"{where}: unknown source {source!r}")
        columns = {key: _string(header, f"{where}.columns.{key}") for key, header in
                   _mapping(item.get("columns", {}), f"{where}.columns").items()}
        if bool(source) != bool(columns):
            raise ConfigError(f"{where}: source and nonempty columns must be supplied together")
        adjustments = []
        for setting in ("bias", "noise"):
            values = _mapping(item.get(setting, {}), f"{where}.{setting}")
            adjustments.append({key: _number(number, f"{where}.{setting}.{key}")
                                for key, number in values.items()})
        bias, noise = adjustments
        if any(value < 0 for value in noise.values()):
            raise ConfigError(f"{where}.noise must be nonnegative")
        sensors[name] = Sensor(source, columns, bias, noise)

    if duration is None and not any(sensor.source for sensor in sensors.values()):
        raise ConfigError("simulation.duration_s is required when no sensor uses a CSV")

    outputs = _mapping(root.get("outputs", {}), "outputs", (), ("directory", "telemetry", "gpio"))
    directory = (_resolve(path.parent, outputs["directory"], "outputs.directory")
                 if "directory" in outputs else Path("reflight-output").resolve())
    telemetry = None
    names = ["renode.log"]
    if "telemetry" in outputs:
        item = _mapping(outputs["telemetry"], "outputs.telemetry", ("peripheral",),
                        ("peripheral", "file", "packet_definition"))
        name = peripheral(item["peripheral"], "outputs.telemetry.peripheral")
        filename = output_name(item.get("file", "telemetry.bin"), "outputs.telemetry.file")
        packet = (load_packet_definition(_resolve(path.parent, item["packet_definition"],
                                                  "outputs.telemetry.packet_definition"))
                  if "packet_definition" in item else None)
        telemetry = Telemetry(name, filename, packet)
        names.append(filename)
        if packet:
            names.append(decoded_filename(filename))

    gpio = {}
    for label, name in _mapping(outputs.get("gpio", {}), "outputs.gpio").items():
        gpio[_string(label, "GPIO label")] = peripheral(name, f"outputs.gpio.{label}")
    if gpio:
        names.append("gpio_events.csv")

    flash = {}
    for name, value in _mapping(root.get("flash", {}), "flash").items():
        where = f"flash.{peripheral(name, 'flash peripheral')}"
        item = _mapping(value, where, (), ("image", "export"))
        if not item:
            raise ConfigError(f"{where} requires image or export")
        image = (input_file(_resolve(path.parent, item["image"], where), where)
                 if "image" in item else None)
        if image is not None and image.stat().st_size != 128 * 1024**2:
            raise ConfigError(f"{where}.image must contain exactly 128 MiB of main-array data")
        export = output_name(item["export"], f"{where}.export") if "export" in item else None
        if export is not None:
            names.append(export)
        flash[name] = Flash(image, export)
    if len({name.casefold() for name in names}) != len(names):
        raise ConfigError("output filenames must be unique")
    return Scenario(duration, seed, sources, sensors, directory, telemetry, gpio, flash)


def _write_table(source: Source, headers: list[str], destination: Path) -> int:
    first = None
    previous = -1
    try:
        with source.path.open(encoding="utf-8-sig", newline="") as stream, \
                destination.open("w", encoding="ascii", newline="") as output:
            rows = csv.reader(stream, strict=True)
            writer = csv.writer(output, lineterminator="\n")
            fields = next(rows, [])
            if not fields or any(not field.strip() for field in fields) or len(set(fields)) != len(fields):
                raise ConfigError(f"{source.path}: CSV headers must be nonempty and unique")
            missing = set([source.time_column, *headers]) - set(fields)
            if missing:
                raise ConfigError(f"{source.path}: missing CSV columns {', '.join(sorted(missing))}")
            time_index = fields.index(source.time_column)
            indices = [fields.index(header) for header in headers]
            for row in rows:
                where = f"{source.path}: row {rows.line_num}"
                if len(row) != len(fields):
                    raise ConfigError(f"{where}: expected {len(fields)} columns, got {len(row)}")
                try:
                    time = Decimal(row[time_index])
                    if not time.is_finite():
                        raise ValueError()
                    time = Fraction(time)
                    values = [float(row[index]) for index in indices]
                    if any(not math.isfinite(value) for value in values):
                        raise ValueError()
                except (ArithmeticError, ValueError) as exc:
                    raise ConfigError(f"{where}: expected finite numeric time and measurements") from exc
                if first is None:
                    first = time
                elapsed = (time - first) * NANOSECONDS
                ticks = elapsed.numerator // elapsed.denominator
                if ticks <= previous or ticks > MAX_TICKS:
                    raise ConfigError(f"{where}: timestamps must strictly increase within virtual nanosecond range")
                writer.writerow((ticks, *values))
                previous = ticks
    except (OSError, UnicodeError, csv.Error) as exc:
        raise ConfigError(f"cannot read CSV {source.path}: {exc}") from exc
    if first is None:
        raise ConfigError(f"{source.path}: CSV has no data rows")
    return previous


def prepare_flight_tables(scenario: Scenario, scratch: Path) -> tuple[dict[str, FlightTable], int, str]:
    active: dict[str, set[str]] = {}
    for sensor in scenario.sensors.values():
        if sensor.source is not None:
            active.setdefault(sensor.source, set()).update(sensor.columns.values())
    tables = {}
    limits = []
    if scenario.duration_ns is not None:
        limits.append((scenario.duration_ns, "duration"))
    for name, fields in sorted(active.items()):
        headers = sorted(fields)
        path = scratch / f"flight-{len(tables)}.csv"
        end = _write_table(scenario.sources[name], headers, path)
        tables[name] = FlightTable(path, {header: index for index, header in enumerate(headers)}, end)
        limits.append((end, "csv_end"))
    end_ns, reason = min(limits, key=lambda limit: limit[0])
    return tables, end_ns, reason
