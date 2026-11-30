# Reflight reference

## CLI and hardware

```sh
reflight run --firmware firmware.elf --platform board.repl --config scenario.yaml
```

The optional --output-dir overrides the output directory, --renode-path selects an existing Renode executable, and --verbose displays detailed Renode logs. CLI paths are relative to the caller's working directory. Paths inside the scenario are relative to that YAML file. The default output directory is reflight-output under the caller's directory. Spaces, apostrophes, and Unicode are supported in paths used by the Monitor. Semicolons, double quotes, and control characters in Monitor paths are rejected.

Put memory, clocks, buses, addresses, chip selects, GPIO wiring, and interrupt routes in REPL. See [flight.repl](../examples/flight.repl) for software chip select with Renode's SPI multiplexer. Each GPIO capture target is a named native LED used as a signal tap. Connect it in the REPL to the signal you want to observe.

The F411 example connects the sensor output to the GPIO input and to the native EXTI line explicitly. This is the board wiring for that interrupt.

To use a platform in Renode directly, create a machine, issue one include command listing the C# paths in [renode_models](../src/reflight/renode_models/), then use machine LoadPlatformDescription and sysbus LoadELF. The platform and C# devices can be used with their built-in measurements. Use the native peripherals command to confirm qualified instance paths before binding the scenario.

The supported release is Renode 1.17.0. Its STM32F4 board uses the native STM32F1_I2C controller for repeated starts and burst reads. The older 1.16.1 STM32F4 I2C controller only fetches one byte per read address phase.

## Scenario

```yaml
simulation:
  duration_s: 0.12
  random_seed: 7
sources:
  recording:
    csv_path: ascent.csv
    time_column: time_s
sensors:
  sysbus.spi1.devices.imu:
    source: recording
    columns:
      accel_x: specific_force_x
      accel_y: specific_force_y
      accel_z: specific_force_z
    bias: {accel_x: 0.02}
    noise: {accel_x: 0.005}
outputs:
  directory: run-output
  telemetry:
    peripheral: sysbus.usart2
    file: telemetry.bin
    packet_definition: packet.yaml
  gpio:
    flight_state: sysbus.gpioPortB.flightState
flash:
  sysbus.spi1.devices.nand:
    image: initial.bin
    export: final.bin
```

The simulation mapping is required. A duration is required when no sensor uses a CSV. A sensor can use its built-in physical values with bias and noise by omitting both source and columns. Sensor mapping keys are instance names, so two instances of the same chip can use different recordings or channel mappings. Bias and Gaussian noise use the channel's physical unit and are applied deterministically for each virtual sample. The seed defaults to zero.

CSV times are seconds. Reflight normalizes each active source to its first timestamp. Values must be finite and times must increase after conversion to virtual nanoseconds. The run stops at the earliest of the duration and the last sample of every active source. An unused source does not limit the run. A one-row active source sets the endpoint to zero.

| Channels | Units |
| --- | --- |
| accel_x, accel_y, accel_z | Sensor-frame specific force in m/s² |
| gyro_x, gyro_y, gyro_z | Sensor-frame angular velocity in rad/s |
| pressure | Absolute Pa |
| temperature | Absolute K |

Map all three axes when supplying an acceleration or angular-velocity group. Pressure and temperature can be mapped individually. Default inputs are zero axes, 101325 Pa, and 293.15 K. Reflight linearly interpolates physical values, applies per-instance adjustments, and converts using the firmware's sensor configuration. The scenario supplies sensor-frame data including any gravity contribution.

## Artifacts

- renode.log contains the Monitor transcript and native diagnostics. Native logger prefixes use host time.
- telemetry.bin contains the UART byte stream. An optional packet definition adds telemetry.decoded.csv. Each decoded row is timestamped at the final byte of its packet in virtual seconds.
- gpio_events.csv contains sequence, time_s, signal, and level. It records transitions after capture starts.
- Flash exports contain 128 MiB of main-array bytes in physical page order. Supply an optional exact-size image using the same format. The default array is erased.

A packet definition contains a nonempty sync byte list, little or big byte_order, and an ordered list of named fields. Supported field types are int8, uint8, int16, uint16, int32, uint32, and float32. The decoder consumes fixed-size packets after each sync and ignores incomplete tails.

Capture and export files are staged during a run. If Renode or output processing fails, the transcript is retained and the prior captures and flash images remain in place.

## Modeled devices

| Device | Modeled behavior |
| --- | --- |
| ICM45686 | SPI, acceleration and angular rate, full-scale and ODR settings, measurement bursts, INT1 data ready |
| BMI088 accelerometer and gyroscope | Separate SPI devices, startup framing, range, bandwidth or ODR, power and data-ready controls |
| BMP581 | SPI and I2C, 24-bit temperature and pressure, OSR, ODR, forced conversions, data ready |
| MS5611 | SPI, PROM and CRC, pressure and temperature conversions at firmware-selected oversampling ratios, first- and second-order compensation |
| W25N01KV, GD5F1GQ5UExxH, GD5F1GQ5RExxH | Standard SPI commands for IDs, status/features, cache read/load, page program, block erase, protection, and reset |

The models cover the measurement and storage paths exercised by the fixtures. Sensor FIFO, advanced filters, and auxiliary interfaces are outside this subset. NAND programming clears bits and erase restores them. Firmware can access modeled spare bytes. Flash exports contain the main array only. ECC status assumes uncorrupted reads. The model does not generate parity or simulate correction, wear, OTP, or multi-lane transfers.
