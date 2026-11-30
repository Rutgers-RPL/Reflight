"""Incremental framing, supported primitive types, and capture timestamp handling."""
import struct

import pytest
import yaml

from reflight.capture import write_decoded
from reflight.outputs.packets import PacketDecoder, load_packet_definition
from reflight.schema import ConfigError

def packet_file(tmp_path, raw=None):
    path = tmp_path / 'packet.yaml'
    path.write_text(yaml.safe_dump(raw if raw is not None else {
        'sync': [165, 90], 'byte_order': 'little',
        'fields': [{'name': 'value', 'type': 'int16'}]}))
    return path


def test_split_multiple_bad_sync_truncated_and_sync_in_payload(tmp_path):
    decoder = PacketDecoder(load_packet_definition(packet_file(tmp_path)))
    assert decoder.feed(b'noise\xa5', .1) == []
    assert decoder.feed(b'\x01\xa5', .2) == []  # bad sync, then new partial sync
    assert decoder.feed(b'\x5a\x34', .3) == []
    result = decoder.feed(b'\x12\xa5\x5a\xfe\xff\xa5', .4)
    assert [p.values for p in result] == [(0x1234,), (-2,)]
    assert [p.time_s for p in result] == [.4, .4]
    assert decoder.feed(b'\x5a\x01', .5) == []  # truncated payload remains incomplete
    decoder = PacketDecoder(load_packet_definition(packet_file(tmp_path)))
    assert decoder.feed(b'\xa5\x5a\xa5\x5a')[0].values == (0x5aa5,)
    decoder.feed(b'x' * 10000)
    assert len(decoder.buffer) <= 1


@pytest.mark.parametrize('byte_order, prefix', [('little', '<'), ('big', '>')])
def test_all_primitive_types(tmp_path, byte_order, prefix):
    types = ['int8', 'uint8', 'int16', 'uint16', 'int32', 'uint32', 'float32']
    fields = [{'name': f'v{i}', 'type': t} for i, t in enumerate(types)]
    path = packet_file(tmp_path, {'sync': [0x7e], 'byte_order': byte_order, 'fields': fields})
    decoder = PacketDecoder(load_packet_definition(path))
    values = (-3, 250, -2000, 60000, -2000000000, 4000000000, 1.25)
    assert decoder.feed(b'junk' + b'\x7e' + struct.pack(prefix + 'bBhHiIf', *values))[0].values == values
    assert decoder.feed(b'no sync') == []
    assert decoder.buffer == b''


@pytest.mark.parametrize('mutate, message', [
    (lambda r: r.pop('sync'), 'missing'),
    (lambda r: r.update(sync=[]), 'nonempty list'),
    (lambda r: r.update(sync=[256]), 'bytes'),
    (lambda r: r.update(sync=[True]), 'bytes'),
    (lambda r: r.update(sync='a55a'), 'bytes'),
    (lambda r: r.update(byte_order='native'), 'byte_order'),
    (lambda r: r.update(fields=[]), 'ordered list'),
    (lambda r: r.update(fields={}), 'ordered list'),
    (lambda r: r['fields'][0].update(type='float64'), 'unsupported'),
    (lambda r: r['fields'][0].update(type=[]), 'nonempty string'),
    (lambda r: r['fields'][0].update(name='time_s'), 'unique'),
    (lambda r: r['fields'][0].update(name='has spaces'), 'unique'),
    (lambda r: r['fields'].append(r['fields'][0].copy()), 'unique'),
    (lambda r: r.update(checksum='crc'), 'unknown'),
])
def test_invalid_definitions(tmp_path, mutate, message):
    path = packet_file(tmp_path)
    raw = yaml.safe_load(path.read_text())
    mutate(raw)
    path.write_text(yaml.safe_dump(raw))
    with pytest.raises(ConfigError, match=message):
        load_packet_definition(path)


def test_output_uses_final_byte_time_and_rejects_missing_timestamps(tmp_path):
    raw = tmp_path / "telemetry.bin"
    times = tmp_path / "timestamps.csv"
    raw.write_bytes(b"noise\xa5\x5a\xfe\xff\xa5\x5a\x01")
    times.write_text("".join(f"{index * 10_000_000}\n" for index in range(12)))
    definition = load_packet_definition(packet_file(tmp_path))
    write_decoded(raw, times, definition)
    assert (tmp_path / "telemetry.decoded.csv").read_text() == "time_s,value\n0.080000000,-2\n"
    times.write_text("0\n")
    with pytest.raises(ValueError, match="zip"):
        write_decoded(raw, times, definition)
