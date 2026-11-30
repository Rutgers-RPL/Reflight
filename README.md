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

Build the STM32F411 example with Arm GNU Toolchain, then run it from the repository root.

```sh
arm-none-eabi-gcc -mcpu=cortex-m4 -mthumb -Os -ffreestanding -fno-builtin -nostdlib -T tests/fixtures/firmware/linker.ld tests/fixtures/firmware/flight.c -o flight.elf
reflight run --firmware flight.elf --platform examples/flight.repl --config examples/flight.yaml --output-dir reflight-output
```

This example reads an ICM45686 over SPI and stops at the CSV endpoint of 0.036 virtual seconds. It writes raw UART bytes, decoded acceleration counts, a timestamped GPIO transition, and the Renode transcript. The base STM32F4 platform may fetch its SVD on first use.

## Use your firmware

Supply your firmware ELF, your board REPL, and a scenario YAML with the data and outputs you want. Use the fully qualified instance names reported by Renode's peripherals command. The [scenario reference](docs/reference.md) documents bindings, units, output formats, model coverage, and standalone Renode usage.

## Tests

```sh
python -m pip install -e ".[test]"
python -m pytest -q
renode-test tests/renode/peripherals.robot
```

The firmware tests build fresh ARM ELFs and run the installed CLI from an unrelated directory. Set REFLIGHT_RENODE to select a Renode executable or ARM_NONE_EABI_GCC to select a compiler. See the [fixture documentation](tests/fixtures/firmware/README.md) for the optional HAL/FreeRTOS smoke test.
