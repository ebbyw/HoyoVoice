using System.Diagnostics;
using System.Globalization;
using System.Threading.Channels;

// Runs alongside OCR. Never wait on the Python worker in a WASAPI callback.
sealed class VadBenchmark : IDisposable
{
    const int BlockSize = 6144; // 32 ms of 48 kHz stereo PCM16
    const int Warmup = 32;     // live._tail_audio discards this many scores
    readonly Channel<(byte[] Pcm, long Sent)> queue =
        Channel.CreateBounded<(byte[], long)>(16);
    readonly Process worker = Process.Start(new ProcessStartInfo(
        Path.GetFullPath(@".venv\Scripts\python.exe"), "-I tools/capture_lab/lab_vad.py")
    {
        UseShellExecute = false, CreateNoWindow = true,
        RedirectStandardInput = true, RedirectStandardOutput = true
    }) ?? throw new IOException();
    byte[] block = new byte[BlockSize];
    int used;
    volatile bool overflow;
    Task? pump;
    readonly object gate = new();
    long first, count;
    double sum, worst, peak, elapsed;

    public async Task Ready(CancellationToken token)
    {
        if (await worker.StandardOutput.ReadLineAsync(token) != "ready")
            throw new InvalidDataException("VAD unavailable. Check tools/silero_vad.onnx.");
        pump = Task.Run(Pump);
    }

    public void Accept(ReadOnlySpan<byte> bytes, bool silent)
    {
        while (!bytes.IsEmpty && !overflow)
        {
            int take = Math.Min(bytes.Length, BlockSize - used);
            var dest = block.AsSpan(used, take);
            if (silent) dest.Clear();
            else bytes[..take].CopyTo(dest);
            bytes = bytes[take..];
            used += take;
            if (used != BlockSize) continue;
            overflow = !queue.Writer.TryWrite((block, Stopwatch.GetTimestamp()));
            block = new byte[BlockSize];
            used = 0;
        }
    }

    async Task Pump()
    {
        var input = worker.StandardInput.BaseStream;
        await foreach (var (pcm, sent) in queue.Reader.ReadAllAsync())
        {
            await input.WriteAsync(pcm);
            await input.FlushAsync();
            var line = await worker.StandardOutput.ReadLineAsync();
            if (!double.TryParse(line, NumberStyles.Float, CultureInfo.InvariantCulture, out var score)
                || !double.IsFinite(score) || score < 0 || score > 1)
                throw new InvalidDataException("Invalid VAD score.");
            lock (gate)
            {
                if (count == 0) first = sent;
                double ms = Stopwatch.GetElapsedTime(sent).TotalMilliseconds;
                elapsed = Stopwatch.GetElapsedTime(first).TotalSeconds + 0.032;
                sum += ms;
                worst = Math.Max(worst, ms);
                if (++count > Warmup) peak = Math.Max(peak, score);
            }
        }
    }

    public void Check()
    {
        if (overflow) throw new InvalidDataException("VAD backlog exceeded 16 blocks.");
        if (pump == null || pump.IsCompleted || worker.HasExited)
            throw new InvalidDataException("VAD worker stopped.");
    }

    public string Summary
    {
        get
        {
            lock (gate)
            {
                if (count == 0) return "VAD waiting.";
                var score = count > Warmup ? $"peak {peak:F3}" : "warming up";
                return $"VAD {count} blocks, {count / elapsed:F1}/s, " +
                    $"mean {sum / count:F2} ms, max {worst:F2} ms, {score}.";
            }
        }
    }

    public void Dispose()
    {
        queue.Writer.TryComplete();
        try { if (!worker.HasExited) worker.Kill(); }
        finally { worker.Dispose(); }
    }
}
