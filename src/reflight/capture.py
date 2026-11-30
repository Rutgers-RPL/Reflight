"""Turn native capture data and virtual timestamps into user-facing CSVs."""

import csv
from pathlib import Path

from .outputs.packets import PacketDecoder, PacketDefinition, decoded_filename


def _time_s(ticks: int) -> str:
    seconds, nanoseconds = divmod(ticks, 1_000_000_000)
    return f"{seconds}.{nanoseconds:09d}"


def _bytes(stream):
    while chunk := stream.read(65536):
        yield from chunk


def write_decoded(raw_path: Path, timestamps: Path, definition: PacketDefinition) -> None:
    decoder = PacketDecoder(definition)
    decoded_path = raw_path.with_name(decoded_filename(raw_path.name))
    with raw_path.open("rb") as raw, timestamps.open(encoding="ascii") as times, \
            decoded_path.open("w", encoding="utf-8", newline="") as output:
        writer = csv.writer(output, lineterminator="\n")
        writer.writerow(("time_s", *definition.fields))
        for value, line in zip(_bytes(raw), times, strict=True):
            for packet in decoder.feed(bytes((value,))):
                writer.writerow((_time_s(int(line)), *packet.values))


def write_gpio(events: Path, destination: Path, labels: tuple[str, ...]) -> None:
    with events.open(encoding="ascii", newline="") as source, \
            destination.open("w", encoding="utf-8", newline="") as output:
        writer = csv.writer(output, lineterminator="\n")
        writer.writerow(("sequence", "time_s", "signal", "level"))
        for sequence, (ticks, index, level) in enumerate(csv.reader(source), start=1):
            writer.writerow((sequence, _time_s(int(ticks)), labels[int(index)], level))
