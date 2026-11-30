using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;

using Antmicro.Renode.Core;
using Antmicro.Renode.Exceptions;
using Antmicro.Renode.Peripherals.Miscellaneous;
using Antmicro.Renode.Peripherals.UART;
using Antmicro.Renode.Time;

namespace Antmicro.Renode.Peripherals.Reflight
{
    public static class MonitorSupport
    {
        public static void ReflightRunForNanoseconds(this Emulation emulation, ulong nanoseconds)
        {
            if(nanoseconds != 0)
            {
                emulation.RunFor(TimeInterval.FromNanoseconds(nanoseconds));
            }
            Console.WriteLine("REFLIGHT_ELAPSED_NS={0}", emulation.MasterTimeSource.ElapsedVirtualTime.TotalNanoseconds);
        }

        public static void ReflightCaptureUart(this Machine machine, string peripheral, string path)
        {
            var uart = machine[peripheral] as IUART;
            if(uart == null)
            {
                throw new RecoverableException(peripheral + " is not a UART");
            }
            var stream = File.CreateText(path);
            Action<byte> capture = value => stream.WriteLine(Nanoseconds(machine));
            uart.CharReceived += capture;
            cleanup.Add(() =>
            {
                uart.CharReceived -= capture;
                stream.Dispose();
            });
        }

        public static void ReflightOpenGpioCapture(this Machine machine, string path)
        {
            gpioStream = File.CreateText(path);
            cleanup.Add(() => gpioStream.Dispose());
        }

        public static void ReflightCaptureGpio(this Machine machine, string peripheral, int index)
        {
            var led = machine[peripheral] as LED;
            if(led == null || gpioStream == null)
            {
                throw new RecoverableException(peripheral + " is not a named GPIO tap");
            }
            var stream = gpioStream;
            void Capture(ILed source, bool level)
            {
                stream.WriteLine("{0},{1},{2}", Nanoseconds(machine), index, level ? 1 : 0);
            }
            led.StateChanged += Capture;
            cleanup.Add(() => led.StateChanged -= Capture);
        }

        public static void ReflightCloseCaptures(this Machine machine)
        {
            for(var index = cleanup.Count - 1; index >= 0; index--)
            {
                cleanup[index]();
            }
            cleanup.Clear();
            gpioStream = null;
        }

        private static string Nanoseconds(Machine machine)
        {
            var now = TimeDomainsManager.Instance.TryGetVirtualTimeStamp(out var timestamp)
                ? timestamp.TimeElapsed : machine.ElapsedVirtualTime.TimeElapsed;
            return now.TotalNanoseconds.ToString(CultureInfo.InvariantCulture);
        }

        private static readonly List<Action> cleanup = new List<Action>();
        private static StreamWriter gpioStream;
    }
}
