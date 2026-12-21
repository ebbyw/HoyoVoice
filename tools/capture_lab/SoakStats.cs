using System.ComponentModel;
using System.Diagnostics;
using System.Runtime.InteropServices;

// Aggregate controller process counters only. The snapshot holds no history
// of frames, speech, recognized text, window names or other processes.
sealed class SoakStats
{
    internal readonly record struct Counters(long Bytes, int Handles, uint Gdi, uint User, double CpuMs);

    [DllImport("user32.dll", SetLastError = true)]
    static extern uint GetGuiResources(nint process, uint flags);

    static uint GuiCount(nint handle, uint flags)
    {
        uint value = GetGuiResources(handle, flags);
        int error = Marshal.GetLastPInvokeError();
        if (value == 0 && error != 0)
            throw new Win32Exception(error);
        return value;
    }

    static Counters Read()
    {
        using var process = Process.GetCurrentProcess();
        var handle = process.Handle;
        return new(process.PrivateMemorySize64, process.HandleCount, GuiCount(handle, 0),
            GuiCount(handle, 1), process.TotalProcessorTime.TotalMilliseconds);
    }

    readonly Func<long> clock;
    readonly Func<Counters> read;
    Counters first, peak, last;
    long started, nextPoll, lastAt;
    long samples, missed;
    double peakCpu;

    public SoakStats() : this(() => Environment.TickCount64, Read) { }

    internal SoakStats(Func<long> clock, Func<Counters> read)
    {
        this.clock = clock;
        this.read = read;
        Poll();
    }

    public void Poll(bool final = false)
    {
        long now = clock();
        if (!final && now < nextPoll) return;
        nextPoll = now + 5000;
        Counters current;
        try { current = read(); }
        catch (Exception ex) when (ex is Win32Exception or InvalidOperationException
            or PlatformNotSupportedException or DllNotFoundException or EntryPointNotFoundException)
        {
            // Missing optional telemetry should never interrupt the capture checks.
            missed++;
            return;
        }

        if (samples == 0)
        {
            started = now;
            first = current;
        }
        else if (now - lastAt >= 5000)
        {
            // A short final interval magnifies process CPU timer quantization.
            peakCpu = Math.Max(peakCpu, 100 * (current.CpuMs - last.CpuMs) / (now - lastAt));
        }
        peak = new(Math.Max(peak.Bytes, current.Bytes), Math.Max(peak.Handles, current.Handles),
            Math.Max(peak.Gdi, current.Gdi), Math.Max(peak.User, current.User), current.CpuMs);
        last = current;
        lastAt = now;
        samples++;
    }

    public string Summary
    {
        get
        {
            if (samples == 0) return $"Controller telemetry unavailable. Missed {missed}.";
            long elapsed = lastAt - started;
            string cpu = elapsed < 5000 ? "warming up" :
                FormattableString.Invariant($"mean {100 * (last.CpuMs - first.CpuMs) / elapsed:F1}%, peak {peakCpu:F1}%");
            return $"Controller {elapsed / 1000} s, {samples} samples, {missed} missed. CPU (one core) {cpu}.\r\n" +
                FormattableString.Invariant($"Start/peak/latest: private MiB {first.Bytes / 1048576d:F1}/{peak.Bytes / 1048576d:F1}/{last.Bytes / 1048576d:F1}, ") +
                $"handles {first.Handles}/{peak.Handles}/{last.Handles}, GDI {first.Gdi}/{peak.Gdi}/{last.Gdi}, USER {first.User}/{peak.User}/{last.User}.";
        }
    }
}
