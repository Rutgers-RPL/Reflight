using System;

using Antmicro.Renode.Core;
using Antmicro.Renode.Exceptions;
using Antmicro.Renode.Peripherals;
using Antmicro.Renode.Peripherals.SPI;

namespace Antmicro.Renode.Peripherals.Reflight
{
    public sealed class MS5611 : FlightSensor, ISPIPeripheral
    {
        public MS5611(IMachine machine) : base(machine, Pressure, Temperature)
        {
            prom[7] = Crc4();
            Reset();
        }

        public override void Reset()
        {
            pending = false;
            resetUntil = 0;
            adc = 0;
            lastTemperatureAdc = null;
            FinishTransmission();
        }

        public void FinishTransmission()
        {
            command = null;
            bytesLeft = 0;
        }

        public byte Transmit(byte data)
        {
            if(command.HasValue)
            {
                if(bytesLeft == 0)
                {
                    return 0;
                }
                bytesLeft--;
                return (byte)(response >> (8 * bytesLeft));
            }
            command = data;
            var now = Now;
            Refresh(now);
            if(data == 0x1e)
            {
                Reset();
                command = data;
                resetUntil = now + 2_800_000;
                return 0;
            }
            if(now < resetUntil)
            {
                return 0;
            }
            if(data == 0x00)
            {
                response = pending ? 0 : adc;
                bytesLeft = 3;
                adc = 0;
            }
            else if(data >= 0xa0 && data <= 0xae && (data & 1) == 0)
            {
                response = prom[(data - 0xa0) / 2];
                bytesLeft = 2;
            }
            else if(((data & 0xf0) == 0x40 || (data & 0xf0) == 0x50) && (data & 15) <= 8 && (data & 1) == 0)
            {
                if(!pending)
                {
                    pending = true;
                    measureTemperature = (data & 0xf0) == 0x50;
                    sampleTime = now;
                    readyAt = now + delays[(data & 15) / 2];
                    adc = 0;
                }
            }
            return 0;
        }

        private void Refresh(ulong now)
        {
            if(!pending || now < readyAt)
            {
                return;
            }
            pending = false;
            var temperature = Measurement("temperature", sampleTime, 293.15);
            if(temperature < 233.15 || temperature > 358.15)
            {
                throw new RecoverableException("MS5611 temperature must be within 233.15-358.15 K");
            }
            int TemperatureFor(int value) => Compensate(value).Temperature;
            if(measureTemperature || !lastTemperatureAdc.HasValue)
            {
                adc = Nearest((int)Math.Round((temperature - 273.15) * 100), value => TemperatureFor(value));
            }
            if(measureTemperature)
            {
                lastTemperatureAdc = adc;
                return;
            }

            var pressure = Measurement("pressure", sampleTime, 101325);
            if(pressure < 1000 || pressure > 120000)
            {
                throw new RecoverableException("MS5611 pressure must be within 1000-120000 Pa");
            }
            var compensation = Compensate(lastTemperatureAdc ?? adc);
            if(compensation.Sensitivity <= 0)
            {
                throw new RecoverableException("MS5611 PROM gives nonpositive sensitivity");
            }
            long PressureFor(int value) => ((value * compensation.Sensitivity / (1L << 21))
                - compensation.Offset) / (1L << 15);
            adc = Nearest((long)Math.Round(pressure), PressureFor);
        }

        private int Crc4()
        {
            var remainder = 0;
            for(var i = 0; i < 16; i++)
            {
                remainder ^= (prom[i / 2] >> (i % 2 == 0 ? 8 : 0)) & 255;
                for(var bit = 0; bit < 8; bit++)
                {
                    remainder = ((remainder << 1) ^ ((remainder & 0x8000) != 0 ? 0x3000 : 0)) & 0xffff;
                }
            }
            return remainder >> 12;
        }

        private (int Temperature, long Offset, long Sensitivity) Compensate(int d2)
        {
            var dt = (long)d2 - prom[5] * 256L;
            var temperature = 2000L + dt * prom[6] / (1L << 23);
            var offset = prom[2] * (1L << 16) + prom[4] * dt / 128;
            var sensitivity = prom[1] * (1L << 15) + prom[3] * dt / 256;
            if(temperature < 2000)
            {
                var diff = temperature - 2000;
                var cold = temperature + 1500;
                offset -= 5 * diff * diff / 2;
                sensitivity -= 5 * diff * diff / 4;
                if(temperature < -1500)
                {
                    offset -= 7 * cold * cold;
                    sensitivity -= 11 * cold * cold / 2;
                }
                temperature -= dt * dt / (1L << 31);
            }
            return ((int)temperature, offset, sensitivity);
        }

        private static int Nearest(long target, Func<int, long> evaluate)
        {
            var low = 0;
            var high = 0xffffff;
            if(target < evaluate(low) || target > evaluate(high))
            {
                throw new RecoverableException("MS5611 target cannot be represented with this PROM");
            }
            while(low < high)
            {
                var middle = (low + high) / 2;
                if(evaluate(middle) < target)
                {
                    low = middle + 1;
                }
                else
                {
                    high = middle;
                }
            }
            return low > 0 && Math.Abs(evaluate(low - 1) - target) <= Math.Abs(evaluate(low) - target)
                ? low - 1 : low;
        }

        private static readonly ulong[] delays = { 600_000, 1_170_000, 2_280_000, 4_540_000, 9_040_000 };
        private readonly int[] prom = { 0, 40127, 36924, 23317, 23282, 33464, 28312, 0 };
        private byte? command;
        private int? lastTemperatureAdc;
        private int response;
        private int bytesLeft;
        private int adc;
        private bool pending;
        private bool measureTemperature;
        private ulong readyAt;
        private ulong sampleTime;
        private ulong resetUntil;
    }
}
