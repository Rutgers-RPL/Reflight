using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;

using Antmicro.Renode.Core;
using Antmicro.Renode.Exceptions;
using Antmicro.Renode.Peripherals;
using Antmicro.Renode.Peripherals.SPI;

namespace Antmicro.Renode.Peripherals.Reflight
{
    public sealed class W25N01KV : SpiNand
    {
        public W25N01KV(IMachine machine) : base(machine, true, new byte[] { 0xef, 0xae, 0x21 }) { }
    }

    public sealed class GD5F1GQ5UExxH : SpiNand
    {
        public GD5F1GQ5UExxH(IMachine machine) : base(machine, false, new byte[] { 0xc8, 0x31 }) { }
    }

    public sealed class GD5F1GQ5RExxH : SpiNand
    {
        public GD5F1GQ5RExxH(IMachine machine) : base(machine, false, new byte[] { 0xc8, 0x21 }) { }
    }

    // Winbond W25N01KV Rev H §§7-8 and GigaDevice GD5F1GQ5 Rev 1.4 §§6-12.
    public abstract class SpiNand : ISPIPeripheral
    {
        protected SpiNand(IMachine machine, bool winbond, byte[] id)
        {
            this.machine = machine;
            this.winbond = winbond;
            this.id = id;
            cache = new byte[MainSize + (winbond ? 96 : 64)];
            erased = new byte[cache.Length];
            Array.Fill(erased, (byte)0xff);
            frame = new byte[cache.Length + 3];
            Reset();
        }

        public void ValidateFlash() { }

        public void LoadMainArray(string path)
        {
            using(var stream = File.OpenRead(path))
            {
                if(stream.Length != (long)PageCount * MainSize)
                {
                    throw new RecoverableException("Expected a 128 MiB main-array image");
                }

                var imported = new Dictionary<int, byte[]>();
                var content = new byte[MainSize];
                for(var row = 0; row < PageCount; row++)
                {
                    var position = 0;
                    while(position < content.Length)
                    {
                        var count = stream.Read(content, position, content.Length - position);
                        if(count == 0)
                        {
                            throw new RecoverableException("Main-array image ended before its last page");
                        }
                        position += count;
                    }
                    if(!content.AsSpan().SequenceEqual(erased.AsSpan(0, MainSize)))
                    {
                        var page = (byte[])erased.Clone();
                        content.CopyTo(page, 0);
                        imported.Add(row, page);
                    }
                }
                pages = imported;
            }
            Reset();
        }

        public void ExportMainArray(string path)
        {
            Update();
            using(var stream = File.Create(path))
            {
                for(var row = 0; row < PageCount; row++)
                {
                    stream.Write(ReadPage(row), 0, MainSize);
                }
            }
        }

        public void Reset()
        {
            pending = null;
            count = 0;
            writeEnabled = false;
            resetEnabled = false;
            failures = 0;
            PowerOnFeatures();
        }

        public byte Transmit(byte value)
        {
            Update();
            var position = count++;
            if(position == 0)
            {
                var opcode = value;
                if(winbond && (value == 0x05 || value == 0x01))
                {
                    opcode = value == 0x05 ? (byte)0x0f : (byte)0x1f;
                }
                frame[0] = opcode;
                ignored = pending != null && !(opcode == 0x0f || opcode == 0xff || opcode == 0x66
                    || opcode == 0x99 || (winbond && opcode == 0x9f));
                if(!ignored && !commands.Contains(opcode))
                {
                    ignored = true;
                    throw new RecoverableException(string.Format("Unsupported SPI NAND opcode 0x{0:X2}", value));
                }
                return 0xff;
            }
            if(ignored)
            {
                return 0xff;
            }
            if(position < frame.Length)
            {
                frame[position] = value;
            }
            switch(frame[0])
            {
            case 0x9f when position >= 2:
                var offset = position - 2;
                return offset < id.Length ? id[offset] : (byte)0xff;
            case 0x0f when position >= 2:
                return ReadFeature(frame[1]);
            case 0x03 when position >= 4:
            case 0x0b when position >= 4:
                var column = Column() + position - 4;
                return column < cache.Length ? cache[column] : (byte)0xff;
            default:
                return 0xff;
            }
        }

        public void FinishTransmission()
        {
            if(count == 0)
            {
                return;
            }
            var size = count;
            count = 0;
            if(ignored)
            {
                return;
            }
            Update();
            Commit(frame[0], size);
        }

        private void Commit(byte opcode, int size)
        {
            var armed = resetEnabled;
            resetEnabled = false;
            switch(opcode)
            {
            case 0x66 when size == 1:
                resetEnabled = true;
                break;
            case 0xff when size == 1:
            case 0x99 when size == 1 && armed:
                var wasBusy = pending != null;
                pending = null;
                writeEnabled = false;
                failures = 0;
                if(opcode == 0x99)
                {
                    PowerOnFeatures();
                }
                Start(winbond && !wasBusy ? 10 : 500, () => { });
                break;
            case 0x06 when size == 1:
                writeEnabled = true;
                break;
            case 0x04 when size == 1:
                writeEnabled = false;
                break;
            case 0x1f when size == 3:
                WriteFeature(frame[1], frame[2]);
                break;
            case 0x02 when size >= 4:
            case 0x84 when size >= 4:
                if(winbond && !writeEnabled)
                {
                    break;
                }
                var column = Column();
                if(opcode == 0x02)
                {
                    erased.CopyTo(cache, 0);
                }
                Array.Copy(frame, 3, cache, column, Math.Min(size - 3, cache.Length - column));
                break;
            case 0x13 when size == 4:
                var row = Row();
                if(winbond)
                {
                    writeEnabled = false;
                }
                else
                {
                    selectedRow = row;
                }
                Start((configuration & 0x10) != 0 ? 45 : 25, () => ReadPage(row).CopyTo(cache, 0));
                break;
            case 0x10 when size == 4 && writeEnabled:
            case 0xd8 when size == 4 && writeEnabled:
                ModifyArray(opcode, Row());
                break;
            }
        }

        private int Column()
        {
            var value = ((frame[1] << 8) | frame[2]) & 0xfff;
            if(value >= cache.Length)
            {
                throw new RecoverableException("SPI NAND column outside page: " + value);
            }
            return value;
        }

        private int Row()
        {
            var value = (frame[2] << 8) | frame[3];
            if(!winbond && frame[1] != 0)
            {
                throw new RecoverableException("GigaDevice SPI NAND row outside the array");
            }
            return value;
        }

        private void ModifyArray(byte opcode, int row)
        {
            var program = opcode == 0x10;
            var delay = program ? (winbond ? 250 : ((configuration & 0x10) != 0 ? 400 : 300))
                : (winbond ? 2000 : 3000);
            var failure = program ? 8 : 4;
            var protectedRow = IsProtected(row);
            if(!winbond)
            {
                selectedRow = row;
            }
            if(!winbond || !protectedRow)
            {
                failures &= ~failure;
            }
            if(protectedRow)
            {
                if(winbond)
                {
                    Start(delay, () =>
                    {
                        failures |= failure;
                        writeEnabled = false;
                    });
                }
                else
                {
                    failures |= failure;
                    writeEnabled = false;
                }
                return;
            }

            if(program)
            {
                var data = (byte[])cache.Clone();
                if(winbond && (configuration & 0x10) != 0)
                {
                    Array.Fill(data, (byte)0xff, 0x840, 32);
                }
                Start(delay, () =>
                {
                    var page = (byte[])ReadPage(row).Clone();
                    for(var index = 0; index < page.Length; index++)
                    {
                        page[index] &= data[index];
                    }
                    if(!page.AsSpan().SequenceEqual(erased))
                    {
                        pages[row] = page;
                    }
                    writeEnabled = false;
                });
            }
            else
            {
                Start(delay, () =>
                {
                    var start = row / PagesPerBlock * PagesPerBlock;
                    for(var i = start; i < start + PagesPerBlock; i++)
                    {
                        pages.Remove(i);
                    }
                    writeEnabled = false;
                });
            }
        }

        private void PowerOnFeatures()
        {
            protection = winbond ? (byte)0x7c : (byte)0x38;
            configuration = winbond ? (byte)0x19 : (byte)0x10;
            selectedRow = 0;
            driver = 0;
            detectionThreshold = 0x30;
            (winbond ? erased : ReadPage(0)).CopyTo(cache, 0);
        }

        private byte ReadFeature(byte address)
        {
            switch(NormalizeFeature(address))
            {
            case 0xa0: return protection;
            case 0xb0: return configuration;
            case 0xc0: return (byte)(failures | (writeEnabled ? 2 : 0) | (pending != null ? 1 : 0));
            case 0xd0 when !winbond: return driver;
            case 0xf0 when !winbond: return IsProtected(selectedRow) ? (byte)8 : (byte)0;
            case 0x10 when winbond: return detectionThreshold;
            case 0x20 when winbond:
            case 0x30 when winbond:
            case 0x40 when winbond:
            case 0x50 when winbond:
                return 0;
            default:
                throw new RecoverableException(string.Format("Unsupported SPI NAND feature 0x{0:X2}", address));
            }
        }

        private void WriteFeature(byte address, byte value)
        {
            switch(NormalizeFeature(address))
            {
            case 0xa0:
                if(winbond && (protection & 0x81) != 1)
                {
                    protection = value;
                }
                else if(!winbond && (configuration & 8) == 0)
                {
                    protection = (byte)(value & 0xbe);
                }
                break;
            case 0xb0:
                if((value & (winbond ? 0xe0 : 0xc0)) != 0)
                {
                    throw new RecoverableException("Unsupported SPI NAND OTP or feature lock mode");
                }
                configuration = winbond ? (byte)((value & 0x17) | 8)
                    : (byte)((value & 0x19) | (configuration & 8));
                break;
            case 0xd0 when !winbond:
                driver = (byte)(value & 0x60);
                break;
            case 0x10 when winbond:
                var threshold = (value >> 4) & 7;
                if(threshold < 1 || threshold > 3)
                {
                    throw new RecoverableException("Unsupported Winbond ECC detection threshold");
                }
                detectionThreshold = (byte)(value & 0x70);
                break;
            default:
                ReadFeature(address);
                break;
            }
        }

        private int NormalizeFeature(byte address) => winbond && address >= 0xa0 ? address & 0xf0 : address;

        private bool IsProtected(int row)
        {
            var bp = (protection >> 3) & (winbond ? 15 : 7);
            if(bp == 0 || bp >= (winbond ? 10 : 7))
            {
                return bp != 0;
            }
            var block = row / PagesPerBlock;
            var complement = !winbond && (protection & 2) != 0;
            if(complement && bp == 6)
            {
                return block == 0;
            }
            var blocks = 1 << (winbond ? bp : bp + 3);
            var inside = (protection & 4) != 0 ? block < blocks : block >= 1024 - blocks;
            return inside != complement;
        }

        private byte[] ReadPage(int row) => pages.TryGetValue(row, out var page) ? page : erased;

        private void Start(int microseconds, Action complete)
        {
            busyUntil = Now() + 1000UL * (ulong)microseconds;
            pending = complete;
        }

        private void Update()
        {
            if(pending != null && Now() >= busyUntil)
            {
                var complete = pending;
                pending = null;
                complete();
            }
        }

        private ulong Now()
        {
            if(machine.SystemBus.TryGetCurrentCPU(out var cpu))
            {
                cpu.SyncTime();
            }
            return machine.ElapsedVirtualTime.TimeElapsed.TotalNanoseconds;
        }

        private const int MainSize = 2048;
        private const int PagesPerBlock = 64;
        private const int PageCount = 1024 * PagesPerBlock;
        private static readonly byte[] commands =
            { 0x9f, 0x0f, 0x1f, 0x06, 0x04, 0xff, 0x66, 0x99, 0x13, 0x03, 0x0b, 0x02, 0x84, 0x10, 0xd8 };
        private readonly IMachine machine;
        private readonly bool winbond;
        private readonly byte[] id;
        private readonly byte[] cache;
        private readonly byte[] erased;
        private readonly byte[] frame;
        private Dictionary<int, byte[]> pages = new Dictionary<int, byte[]>();
        private Action pending;
        private ulong busyUntil;
        private bool writeEnabled;
        private bool resetEnabled;
        private bool ignored;
        private int count;
        private int failures;
        private int selectedRow;
        private byte protection;
        private byte configuration;
        private byte driver;
        private byte detectionThreshold;
    }
}
