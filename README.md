# Reflight

Reflight runs flight firmware in Renode, feeds simulated sensor measurements, and captures firmware outputs. The reference platform is STM32F411RETx. A native Renode REPL describes the hardware. A Reflight YAML file describes the simulation.

## Install

Use Python 3.11 or newer and [Renode 1.17.0](https://github.com/renode/renode/releases/tag/v1.17.0) on Windows or Linux. Put Renode on PATH or supply its executable with the --renode-path option.

```sh
pipx install git+https://github.com/Rutgers-RPL/Reflight.git
```

To install from a local checkout, run:

```sh
python -m pip install -e .
```

## Run the flight example

The [flight example](examples/flight/) includes the STM32F411 firmware source, linker script, board, scenario, input data, and packet definition. Build and run it with Arm GNU Toolchain from the repository root.

```sh
arm-none-eabi-gcc -mcpu=cortex-m4 -mthumb -Os -ffreestanding -fno-builtin -nostdlib -T examples/flight/linker.ld examples/flight/main.c -o flight.elf
reflight run --firmware flight.elf --platform examples/flight/board.repl --config examples/flight/scenario.yaml
```

This example reads an ICM45686 over SPI and stops at the CSV endpoint of 0.036 virtual seconds. It writes raw UART bytes, decoded acceleration counts, a timestamped GPIO transition, and the Renode transcript. The base STM32F4 platform may fetch its SVD on first use.

Each run writes to a new timestamped folder under `outputs/` in your current directory. The CLI prints its path. Set `outputs.directory` in the scenario to change the parent, or pass `--output-dir` to override it.

## Use your firmware

Supply your firmware ELF, board REPL, and scenario YAML. Use the fully qualified instance names reported by Renode's peripherals command when binding inputs and outputs in the scenario.

## Tests

```sh
python -m pip install -e ".[test]"
python -m pytest -q
renode-test tests/renode/peripherals.robot
```

The firmware tests build their ELFs from sources in this repository. They cover flight playback and capture, SPI and I2C sensor reads, and all three supported SPI NAND variants. Set REFLIGHT_RENODE to select a Renode executable or ARM_NONE_EABI_GCC to select a compiler.
