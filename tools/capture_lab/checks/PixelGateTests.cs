static class PixelGateTests
{
    public static void Run()
    {
        var now = TimeSpan.FromSeconds(4);
        if (!PixelGate.Recent(now - TimeSpan.FromSeconds(1), now) ||
            PixelGate.Recent(now - TimeSpan.FromMilliseconds(1001), now) ||
            !PixelGate.Recent(now + PixelGate.MaxFutureLead, now) ||
            PixelGate.Recent(now + PixelGate.MaxFutureLead + TimeSpan.FromTicks(1), now))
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
        foreach (uint dpi in new uint[] { 96, 120, 192, 240 })
        {
            var revisions = new PixelGate();
            byte[] window = new byte[16 * 1080 * 4];
            void Observe(bool remember = true) => revisions.Compare(16, 1080, window, dpi: dpi, remember: remember);
            Observe();
            long id = revisions.HeadingRevision;
            var queued = new Sample(FrameKind.Fresh, [1], id, now);
            window[16 * 4 * 280]++;
            Observe();
            var age = TimeSpan.FromSeconds(1);
            if (!queued.IsCurrent(revisions.HeadingRevision, now + age, age) ||
                queued.IsCurrent(id, now + age + TimeSpan.FromTicks(1), age) ||
                !queued.IsCurrent(id, now - PixelGate.MaxFutureLead, age) ||
                queued.IsCurrent(id, now - PixelGate.MaxFutureLead - TimeSpan.FromTicks(1), age))
                throw new Exception("Counter or sample age check failed");
            int glyph = (int)(16 * 4 * 75 * dpi / 96);
            window[glyph]++;
            Observe(false);
            if (revisions.HeadingRevision != id) throw new Exception("Reference altered heading");
            Observe();
            if (queued.IsCurrent(revisions.HeadingRevision, now, age))
                throw new Exception("Stale heading accepted");
            window[glyph]--;
            Observe();
            if (revisions.HeadingRevision != id + 2) throw new Exception("A-B-A change lost");
            revisions.Invalidate();
            if (revisions.HeadingRevision == id + 2 ||
                revisions.Compare(16, 1080, window, dpi: dpi) != FrameKind.Fresh)
                throw new Exception("Resize failed to invalidate queued reads");
        }
        Console.WriteLine("Heading revisions, counter exclusion, resize and queued age passed");
        Console.WriteLine("Pixel change, repeat, force, resize and truncation checks passed");
    }
}
