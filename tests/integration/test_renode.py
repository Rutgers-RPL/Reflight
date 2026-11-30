"""Execute freshly built STM32F411 firmware with the public CLI."""

import csv
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "examples"


@pytest.fixture
def renode():
    path = os.environ.get("REFLIGHT_RENODE") or shutil.which("renode")
    if path is None:
        pytest.skip("Renode 1.17.0 is needed for firmware integration tests")
    return Path(path).resolve()


def invoke(tmp_path, renode, elf, board, config, output):
    return subprocess.run(
        [sys.executable, "-m", "reflight.cli", "run", "--firmware", str(elf),
         "--platform", str(board), "--config", str(config), "--output-dir",
         str(output), "--renode-path", str(renode)],
        cwd=tmp_path, capture_output=True, text=True, errors="replace", timeout=90,
    )


def require_success(result, destination):
    log = destination / "renode.log"
    assert result.returncode == 0, result.stderr + (log.read_text(errors="replace") if log.is_file() else "")


def write_yaml(path, obj):
    path.write_text(yaml.safe_dump(obj), encoding="utf-8")
    return path


def test_flight(renode, compile_arm, tmp_path):
    elf = compile_arm("flight.c")
    renamed = tmp_path / "café flight's firmware.elf"
    elf.rename(renamed)
    output = tmp_path / "run one"
    result = invoke(tmp_path, renode, renamed, EXAMPLES / "flight.repl",
                    EXAMPLES / "flight.yaml", output)
    require_success(result, output)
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
    assert [(e["signal"], e["level"]) for e in edges] == [("flight_state", "1")]
    assert .010 <= float(edges[0]["time_s"]) < .016

    again = tmp_path / "run two"
    result = invoke(tmp_path, renode, renamed, EXAMPLES / "flight.repl",
                    EXAMPLES / "flight.yaml", again)
    require_success(result, again)
    for file in ("telemetry.bin", "telemetry.decoded.csv", "gpio_events.csv"):
        assert (output / file).read_bytes() == (again / file).read_bytes()

    config = write_yaml(tmp_path / "short.yaml", {"simulation": {"duration_s": .000000015}})
    output = tmp_path / "short"
    result = invoke(tmp_path, renode, renamed, EXAMPLES / "flight.repl", config, output)
    require_success(result, output)
    assert "REFLIGHT_ELAPSED_NS=15" in (output / "renode.log").read_text(errors="replace")


def test_bad_monitor_target(renode, compile_arm, tmp_path):
    config = write_yaml(tmp_path / "bad.yaml", {
        "simulation": {"duration_s": .01},
        "outputs": {"telemetry": {"peripheral": "sysbus.missing"}},
    })
    output = tmp_path / "output"
    result = invoke(tmp_path, renode, compile_arm("flight.c"), EXAMPLES / "flight.repl", config, output)
    assert result.returncode != 0
    assert "sysbus.missing" in result.stderr
    assert sorted(path.name for path in output.iterdir()) == ["renode.log"]


def test_spi_sensors(renode, compile_arm, tmp_path):
    board = tmp_path / "sensors.repl"
    board.write_text(
        f'using "{(EXAMPLES / "stm32f411.repl").as_posix()}"\n'
        "devices: SPI.SPIMultiplexer @ spi1\n"
        "    init:\n"
        + "".join(f"        SetActiveLow {index}\n" for index in range(5))
        + "imu: Reflight.ICM45686 @ devices 0\n"
        "ms: Reflight.MS5611 @ devices 1\n"
        "accel: Reflight.BMI088Accel @ devices 2\n"
        "gyro: Reflight.BMI088Gyro @ devices 3\n"
        "bmp: Reflight.BMP581 @ devices 4\n"
        "gpioPortA:\n"
        "    4 -> devices@0\n"
        "    5 -> devices@1\n"
        "    6 -> devices@2\n"
        "    7 -> devices@3\n"
        "gpioPortB:\n"
        "    0 -> devices@4\n",
        encoding="utf-8",
    )
    config = write_yaml(tmp_path / "sensors.yaml", {
        "simulation": {"duration_s": .08},
        "sensors": {
            "sysbus.spi1.devices.accel": {"bias": {"accel_x": 9.80665}},
            "sysbus.spi1.devices.gyro": {"bias": {"gyro_x": 1}},
        },
        "outputs": {"telemetry": {"peripheral": "sysbus.usart2"}},
    })
    output = tmp_path / "output"
    result = invoke(tmp_path, renode, compile_arm("four_sensors.c"), board, config, output)
    require_success(result, output)
    raw = (output / "telemetry.bin").read_bytes()
    assert raw[:5] == bytes.fromhex("e9 00 00 9c bf")
    assert raw[5:8] == b"\0\0\0"  # A 4096x ADC command is still converting.
    assert 8_000_000 <= int.from_bytes(raw[8:11], "big") <= 10_000_000
    assert raw[11:17] == bytes.fromhex("1e 55 15 0f ab 03")
    bmp_reference = (20 * 65536).to_bytes(3, "little") + (101325 * 64).to_bytes(3, "little")
    assert raw[17:] == b"\x50" + bmp_reference


@pytest.mark.parametrize("use_hal", [False, True], ids=["registers", "stm32-hal"])
def test_i2c_barometer(renode, compile_arm, tmp_path, use_hal):
    defines, extra = (), ()
    if use_hal:
        fixture_root = os.environ.get("REFLIGHT_HAL_FIXTURE")
        if not fixture_root:
            pytest.skip("Set REFLIGHT_HAL_FIXTURE to supply STM32 HAL source")
        project = Path(fixture_root) / "firmware/stm32f411"
        drivers = project / "Drivers"
        hal = drivers / "STM32F4xx_HAL_Driver"
        includes = (project / "Core/Inc", hal / "Inc", drivers / "CMSIS/Include",
                    drivers / "CMSIS/Device/ST/STM32F4xx/Include")
        defines = ("USE_HAL", "STM32F411xE", "USE_HAL_DRIVER")
        extra = (*(f"-I{path}" for path in includes),
                 str(hal / "Src/stm32f4xx_hal_i2c.c"))
    board = tmp_path / "barometer.repl"
    board.write_text(
        f'using "{(EXAMPLES / "stm32f411.repl").as_posix()}"\n'
        "baro: Reflight.BMP581 @ i2c1 0x46\n", encoding="utf-8")
    config = write_yaml(tmp_path / "barometer.yaml", {
        "simulation": {"duration_s": .02},
        "outputs": {"telemetry": {"peripheral": "sysbus.usart2"}},
    })
    output = tmp_path / "output"
    elf = compile_arm("barometer_i2c.c", defines=defines, extra_args=extra)
    result = invoke(tmp_path, renode, elf, board, config, output)
    require_success(result, output)
    raw = (output / "telemetry.bin").read_bytes()
    assert raw == b"\x50" + (20 * 65536).to_bytes(3, "little") + (101325 * 64).to_bytes(3, "little")


@pytest.mark.parametrize(("model", "identity"), [
    ("W25N01KV", b"\xef\xae"), ("GD5F1GQ5UExxH", b"\xc8\x31"), ("GD5F1GQ5RExxH", b"\xc8\x21"),
])
def test_nand(renode, compile_arm, tmp_path, model, identity):
    board = tmp_path / "flash.repl"
    board.write_text(
        f'using "{(EXAMPLES / "stm32f411.repl").as_posix()}"\n'
        "devices: SPI.SPIMultiplexer @ spi1\n"
        "    init:\n"
        "        SetActiveLow 0\n"
        "        SetActiveLow 1\n"
        f"chip: Reflight.{model} @ devices 0\n"
        "sensor: Reflight.ICM45686 @ devices 1\n"
        "gpioPortA:\n"
        "    7 -> devices@0\n"
        "    4 -> devices@1\n",
        encoding="utf-8",
    )
    input_image = tmp_path / "input.bin"
    with input_image.open("wb") as stream:
        block = b"\xff" * 1024**2
        stream.write(b"\x44" + block[1:])
        for _ in range(127):
            stream.write(block)
    config = write_yaml(tmp_path / "flash.yaml", {
        "simulation": {"duration_s": .05},
        "outputs": {"telemetry": {"peripheral": "sysbus.usart2"}},
        "flash": {"sysbus.spi1.devices.chip": {"image": "input.bin", "export": "nand.bin"}},
    })
    output = tmp_path / "output"
    result = invoke(tmp_path, renode, compile_arm("spi_nand.c", defines=("MIXED_SENSOR",)),
                    board, config, output)
    require_success(result, output)
    raw = (output / "telemetry.bin").read_bytes()
    assert raw[:3] == identity + b"P"
    assert raw[3::3] == b"SSSS"
    image = output / "nand.bin"
    assert image.stat().st_size == 128 * 1024**2
    with image.open("rb") as stream:
        assert stream.read(2) == b"\xff\xff"  # Firmware erased block zero.
        stream.seek(64 * 2048)
        assert stream.read(4) == b"\xff\x3c\xc3\xff"
        stream.seek(-1, os.SEEK_END)
        assert stream.read() == b"\xff"


def test_hal_freertos_smoke(renode, tmp_path):
    fixture_root = os.environ.get("REFLIGHT_HAL_FIXTURE")
    if not fixture_root:
        pytest.skip("Set REFLIGHT_HAL_FIXTURE to the CubeMX smoke project root")
    root = Path(fixture_root).resolve()
    board = tmp_path / "smoke.repl"
    board.write_text(
        f'using "{(root / "platforms/stm32f411.repl").as_posix()}"\n'
        "sysbus:\n"
        "    preinit:\n"
        f'        include "{(root / "peripherals/DummySPI.cs").as_posix()}" '
        f'"{(root / "peripherals/DummyI2C.cs").as_posix()}"\n'
        "dummySPI:\n"
        "    IRQ -> gpioPortB@0 | exti@0\n",
        encoding="utf-8",
    )
    config = write_yaml(tmp_path / "smoke.yaml", {
        "simulation": {"duration_s": 4.1},
        "outputs": {"telemetry": {"peripheral": "sysbus.usart1"}},
    })
    output = tmp_path / "output"
    result = invoke(tmp_path, renode, root / "firmware/stm32f411/build/Debug/stm32f411.elf",
                    board, config, output)
    require_success(result, output)
    text = (output / "telemetry.bin").read_text()
    assert text.count("SPI status: 0, RX: 0xAB") >= 2
    assert text.count("I2C status: 0, RX: 0xCD") >= 2
    for label in ("IRQ", "Task", "Timer"):
        snapshots = [int(count) for count in re.findall(rf"{label} count: (\d+)", text)]
        assert len(snapshots) >= 2 and snapshots[-1] > snapshots[0]
