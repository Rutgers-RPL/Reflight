using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Runtime.CompilerServices;

using Antmicro.Renode.Core;
using Antmicro.Renode.Exceptions;
using Antmicro.Renode.Peripherals;
using Antmicro.Renode.Time;

namespace Antmicro.Renode.Peripherals.Reflight
{
    public abstract class FlightSensor : IPeripheral
    {
        protected FlightSensor(IMachine machine, params string[][] groups)
        {
            Machine = machine;
            this.groups = groups;
            channels = new HashSet<string>(groups.SelectMany(group => group), StringComparer.Ordinal);
        }

        public abstract void Reset();

        public void SetFlightSeed(int seed, string instanceName)
        {
            unchecked
            {
                instanceSeed = (ulong)(uint)seed;
                foreach(var character in instanceName)
                {
                    instanceSeed = (instanceSeed ^ character) * 1099511628211UL;
                }
            }
        }

        public void LoadFlightTable(string path)
        {
            var tables = machineTables.GetOrCreateValue(Machine);
            if(!tables.TryGetValue(path, out table))
            {
                table = new FlightTable(path);
                tables.Add(path, table);
            }
            mapping.Clear();
        }

        public void MapFlightColumn(string channel, int column)
        {
            CheckChannel(channel);
            if(table == null || column < 0 || column >= table.Width)
            {
                throw new RecoverableException("Invalid flight table column for " + channel);
            }
            mapping[channel] = column;
        }

        public void SetFlightAdjustment(string channel, string bias, string noise)
        {
            CheckChannel(channel);
            if(!double.TryParse(bias, NumberStyles.Float, CultureInfo.InvariantCulture, out var offset)
                || !double.TryParse(noise, NumberStyles.Float, CultureInfo.InvariantCulture, out var spread)
                || !double.IsFinite(offset) || !double.IsFinite(spread) || spread < 0)
            {
                throw new RecoverableException("Invalid flight adjustment for " + channel);
            }
            adjustments[channel] = Tuple.Create(offset, spread);
        }

        public void ValidateFlightInput()
        {
            foreach(var group in groups)
            {
                if(group.Any(mapping.ContainsKey) && !group.All(mapping.ContainsKey))
                {
                    throw new RecoverableException("Complete flight channel group required: " + string.Join(", ", group));
                }
            }
        }

        protected ulong Now
        {
            get
            {
                if(Machine.SystemBus.TryGetCurrentCPU(out var cpu))
                {
                    cpu.SyncTime();
                }
                return Machine.ElapsedVirtualTime.TimeElapsed.TotalNanoseconds;
            }
        }

        protected double Measurement(string channel, ulong sampleTime, double baseline = 0)
        {
            var value = mapping.TryGetValue(channel, out var index) ? table.At(sampleTime, index) : baseline;
            if(adjustments.TryGetValue(channel, out var adjustment))
            {
                value += adjustment.Item1;
                if(adjustment.Item2 != 0)
                {
                    value += adjustment.Item2 * Gaussian(channel, sampleTime);
                }
            }
            if(!double.IsFinite(value))
            {
                throw new RecoverableException("Nonfinite flight measurement: " + channel);
            }
            return value;
        }

        protected static int Counts(double value)
        {
            return (int)Math.Round(Math.Clamp(value, short.MinValue, short.MaxValue));
        }

        private void CheckChannel(string channel)
        {
            if(!channels.Contains(channel))
            {
                throw new RecoverableException(GetType().Name + " does not support flight channel " + channel);
            }
        }

        private double Gaussian(string channel, ulong sampleTime)
        {
            // Seed by instance, channel and absolute sample time so polling does
            // not change the noise and two instances do not share RNG state.
            unchecked
            {
                var seed = instanceSeed ^ sampleTime;
                foreach(var character in channel)
                {
                    seed = (seed ^ character) * 1099511628211UL;
                }
                var first = ((Mix(seed) >> 11) + 1) / 9007199254740992.0;
                var second = (Mix(seed + 0x9e3779b97f4a7c15UL) >> 11) / 9007199254740992.0;
                return Math.Sqrt(-2 * Math.Log(first)) * Math.Cos(2 * Math.PI * second);
            }
        }

        private static ulong Mix(ulong value)
        {
            unchecked
            {
                value = (value ^ (value >> 30)) * 0xbf58476d1ce4e5b9UL;
                value = (value ^ (value >> 27)) * 0x94d049bb133111ebUL;
                return value ^ (value >> 31);
            }
        }

        protected readonly IMachine Machine;
        protected static readonly string[] Accel = { "accel_x", "accel_y", "accel_z" };
        protected static readonly string[] Gyro = { "gyro_x", "gyro_y", "gyro_z" };
        protected static readonly string[] Pressure = { "pressure" };
        protected static readonly string[] Temperature = { "temperature" };

        private static readonly ConditionalWeakTable<IMachine, Dictionary<string, FlightTable>> machineTables =
            new ConditionalWeakTable<IMachine, Dictionary<string, FlightTable>>();
        private readonly string[][] groups;
        private readonly HashSet<string> channels;
        private readonly Dictionary<string, int> mapping = new Dictionary<string, int>();
        private readonly Dictionary<string, Tuple<double, double>> adjustments = new Dictionary<string, Tuple<double, double>>();
        private FlightTable table;
        private ulong instanceSeed;
    }

    internal sealed class FlightTable
    {
        public FlightTable(string path)
        {
            try
            {
                var timestamps = new List<ulong>();
                var measurements = new List<double[]>();
                foreach(var line in File.ReadLines(path))
                {
                    var fields = line.Split(',');
                    timestamps.Add(ulong.Parse(fields[0], CultureInfo.InvariantCulture));
                    measurements.Add(fields.Skip(1)
                        .Select(value => double.Parse(value, CultureInfo.InvariantCulture)).ToArray());
                }
                times = timestamps.ToArray();
                values = measurements.ToArray();
            }
            catch(Exception e) when(e is IOException || e is UnauthorizedAccessException || e is FormatException || e is OverflowException)
            {
                throw new RecoverableException("Could not read flight table " + path + ": " + e.Message);
            }
            if(times.Length == 0)
            {
                throw new RecoverableException("Flight table is empty: " + path);
            }
        }

        public int Width => values[0].Length;

        public double At(ulong time, int column)
        {
            var right = Array.BinarySearch(times, time);
            if(right >= 0)
            {
                return values[right][column];
            }
            right = ~right;
            if(right == times.Length)
            {
                return values[right - 1][column];
            }
            if(right == 0)
            {
                return values[0][column];
            }
            var left = right - 1;
            var ratio = (double)(time - times[left]) / (times[right] - times[left]);
            return (1 - ratio) * values[left][column] + ratio * values[right][column];
        }

        private readonly ulong[] times;
        private readonly double[][] values;
    }

    internal sealed class PeriodicSample
    {
        public PeriodicSample(IMachine machine, Action<ulong> sample)
        {
            this.machine = machine;
            this.sample = sample;
        }

        public void Reset()
        {
            generation++;
            rate = 0;
            scheduledRate = 0;
            interrupt = false;
        }

        public void Configure(ulong now, double rate, bool interrupt, ulong startupDelay = 0)
        {
            if(this.rate != rate)
            {
                var starting = this.rate == 0 && rate > 0;
                this.rate = rate;
                origin = now;
                var first = starting ? (ulong)Math.Ceiling(startupDelay * rate / Nanoseconds) : 1;
                last = Math.Max(1UL, first) - 1;
            }
            if(this.interrupt == interrupt && scheduledRate == rate)
            {
                return;
            }
            this.interrupt = interrupt;
            scheduledRate = rate;
            generation++;
            if(interrupt && rate > 0)
            {
                var next = (ulong)Math.Floor((now - origin) * rate / Nanoseconds) + 1;
                Schedule(now, Math.Max(next, last + 1));
            }
        }

        public void Refresh(ulong now)
        {
            if(rate <= 0 || now < origin)
            {
                return;
            }
            var next = (ulong)Math.Floor((now - origin) * rate / Nanoseconds);
            if(next > 0 && SampleTime(next) > now)
            {
                next--;
            }
            if(next > last)
            {
                last = next;
                sample(SampleTime(next));
            }
        }

        private ulong SampleTime(ulong index)
        {
            return origin + (ulong)Math.Ceiling(index * Nanoseconds / rate);
        }

        private void Schedule(ulong now, ulong index)
        {
            var ticket = generation;
            var target = SampleTime(index);
            var delay = target > now ? target - now : 1;
            machine.ScheduleAction(TimeInterval.FromNanoseconds(delay), _ =>
            {
                if(ticket != generation)
                {
                    return;
                }
                if(index > last)
                {
                    last = index;
                    sample(target);
                }
                Schedule(machine.ElapsedVirtualTime.TimeElapsed.TotalNanoseconds, index + 1);
            });
        }

        private const double Nanoseconds = 1_000_000_000;
        private readonly IMachine machine;
        private readonly Action<ulong> sample;
        private ulong origin;
        private ulong last;
        private ulong generation;
        private double rate;
        private double scheduledRate;
        private bool interrupt;
    }
}
