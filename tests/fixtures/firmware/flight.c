/* STM32F411 SPI-to-UART fixture. PB1 changes when acceleration reaches 512 counts. */
#include <stdint.h>

#define REG32(address) (*(volatile uint32_t *)(address))
#define REG8(address) (*(volatile uint8_t *)(address))
#define GPIOA_BSRR REG32(0x40020018u)
#define GPIOB_BSRR REG32(0x40020418u)
#define SPI1_SR REG32(0x40013008u)
#define SPI1_DR REG8(0x4001300cu)
#define SYST_CSR REG32(0xe000e010u)

extern uint32_t _estack;
void Reset_Handler(void);
void EXTI0_Handler(void);

__attribute__((section(".isr_vector"), used)) const uintptr_t vectors[23] = {
    [0] = (uintptr_t)&_estack,
    [1] = (uintptr_t)Reset_Handler,
    [22] = (uintptr_t)EXTI0_Handler
};

static volatile uint8_t interrupts;

void EXTI0_Handler(void)
{
    REG32(0x40013c14u) = 1u;
    ++interrupts;
}

static uint8_t spi(uint8_t value)
{
    while (!(SPI1_SR & 2u)) {}
    SPI1_DR = value;
    while (!(SPI1_SR & 1u)) {}
    return SPI1_DR;
}

static void write_register(uint8_t address, uint8_t value)
{
    GPIOA_BSRR = 1u << 20;
    spi(address);
    spi(value);
    GPIOA_BSRR = 1u << 4;
}

static int16_t acceleration(void)
{
    GPIOA_BSRR = 1u << 20;
    spi(0x80);
    uint16_t high = spi(0);
    uint16_t low = spi(0);
    GPIOA_BSRR = 1u << 4;
    return (int16_t)((high << 8) | low);
}

static void uart(uint8_t value)
{
    while (!(REG32(0x40004400u) & 0x80u)) {}
    REG32(0x40004404u) = value;
}

void Reset_Handler(void)
{
    REG32(0x40023830u) |= 3u;
    REG32(0x40023840u) |= 1u << 17;
    REG32(0x40023844u) |= 1u << 12;
    GPIOA_BSRR = 1u << 4;
    REG32(0x40020000u) = (REG32(0x40020000u) & ~(3u << 8)) | (1u << 8);
    REG32(0x40020400u) = (REG32(0x40020400u) & ~(3u << 2)) | (1u << 2);
    REG32(0x40004408u) = 0x8bu;
    REG32(0x4000440cu) = 0x2008u;
    REG32(0x40013000u) = 0x344u;
    REG32(0x40013c08u) = 1u; /* EXTI0 rising edge */
    REG32(0x40013c00u) = 1u;
    REG32(0xe000e100u) = 1u << 6; /* EXTI0 interrupt enable */
    write_register(0x18, 0x05); /* Active-high pulse */
    write_register(0x16, 0x04); /* INT1 data ready */
    write_register(0x1b, 0x09); /* ±32 g, 100 Hz */
    write_register(0x10, 0x03); /* Accelerometer low-noise mode */
    REG32(0xe000e014u) = 79999u;
    REG32(0xe000e018u) = 0;
    SYST_CSR = 5u;
    for (;;) {
        while (!(SYST_CSR & (1u << 16))) {}
        int16_t raw = acceleration();
        GPIOB_BSRR = 1u << (raw >= 512 ? 1u : 17u);
        uart(0xa5);
        uart(0x5a);
        uart((uint8_t)raw);
        uart((uint8_t)((uint16_t)raw >> 8));
        uart(interrupts);
    }
}
