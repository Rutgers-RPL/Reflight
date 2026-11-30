/* Read a BMP581 through the STM32F411 I2C controller, including a six-byte burst. */
#include <stdint.h>

#define REG32(address) (*(volatile uint32_t *)(address))
#define I2C_CR1 REG32(0x40005400u)
#define I2C_DR REG32(0x40005410u)
#define I2C_SR1 REG32(0x40005414u)
#define I2C_SR2 REG32(0x40005418u)
#define ACK (1u << 10)
#define STOP (1u << 9)
#define START (1u << 8)
#define RXNE (1u << 6)
#define BTF (1u << 2)
#define ADDR (1u << 1)
#define SB 1u

extern uint32_t _estack;
void Reset_Handler(void);

__attribute__((section(".isr_vector"), used)) const uintptr_t vectors[] = {
    (uintptr_t)&_estack, (uintptr_t)Reset_Handler
};

static void uart(uint8_t value)
{
    while (!(REG32(0x40004400u) & 0x80u)) {}
    REG32(0x40004404u) = value;
}

static void address_slave(unsigned read)
{
    I2C_CR1 |= START;
    while (!(I2C_SR1 & SB)) {}
    I2C_DR = (0x46u << 1) | read;
    while (!(I2C_SR1 & ADDR)) {}
}

static void write_register(uint8_t address, uint8_t value)
{
    address_slave(0);
    (void)I2C_SR2;
    I2C_DR = address;
    while (!(I2C_SR1 & BTF)) {}
    I2C_DR = value;
    while (!(I2C_SR1 & BTF)) {}
    I2C_CR1 |= STOP;
}

static void read_registers(uint8_t address, unsigned count, uint8_t *bytes)
{
    I2C_CR1 |= ACK;
    address_slave(0);
    (void)I2C_SR2;
    I2C_DR = address;
    while (!(I2C_SR1 & BTF)) {}
    address_slave(1);
    if (count == 1) {
        I2C_CR1 &= ~ACK;
        (void)I2C_SR2;
        I2C_CR1 |= STOP;
        while (!(I2C_SR1 & RXNE)) {}
        bytes[0] = (uint8_t)I2C_DR;
        return;
    }
    (void)I2C_SR2;
    while (count > 3) {
        while (!(I2C_SR1 & RXNE)) {}
        *bytes++ = (uint8_t)I2C_DR;
        --count;
    }
    while (!(I2C_SR1 & BTF)) {}
    I2C_CR1 &= ~ACK;
    *bytes++ = (uint8_t)I2C_DR;
    while (!(I2C_SR1 & BTF)) {}
    I2C_CR1 |= STOP;
    *bytes++ = (uint8_t)I2C_DR;
    *bytes = (uint8_t)I2C_DR;
}

void Reset_Handler(void)
{
    REG32(0x40023840u) |= (1u << 17) | (1u << 21);
    REG32(0x40004408u) = 0x8bu;
    REG32(0x4000440cu) = 0x2008u;
    REG32(0x40005404u) = 16u;
    REG32(0x4000541cu) = 80u;
    REG32(0x40005420u) = 17u;
    I2C_CR1 = 1u;

    REG32(0xe000e014u) = 79999u;
    REG32(0xe000e018u) = 0;
    REG32(0xe000e010u) = 5u;

    uint8_t data[6];
    read_registers(0x01, 1, data);
    uart(data[0]);
    write_register(0x36, 0x40);
    write_register(0x37, 0x52);
    while (!(REG32(0xe000e010u) & (1u << 16))) {}
    read_registers(0x1d, 6, data);
    for (unsigned i = 0; i < 6; ++i) {
        uart(data[i]);
    }
    for (;;) {}
}
