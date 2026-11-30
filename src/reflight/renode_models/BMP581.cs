using System;

using Antmicro.Renode.Core;
using Antmicro.Renode.Exceptions;
using Antmicro.Renode.Peripherals;
using Antmicro.Renode.Peripherals.I2C;
using Antmicro.Renode.Time;

namespace Antmicro.Renode.Peripherals.Reflight
{
    public sealed class BMP581 : RegisterSensor, II2CPeripheral
    {
        public BMP581(IMachine machine) : base(machine, true, false, Pressure, Temperature)
        {
            samples = new PeriodicSample(machine, Sample);
            Reset();
        }

        public override void Reset()
        {
            base.Reset();
            Registers[0x01] = 0x50;
            Registers[0x02] = 0x32;
            Registers[0x14] = 0x35;
            Registers[0x27] = 0x10;
            Registers[0x28] = 0x02;
            Registers[0x37] = 0x70;
            for(var index = 0x1d; index <= 0x22; index++)
            {
                Registers[index] = 0x7f;
            }
            i2cAddress = 0;
            forced++;
            pulse++;
            samples.Reset();
            Configure(Now);
        }

        public void Write(byte[] data)
        {
            if(data.Length == 0)
            {
                return;
            }
            EndReadBurst();
            i2cAddress = data[0];
            for(var i = 1; i < data.Length; i++)
            {
                WriteRegister(i2cAddress++, data[i]);
            }
        }

        public byte[] Read(int count = 1)
        {
            var result = new byte[count];
            for(var i = 0; i < count; i++)
            {
                result[i] = ReadBurstByte(i2cAddress++);
            }
            return result;
        }

        protected override bool WritesInAddressPairs => true;

        protected override void Refresh(ulong now) => samples.Refresh(now);

        protected override void WriteRegister(int location, byte value)
        {
            if(location == 0x7e && value == 0xb6)
            {
                Reset();
                return;
            }
            if(location != 0x14 && location != 0x15 && location != 0x36 && location != 0x37)
            {
                return;
            }
            var now = Now;
            Refresh(now);
            Registers[location] = value;
            Configure(now);
            if(location == 0x37)
            {
                var ticket = ++forced;
                if(Mode == 2)
                {
                    Machine.ScheduleAction(TimeInterval.FromNanoseconds(ConversionTime), _ =>
                    {
                        if(ticket == forced)
                        {
                            Sample(now);
                            Registers[0x37] &= 0xfc;
                        }
                    });
                }
            }
        }

        protected override void AfterRead(int location)
        {
            if(location == 0x27)
            {
                Registers[0x27] &= 0xfe;
                if((Registers[0x14] & 1) != 0)
                {
                    IRQ.Set(!ActiveHigh);
                }
            }
        }

        private int Mode => Registers[0x37] & 3;
        private bool Enabled => (Registers[0x14] & 8) != 0 && (Registers[0x15] & 1) != 0;
        private bool ActiveHigh => (Registers[0x14] & 2) != 0;
        private bool PressureEnabled => (Registers[0x36] & 0x40) != 0;
        private ulong ConversionTime => 1_000_000UL *
            ((1UL << (Registers[0x36] & 7)) + (PressureEnabled ? 1UL << ((Registers[0x36] >> 3) & 7) : 0));

        private void Configure(ulong now)
        {
            var rate = rates[(Registers[0x37] >> 2) & 31];
            var period = 1_000_000_000.0 / rate;
            Registers[0x38] = (byte)((Registers[0x36] & 0x3f) | (period >= ConversionTime ? 0x80 : 0));
            samples.Configure(now, Mode == 1 || Mode == 3
                ? Math.Min(rate, 1_000_000_000.0 / ConversionTime) : 0, Enabled);
            if(!Enabled || (Registers[0x27] & 1) == 0)
            {
                IRQ.Set(!ActiveHigh);
            }
        }

        private void Sample(ulong time)
        {
            var temperature = Measurement("temperature", time, 293.15);
            if(temperature < 233.15 || temperature > 358.15)
            {
                throw new RecoverableException("BMP581 temperature must be within 233.15-358.15 K");
            }
            Store24(0x1d, (int)Math.Round((temperature - 273.15) * 65536));
            if(PressureEnabled)
            {
                var pressure = Measurement("pressure", time, 101325);
                if(pressure < 30000 || pressure > 125000)
                {
                    throw new RecoverableException("BMP581 pressure must be within 30000-125000 Pa");
                }
                Store24(0x20, (int)Math.Round(pressure * 64));
            }
            Registers[0x27] |= 1;
            if(Enabled)
            {
                IRQ.Set(ActiveHigh);
                if((Registers[0x14] & 1) == 0)
                {
                    var ticket = ++pulse;
                    Machine.ScheduleAction(TimeInterval.FromMicroseconds(100), _ =>
                    {
                        if(pulse == ticket)
                        {
                            IRQ.Set(!ActiveHigh);
                        }
                    });
                }
            }
        }

        private void Store24(int address, int raw)
        {
            for(var i = 0; i < 3; i++)
            {
                Registers[address + i] = (byte)(raw >> (8 * i));
            }
        }

        private static readonly double[] rates = {
            240, 218.537, 199.111, 179.2, 160, 149.333, 140, 129.855,
            120, 110.164, 100.299, 89.6, 80, 70, 60, 50.056,
            45.025, 40, 35, 30, 25.005, 20, 15, 10,
            5, 4, 3, 2, 1, 0.5, 0.25, 0.125
        };
        private readonly PeriodicSample samples;
        private int i2cAddress;
        private ulong forced;
        private ulong pulse;
    }
}
