using System;

using Antmicro.Renode.Core;
using Antmicro.Renode.Exceptions;
using Antmicro.Renode.Peripherals;
using Antmicro.Renode.Time;

namespace Antmicro.Renode.Peripherals.Reflight
{
    public sealed class ICM45686 : RegisterSensor
    {
        public ICM45686(IMachine machine) : base(machine, false, false, Accel, Gyro)
        {
            accel = new PeriodicSample(machine, time => Sample(time, false));
            gyro = new PeriodicSample(machine, time => Sample(time, true));
            Reset();
        }

        public override void Reset()
        {
            base.Reset();
            Registers[0x18] = 0x04;
            Registers[0x1b] = 0x06;
            Registers[0x1c] = 0x06;
            Registers[0x72] = 0xe9;
            Registers[0x7f] = 0x01;
            accel.Reset();
            gyro.Reset();
            pulse++;
            Configure(Now);
        }

        protected override void Refresh(ulong now)
        {
            accel.Refresh(now);
            gyro.Refresh(now);
        }

        protected override void WriteRegister(int location, byte value)
        {
            if(location == 0x7f && (value & 2) != 0)
            {
                Reset();
                return;
            }
            if(location == 0x1b && (value >> 4 > 4 || (value & 15) < 3)
                || location == 0x1c && (value >> 4 > 8 || (value & 15) < 3))
            {
                throw new RecoverableException("Unsupported ICM45686 full scale or data rate");
            }
            if(location == 0x10 || (location >= 0x16 && location <= 0x18)
                || location == 0x1b || location == 0x1c)
            {
                var now = Now;
                Refresh(now);
                Registers[location] = value;
                Configure(now);
            }
        }

        protected override void AfterRead(int location)
        {
            if(location == 0x19)
            {
                Registers[0x19] = 0;
                if((Registers[0x18] & 2) != 0)
                {
                    IRQ.Set(!ActiveHigh);
                }
            }
        }

        private bool ActiveHigh => (Registers[0x18] & 1) != 0;
        private bool InterruptEnabled => (Registers[0x16] & 4) != 0;

        private void Configure(ulong now)
        {
            accel.Configure(now, (Registers[0x10] & 3) >= 2 ? rates[Registers[0x1b] & 15] : 0,
                InterruptEnabled, 10_000_000);
            gyro.Configure(now, ((Registers[0x10] >> 2) & 3) >= 2 ? rates[Registers[0x1c] & 15] : 0,
                InterruptEnabled, 35_000_000);
            if(!InterruptEnabled || (Registers[0x19] & 4) == 0)
            {
                IRQ.Set(!ActiveHigh);
            }
        }

        private void Sample(ulong time, bool angular)
        {
            var channels = angular ? Gyro : Accel;
            var sensitivity = angular ? gyroScale[Registers[0x1c] >> 4] * 180 / Math.PI
                : accelScale[Registers[0x1b] >> 4] / 9.80665;
            for(var axis = 0; axis < 3; axis++)
            {
                Axis(2 * axis + (angular ? 6 : 0), Counts(Measurement(channels[axis], time) * sensitivity), true);
            }
            if(!InterruptEnabled)
            {
                return;
            }
            Registers[0x19] |= 4;
            IRQ.Set(ActiveHigh);
            if((Registers[0x18] & 2) == 0)
            {
                var ticket = ++pulse;
                Machine.ScheduleAction(TimeInterval.FromMicroseconds(8), _ =>
                {
                    if(pulse == ticket)
                    {
                        IRQ.Set(!ActiveHigh);
                    }
                });
            }
        }

        private static readonly double[] rates =
            { 0, 0, 0, 6400, 3200, 1600, 800, 400, 200, 100, 50, 25, 12.5, 6.25, 3.125, 1.5625 };
        private static readonly double[] accelScale = { 1024, 2048, 4096, 8192, 16384 };
        private static readonly double[] gyroScale = { 8.2, 16.4, 32.8, 65.5, 131, 262, 524.3, 1048.6, 2097.2 };
        private readonly PeriodicSample accel;
        private readonly PeriodicSample gyro;
        private ulong pulse;
    }
}
