static class PixelGateTests
{
    public static void Run()
    {
        var now = TimeSpan.FromSeconds(4);
        if (!PixelGate.Recent(now - TimeSpan.FromSeconds(1), now) ||
            PixelGate.Recent(now - TimeSpan.FromMilliseconds(1001), now) ||
            PixelGate.Recent(now + TimeSpan.FromTicks(1), now))
            throw new Exception("Capture age check failed");
        var gate = new PixelGate();
        byte[] pixels = new byte[24];
        void Expect(FrameKind kind, bool force = false)
        {
            if (gate.Compare(2, 3, pixels, force) != kind)
                throw new Exception($"Expected {kind} for scene");
        }

        Expect(FrameKind.Fresh);
        Expect(FrameKind.Unchanged);
        Expect(FrameKind.Fresh, true);
        Expect(FrameKind.Unchanged);
        pixels[20]++;
        if (gate.Compare(2, 3, pixels, remember: false) != FrameKind.Fresh)
            throw new Exception("Probe missed a change");
        Expect(FrameKind.Fresh);
        Expect(FrameKind.Unchanged);
        if (gate.Compare(3, 2, pixels) != FrameKind.Fresh)
            throw new Exception("Resize suppressed");
        try
        {
            gate.Compare(2, 3, pixels.AsSpan(1));
            throw new Exception("Truncated BGRA accepted");
        }
        catch (InvalidDataException) { }
        Console.WriteLine("Pixel change, repeat, force, resize and truncation checks passed");
    }
}
