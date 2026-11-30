*** Settings ***
Library        Collections
Suite Setup    Run Keywords    Setup    AND    Import Reflight Models

*** Variables ***
@{SOURCES}    BMI088.cs    BMP581.cs    FlightData.cs    ICM45686.cs
...           MonitorSupport.cs    MS5611.cs    RegisterSensor.cs    SpiNand.cs

*** Keywords ***
Import Reflight Models
    @{paths}=    Create List
    FOR    ${file}    IN    @{SOURCES}
        Append To List    ${paths}    "${CURDIR}/../../src/reflight/renode_models/${file}"
    END
    ${args}=    Catenate    @{paths}
    Execute Command    include ${args}

Create Flight Platform
    Execute Command    mach create
    Execute Command    machine LoadPlatformDescription "${CURDIR}/../../examples/flight/board.repl"

*** Test Cases ***
ICM45686 Latches An SPI Burst Across Measurement Updates
    Create Flight Platform
    Execute Command    sysbus.spi1.devices.imu SetFlightAdjustment "accel_x" "9.816226806640625" "0"
    Execute Command    sysbus.spi1.devices.imu Transmit 0x1b
    Execute Command    sysbus.spi1.devices.imu Transmit 0x09
    Execute Command    sysbus.spi1.devices.imu FinishTransmission
    Execute Command    sysbus.spi1.devices.imu Transmit 0x10
    Execute Command    sysbus.spi1.devices.imu Transmit 0x03
    Execute Command    sysbus.spi1.devices.imu FinishTransmission
    Execute Command    sysbus.spi1.devices.imu Transmit 0x80
    ${high}=    Execute Command    sysbus.spi1.devices.imu Transmit 0
    Should Be Equal As Integers    ${high}    0
    Execute Command    emulation ReflightRunForNanoseconds 20000000
    ${low}=    Execute Command    sysbus.spi1.devices.imu Transmit 0
    Should Be Equal As Integers    ${low}    0
    Execute Command    sysbus.spi1.devices.imu FinishTransmission
    Execute Command    sysbus.spi1.devices.imu Transmit 0x80
    ${high}=    Execute Command    sysbus.spi1.devices.imu Transmit 0
    Should Be Equal As Integers    ${high}    4
    ${low}=    Execute Command    sysbus.spi1.devices.imu Transmit 0
    Should Be Equal As Integers    ${low}    1
