"""Build STM32F411 fixtures and exercise the public CLI."""

import csv
from functools import cache
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples" / "flight"
FIXTURES = ROOT / "tests" / "fixtures"


@pytest.fixture(scope="session")
def renode():
    path = os.environ.get("REFLIGHT_RENODE") or shutil.which("renode")
    if path is None:
        pytest.skip("Renode 1.17.0 is needed for firmware integration tests")
    return Path(path).resolve()


@pytest.fixture(scope="session")
def compile_arm(tmp_path_factory):
    compiler = os.environ.get("ARM_NONE_EABI_GCC") or shutil.which("arm-none-eabi-gcc")
    if not compiler or not Path(compiler).is_file():
        pytest.skip("arm-none-eabi-gcc is needed for firmware integration tests")
    build = tmp_path_factory.mktemp("firmware")

    @cache
    def compile_source(source):
        elf = build / f"{source.stem}.elf"
        result = subprocess.run(
            [compiler, "-mcpu=cortex-m4", "-mthumb", "-ffreestanding", "-fno-builtin",
             "-Os", "-Wall", "-Wextra", "-Werror", "-nostdlib",
             "-T", str(EXAMPLE / "linker.ld"), str(source), "-o", str(elf)],
            capture_output=True, text=True, timeout=60,
        )
        assert result.returncode == 0, result.stderr
        return elf

    return compile_source


def invoke(tmp_path, renode, elf, board, scenario, output=None):
    output_args = ["--output-dir", str(output)] if output is not None else []
    return subprocess.run(
        [sys.executable, "-m", "reflight.cli", "run", "--firmware", str(elf),
         "--platform", str(board), "--config", str(scenario), *output_args,
         "--renode-path", str(renode)],
        cwd=tmp_path, capture_output=True, text=True, errors="replace", timeout=90,
    )


def require_success(result, output_root):
    assert result.returncode == 0, result.stderr
    destination = Path(result.stdout.strip().rsplit("Outputs in ", 1)[1])
    assert destination.parent == output_root.resolve()
    assert (destination / "renode.log").is_file()
    return destination


def write_scenario(path, duration, *, uart="sysbus.usart2", **settings):
    scenario = {"simulation": {"duration_s": duration}, **settings}
    if uart is not None:
        scenario.setdefault("outputs", {})["telemetry"] = {"peripheral": uart}
    path.write_text(yaml.safe_dump(scenario), encoding="utf-8")
    return path


def test_flight(renode, compile_arm, tmp_path):
    elf = tmp_path / "café flight's firmware.elf"
    shutil.copyfile(compile_arm(EXAMPLE / "main.c"), elf)
    output_root = tmp_path / "outputs"
    result = invoke(tmp_path, renode, elf, EXAMPLE / "board.repl", EXAMPLE / "scenario.yaml")
    output = require_success(result, output_root)
    assert "0.036 s (csv_end)" in result.stdout

    with (output / "telemetry.decoded.csv").open() as stream:
        packets = list(csv.DictReader(stream))
    counts = [int(row["accel_x_counts"]) for row in packets]
    assert counts[0] == 0
    assert 512 in counts and 1024 in counts
    assert counts[-1] == 1664
    assert len((output / "telemetry.bin").read_bytes()) == 5 * len(packets)
    interrupts = [int(row["data_ready_interrupts"]) for row in packets]
    assert interrupts[0] == 0 and interrupts[-1] >= 3
    assert all(0 < float(row["time_s"]) < .036 for row in packets)
    with (output / "gpio_events.csv").open() as stream:
        edges = list(csv.DictReader(stream))
    assert [(edge["signal"], edge["level"]) for edge in edges] == [("flight_state", "1")]
    assert .010 <= float(edges[0]["time_s"]) < .016

    result = invoke(tmp_path, renode, elf, EXAMPLE / "board.repl", EXAMPLE / "scenario.yaml")
    again = require_success(result, output_root)
    assert output != again
    assert set(output_root.iterdir()) == {output, again}
    for name in ("telemetry.bin", "telemetry.decoded.csv", "gpio_events.csv"):
        assert (output / name).read_bytes() == (again / name).read_bytes()


def test_exact_virtual_stop(renode, compile_arm, tmp_path):
    scenario_dir = tmp_path / "scenario"
    scenario_dir.mkdir()
    config = write_scenario(scenario_dir / "short.yaml", .000000015, uart=None,
                            outputs={"directory": "custom"})
    result = invoke(tmp_path, renode, compile_arm(EXAMPLE / "main.c"),
                    EXAMPLE / "board.repl", config)
    output = require_success(result, scenario_dir / "custom")
    assert "REFLIGHT_ELAPSED_NS=15" in (output / "renode.log").read_text(errors="replace")


def test_bad_monitor_target(renode, compile_arm, tmp_path):
    config = write_scenario(tmp_path / "bad.yaml", .01, uart="sysbus.missing",
                            outputs={"directory": "configured"})
    output_root = tmp_path / "output"
    result = invoke(tmp_path, renode, compile_arm(EXAMPLE / "main.c"),
                    EXAMPLE / "board.repl", config, output_root)
    assert result.returncode != 0
    assert "sysbus.missing" in result.stderr
    output, = output_root.iterdir()
    assert sorted(path.name for path in output.iterdir()) == ["renode.log"]
    assert str(output / "renode.log") in result.stderr
    assert not (tmp_path / "configured").exists()


BMP_MEASUREMENT = (20 * 65536).to_bytes(3, "little") + (101325 * 64).to_bytes(3, "little")


def test_spi_sensors(renode, compile_arm, tmp_path):
    config = write_scenario(tmp_path / "sensors.yaml", .08, sensors={
        "sysbus.spi1.devices.accel": {"bias": {"accel_x": 9.80665}},
        "sysbus.spi1.devices.gyro": {"bias": {"gyro_x": 1}},
    })
    output_root = tmp_path / "output"
    result = invoke(tmp_path, renode, compile_arm(FIXTURES / "firmware" / "spi_sensors.c"),
                    FIXTURES / "sensors.repl", config, output_root)
    output = require_success(result, output_root)
    raw = (output / "telemetry.bin").read_bytes()
    assert raw[:5] == bytes.fromhex("e9 00 00 9c bf")
    assert raw[5:8] == b"\0\0\0"  # A 4096x ADC command is still converting.
    assert 8_000_000 <= int.from_bytes(raw[8:11], "big") <= 10_000_000
    assert raw[11:17] == bytes.fromhex("1e 55 15 0f ab 03")
    assert raw[17:] == b"\x50" + BMP_MEASUREMENT


def test_i2c_barometer(renode, compile_arm, tmp_path):
    config = write_scenario(tmp_path / "barometer.yaml", .02)
    output_root = tmp_path / "output"
    elf = compile_arm(FIXTURES / "firmware" / "barometer_i2c.c")
    result = invoke(tmp_path, renode, elf, FIXTURES / "sensors.repl", config, output_root)
    output = require_success(result, output_root)
    assert (output / "telemetry.bin").read_bytes() == b"\x50" + BMP_MEASUREMENT


@pytest.mark.parametrize(("model", "identity"), [
    ("W25N01KV", b"\xef\xae"), ("GD5F1GQ5UExxH", b"\xc8\x31"), ("GD5F1GQ5RExxH", b"\xc8\x21"),
])
def test_nand(renode, compile_arm, tmp_path, model, identity):
    board = tmp_path / "flash.repl"
    board.write_text(f'using "{(FIXTURES / "nand.repl").as_posix()}"\n'
                     f"chip: Reflight.{model} @ devices 0\n", encoding="utf-8")
    image_size = 128 * 1024**2
    verify_image = model == "W25N01KV"
    settings = {}
    if verify_image:
        # This byte is outside the blocks used by the firmware.
        block = b"\xff" * 1024**2
        with (tmp_path / "input.bin").open("wb") as stream:
            for _ in range(127):
                stream.write(block)
            stream.write(block[:-1] + b"\x44")
        settings["flash"] = {
            "sysbus.spi1.devices.chip": {"image": "input.bin", "export": "nand.bin"},
        }
    config = write_scenario(tmp_path / "flash.yaml", .05, **settings)
    output_root = tmp_path / "output"
    result = invoke(tmp_path, renode, compile_arm(FIXTURES / "firmware" / "spi_nand.c"),
                    board, config, output_root)
    output = require_success(result, output_root)
    assert (output / "telemetry.bin").read_bytes() == identity + b"P\xe9"

    image = output / "nand.bin"
    if verify_image:
        assert image.stat().st_size == image_size
        with image.open("rb") as stream:
            stream.seek(63 * 2048 + 2046)
            assert stream.read(2) == b"\xff\xff"
            stream.seek(64 * 2048)
            assert stream.read(4) == b"\xff\x3c\xc3\xff"
            stream.seek(-1, os.SEEK_END)
            assert stream.read() == b"\x44"
    else:
        assert not image.exists()
