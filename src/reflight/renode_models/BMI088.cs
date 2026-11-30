using Antmicro.Renode.Core;
using Antmicro.Renode.Exceptions;
using Antmicro.Renode.Peripherals;

namespace Antmicro.Renode.Peripherals.Reflight
{
    public sealed class BMI088Accel : RegisterSensor
    {
        public BMI088Accel(IMachine machine) : base(machine, true, true, Accel)
        {
            samples = new PeriodicSample(machine, Sample);
            Reset();
        }

        public override void Reset()
        {
            base.Reset();
            Registers[0x00] = 0x1e;
            Registers[0x03] = 0x10;
            Registers[0x40] = 0xa8;
            Registers[0x41] = 0x01;
            Registers[0x7c] = 0x03;
            samples.Reset();
            Configure(Now);
        }

        protected override void Refresh(ulong now) => samples.Refresh(now);

        protected override void WriteRegister(int location, byte value)
        {
            if(location == 0x7e && value == 0xb6)
            {
                Reset();
                return;
            }
            if(location == 0x41 && value > 3 || location == 0x40 && ((value & 15) < 5 || (value & 15) > 12))
            {
                throw new RecoverableException("Unsupported BMI088 accelerometer range or data rate");
            }
            if(location == 0x40 || location == 0x41 || location == 0x53 || location == 0x58
                || location == 0x7c || location == 0x7d)
            {
                var now = Now;
                Refresh(now);
                Registers[location] = value;
                Configure(now);
            }
        }

        protected override void AfterRead(int location)
        {
            if(location == 0x1d || location == 0x17)
            {
                Registers[0x1d] = 0;
                IRQ.Set(!ActiveHigh);
            }
        }

        private bool Enabled => (Registers[0x53] & 8) != 0 && (Registers[0x58] & 4) != 0;
        private bool ActiveHigh => (Registers[0x53] & 2) != 0;

        private void Configure(ulong now)
        {
            var active = (Registers[0x7c] & 3) == 0 && (Registers[0x7d] & 4) != 0;
            samples.Configure(now, active ? 12.5 * (1 << ((Registers[0x40] & 15) - 5)) : 0, Enabled);
            IRQ.Set(Enabled && (Registers[0x1d] & 0x80) != 0 ? ActiveHigh : !ActiveHigh);
        }

        private void Sample(ulong time)
        {
            var sensitivity = 32768 / (9.80665 * (3 << Registers[0x41]));
            for(var axis = 0; axis < 3; axis++)
            {
                Axis(0x12 + 2 * axis, Counts(Measurement(Accel[axis], time) * sensitivity), false);
            }
            Registers[0x1d] = 0x80;
            if(Enabled)
            {
                IRQ.Set(ActiveHigh);
            }
        }

        private readonly PeriodicSample samples;
    }

    public sealed class BMI088Gyro : RegisterSensor
    {
        public BMI088Gyro(IMachine machine) : base(machine, false, false, Gyro)
        {
            samples = new PeriodicSample(machine, Sample);
            Reset();
        }

        public override void Reset()
        {
            base.Reset();
            Registers[0x00] = 0x0f;
            Registers[0x10] = 0x80;
            Registers[0x16] = 0x0f;
            samples.Reset();
            Configure(Now);
        }

        protected override void Refresh(ulong now) => samples.Refresh(now);

        protected override void WriteRegister(int location, byte value)
        {
            if(location == 0x14 && value == 0xb6)
            {
                Reset();
                return;
            }
            if(location == 0x0f && value > 4 || location == 0x10 && (value & 0x7f) > 7)
            {
                throw new RecoverableException("Unsupported BMI088 gyroscope range or data rate");
            }
            if(location == 0x0f || location == 0x10 || location == 0x11
                || location == 0x15 || location == 0x16 || location == 0x18)
            {
                var now = Now;
                Refresh(now);
                Registers[location] = location == 0x10 ? (byte)(value | 0x80) : value;
                Configure(now);
            }
        }

        protected override void AfterRead(int location)
        {
            if(location == 0x0a || location == 0x07)
            {
                Registers[0x0a] = 0;
                IRQ.Set(!ActiveHigh);
            }
        }

        private bool Enabled => (Registers[0x15] & 0x80) != 0 && (Registers[0x18] & 1) != 0;
        private bool ActiveHigh => (Registers[0x16] & 1) != 0;

        private void Configure(ulong now)
        {
            samples.Configure(now, Registers[0x11] == 0 ? rates[Registers[0x10] & 7] : 0, Enabled);
            IRQ.Set(Enabled && (Registers[0x0a] & 0x80) != 0 ? ActiveHigh : !ActiveHigh);
        }

        private void Sample(ulong time)
        {
            var sensitivity = sensitivities[Registers[0x0f]] * 180 / System.Math.PI;
            for(var axis = 0; axis < 3; axis++)
            {
                Axis(0x02 + 2 * axis, Counts(Measurement(Gyro[axis], time) * sensitivity), false);
            }
            Registers[0x0a] = 0x80;
            if(Enabled)
            {
                IRQ.Set(ActiveHigh);
            }
        }

        private static readonly double[] rates = { 2000, 2000, 1000, 400, 200, 100, 200, 100 };
        private static readonly double[] sensitivities = { 16.384, 32.768, 65.536, 131.072, 262.144 };
        private readonly PeriodicSample samples;
    }
}
