using System.Runtime.InteropServices;

sealed class Signals
{
    public const int Rate = 48000, Target = 440, Decoy = 880;
    public volatile bool HeardTarget, HeardDecoy, Stopped;
    volatile bool speechMode;
    public bool SpeechMode
    {
        get => speechMode;
        set
        {
            if (value == speechMode) return;
            speechMode = value;
            EndIsolation();
        }
    }
    public long LastPacket = Environment.TickCount64;
    readonly short[] samples = new short[Rate / 10];
    int count;

    // Fail closed on a dead source even when the other source is healthy.
    public void Check(bool closed, long lastFrame, long now)
    {
        if (closed || now - lastFrame > 3000)
            throw new InvalidDataException("Window closed or frames stalled.");
        if (Stopped || now - Interlocked.Read(ref LastPacket) > 3000)
            throw new InvalidDataException("Audio packets stalled.");
        if (HeardDecoy) throw new InvalidDataException("Comparison tone detected.");
    }

    public static MemoryStream Wave(int frequency)
    {
        var stream = new MemoryStream();
        using var writer = new BinaryWriter(stream, System.Text.Encoding.ASCII, true);
        writer.Write("RIFF"u8);
        writer.Write(36 + Rate * 4);
        writer.Write("WAVEfmt "u8);
        writer.Write(16);
        writer.Write((short)1);
        writer.Write((short)2);
        writer.Write(Rate);
        writer.Write(Rate * 4);
        writer.Write((short)4);
        writer.Write((short)16);
        writer.Write("data"u8);
        writer.Write(Rate * 4);
        for (int i = 0; i < Rate; i++)
        {
            short value = (short)(1400 * Math.Sin(Math.Tau * frequency * i / Rate));
            writer.Write(value);
            writer.Write(value);
        }
        stream.Position = 0;
        return stream;
    }

    readonly Func<long> clock;
    readonly object gate = new();
    long begin, previousPacket;
    bool measuring;
    int frames, peak, aboveFloor;
    string report = "Isolation idle.";

    public Signals() : this(() => Environment.TickCount64) { }

    public Signals(Func<long> clock)
    {
        this.clock = clock;
    }

    const int Duration = 20_000;

    public bool BeginIsolation()
    {
        lock (gate)
        {
            long now = clock();
            if (measuring) return false;
            if (SpeechMode || Stopped || HeardDecoy || !HeardTarget || now - Interlocked.Read(ref LastPacket) > 250)
            {
                report = "Inconclusive. Start with the target tone present.";
                return false;
            }
            // Give playback time to switch to silence and drain queued audio.
            begin = now + 2000;
            previousPacket = begin;
            frames = peak = aboveFloor = 0;
            measuring = true;
            return true;
        }
    }

    public string IsolationStatus
    {
        get
        {
            lock (gate)
            {
                if (!measuring) return report;
                long elapsed = clock() - begin;
                if (elapsed < 0) return "Settling.";
                if (elapsed >= Duration) return "Waiting for final packet.";
                return $"Trigger speech now. {(Duration - elapsed + 999) / 1000} s left.";
            }
        }
    }

    public void EndIsolation()
    {
        lock (gate)
        {
            if (measuring) report = "Inconclusive. Measurement interrupted.";
            measuring = false;
        }
    }

    void Measure(ReadOnlySpan<short> pcm, bool silent, bool discontinuity, long now)
    {
        lock (gate)
        {
            if (!measuring || now < begin) return;
            if (SpeechMode || discontinuity || now - previousPacket > 250)
            {
                report = "Inconclusive. Packet gap or discontinuity.";
                measuring = false;
                return;
            }
            previousPacket = now;
            if (now - begin >= Duration)
            {
                // Reject missing audio or a burst of backlogged samples as evidence of silence.
                const int expected = Rate * Duration / 1000;
                string verdict = Math.Abs(frames - expected) > expected / 100
                    ? "Inconclusive. Check packet coverage."
                    : aboveFloor > 0 ? "Unexpected audio." : "No audio above floor.";
                report = $"{verdict} {frames} frames, peak {peak}, {aboveFloor} samples at or above 8.";
                measuring = false;
                return;
            }
            frames += pcm.Length / 2;
            if (silent) return;
            // Check each channel before downmixing. Opposite phases would otherwise cancel.
            // A floor of 8 on signed 16-bit PCM ignores tiny rounding and dither noise.
            foreach (short sample in pcm)
            {
                int magnitude = Math.Abs((int)sample);
                peak = Math.Max(peak, magnitude);
                if (magnitude >= 8) aboveFloor++;
            }
        }
    }

    public void Accept(ReadOnlySpan<byte> packet, bool silent, bool discontinuity = false)
    {
        if (packet.IsEmpty || packet.Length % 4 != 0)
        {
            EndIsolation();
            return;
        }
        long now = clock();
        Interlocked.Exchange(ref LastPacket, now);
        var pcm = MemoryMarshal.Cast<byte, short>(packet);
        Measure(pcm, silent, discontinuity, now);
        for (int i = 0; i < pcm.Length; i += 2)
        {
            samples[count++] = silent ? (short)0 : (short)((pcm[i] + pcm[i + 1]) / 2);
            if (count < samples.Length) continue;
            count = 0;
            HeardTarget = Contains(Target);
            if (!SpeechMode) HeardDecoy |= Contains(Decoy);
        }
    }

    // Exact bins over 100 ms. This measures fixture tones, not speech isolation.
    bool Contains(int frequency)
    {
        double coeff = 2 * Math.Cos(Math.Tau * frequency / Rate);
        double a = 0, b = 0;
        foreach (short value in samples)
        {
            double next = value + coeff * a - b;
            b = a;
            a = next;
        }
        return a * a + b * b - coeff * a * b > Math.Pow(samples.Length * 40, 2);
    }
}
