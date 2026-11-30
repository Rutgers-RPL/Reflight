using System;

using Antmicro.Renode.Core;
using Antmicro.Renode.Peripherals.SPI;

namespace Antmicro.Renode.Peripherals.Reflight
{
    public abstract class RegisterSensor : FlightSensor, ISPIPeripheral
    {
        protected RegisterSensor(IMachine machine, bool startupRead, bool dummyRead, params string[][] groups)
            : base(machine, groups)
        {
            this.startupRead = startupRead;
            this.dummyRead = dummyRead;
            IRQ = new GPIO();
        }

        public GPIO IRQ { get; }

        public override void Reset()
        {
            Array.Clear(Registers, 0, Registers.Length);
            address = -1;
            spiReady = !startupRead;
            clocks = 0;
            burst = false;
            dummy = false;
            read = false;
            writeAddress = false;
        }

        public byte Transmit(byte value)
        {
            clocks++;
            if(address < 0)
            {
                read = (value & 0x80) != 0;
                address = value & 0x7f;
                dummy = read && dummyRead;
                return 0;
            }
            if(!spiReady)
            {
                return 0;
            }
            if(read)
            {
                if(dummy)
                {
                    dummy = false;
                    return 0;
                }
                return ReadBurstByte(address++);
            }
            if(writeAddress)
            {
                address = value & 0x7f;
                writeAddress = false;
            }
            else
            {
                WriteRegister(address++, value);
                writeAddress = WritesInAddressPairs;
            }
            return 0;
        }

        public virtual void FinishTransmission()
        {
            if(startupRead && read && clocks >= 2)
            {
                spiReady = true;
            }
            address = -1;
            clocks = 0;
            read = false;
            writeAddress = false;
            EndReadBurst();
        }

        protected void EndReadBurst()
        {
            burst = false;
        }

        protected byte ReadBurstByte(int location)
        {
            if(!burst)
            {
                Refresh(Now);
                Array.Copy(Registers, readSnapshot, Registers.Length);
                burst = true;
            }
            var index = location & 0x7f;
            AfterRead(index);
            return readSnapshot[index];
        }

        protected virtual bool WritesInAddressPairs => false;

        protected virtual void AfterRead(int location) { }

        protected abstract void Refresh(ulong now);

        protected abstract void WriteRegister(int location, byte value);

        protected void Axis(int location, int raw, bool bigEndian)
        {
            Registers[location + (bigEndian ? 1 : 0)] = (byte)raw;
            Registers[location + (bigEndian ? 0 : 1)] = (byte)(raw >> 8);
        }

        protected readonly byte[] Registers = new byte[128];
        private readonly byte[] readSnapshot = new byte[128];
        private readonly bool startupRead;
        private readonly bool dummyRead;
        private int address;
        private int clocks;
        private bool spiReady;
        private bool read;
        private bool dummy;
        private bool burst;
        private bool writeAddress;
    }
}
