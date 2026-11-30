"""Strict scenario validation and exact virtual playback bounds."""

from pathlib import Path

import pytest

from reflight.scenario import load_scenario, prepare_flight_tables
from reflight.schema import ConfigError


def scenario(tmp_path: Path, body: str):
    path = tmp_path / "scenario.yaml"
    path.write_text(body, encoding="utf-8")
    return load_scenario(path)


def test_sources_and_instance_mapping(tmp_path):
    (tmp_path / "long.csv").write_text('t,"acc,x",y,z\n12000000000,0,1,2\n12000000000.027,4,5,6\n')
    (tmp_path / "short.csv").write_text("time,pressure\n12,100000\n12.015,101000\n")
    config = scenario(tmp_path, """
simulation: {duration_s: .06}
sources:
  long: {csv_path: long.csv, time_column: t}
  short: {csv_path: short.csv, time_column: time}
  unused: {csv_path: missing.csv, time_column: t}
sensors:
  sysbus.spi.mux.imu1:
    source: long
    columns: {accel_x: "acc,x", accel_y: y, accel_z: z}
  sysbus.spi.mux.imu2:
    source: long
    columns: {accel_x: y, accel_y: "acc,x", accel_z: z}
  sysbus.i2c.baro:
    source: short
    columns: {pressure: pressure}
""")
    tables, end, reason = prepare_flight_tables(config, tmp_path)
    assert set(tables) == {"long", "short"}
    assert end == 15_000_000 and reason == "csv_end"
    assert tables["long"].path.read_text() == "0,0.0,1.0,2.0\n27000000,4.0,5.0,6.0\n"


@pytest.mark.parametrize("bad", [
    "simulation: {duration_s: -1}",
    "simulation: {duration_s: .nan}",
    "simulation: {}",
    "simulation: {duration_s: 1, duration_s: 2}",
    "simulation: {duration_s: 1}\nsensors: {bad: {}}",
    "simulation: {duration_s: 1}\noutputs: {telemetry: {peripheral: sysbus.uart, file: renode.log}}",
])
def test_invalid_scenario(tmp_path, bad):
    with pytest.raises(ConfigError):
        scenario(tmp_path, bad)


def test_precision_and_duration_tie(tmp_path):
    (tmp_path / "data.csv").write_text("t,x\n0,0\n0.000000015,1\n")
    config = scenario(tmp_path, """
simulation: {duration_s: 0.000000015}
sources:
  data: {csv_path: data.csv, time_column: t}
sensors:
  sysbus.i2c.baro:
    source: data
    columns: {pressure: x}
""")
    assert prepare_flight_tables(config, tmp_path)[1:] == (15, "duration")
    (tmp_path / "data.csv").write_text("t,x\n0,0\n0.0000000009,1\n")
    with pytest.raises(ConfigError, match="strictly increase"):
        prepare_flight_tables(config, tmp_path)
