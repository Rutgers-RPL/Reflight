# STM32F411 firmware fixtures

The pytest integration tests build these fixtures with Arm GNU Toolchain. The linker script maps 512 KiB of flash and 128 KiB of SRAM.

- flight.c reads an ICM45686, emits binary telemetry, and changes the PB1 output at a known measurement.
- four_sensors.c exercises the ICM45686, both BMI088 dies, BMP581, and MS5611 on one SPI controller.
- barometer_i2c.c configures a BMP581 and reads a six-byte measurement using an I2C repeated start.
- spi_nand.c checks each supported chip's ID, protection, busy status, program, readback, erase, and mixed SPI sharing.

Set REFLIGHT_HAL_FIXTURE to the existing CubeMX smoke project root to run the additional HAL/FreeRTOS check and to build the BMP581 fixture against STM32 HAL. The directory contains platforms/stm32f411.repl, peripherals/DummySPI.cs, peripherals/DummyI2C.cs, and firmware/stm32f411/build/Debug/stm32f411.elf. Build the Debug preset from that project's firmware/stm32f411 directory if the ELF is absent.

```sh
cmake --preset Debug
cmake --build --preset Debug
```

That fixture checks SPI and I2C polling, GPIO-driven EXTI, hardware timer interrupts, and independent HAL and FreeRTOS timebases.
