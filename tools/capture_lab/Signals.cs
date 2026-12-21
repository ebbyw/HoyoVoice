using System.Runtime.InteropServices;

sealed class Signals
{
    public const int Rate = 48000, Target = 440, Decoy = 880;
    public volatile bool HeardTarget, HeardDecoy, Stopped;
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

    public void Accept(ReadOnlySpan<byte> packet, bool silent)
    {
        if (packet.IsEmpty || packet.Length % 4 != 0) return;
        Interlocked.Exchange(ref LastPacket, Environment.TickCount64);
        var pcm = MemoryMarshal.Cast<byte, short>(packet);
        for (int i = 0; i < pcm.Length; i += 2)
        {
            samples[count++] = silent ? (short)0 : (short)((pcm[i] + pcm[i + 1]) / 2);
            if (count < samples.Length) continue;
            count = 0;
            HeardTarget = Contains(Target);
            HeardDecoy |= Contains(Decoy);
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
