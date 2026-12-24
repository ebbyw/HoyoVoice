using System.Security.Cryptography;

enum FrameKind { None, Unchanged, Fresh }
readonly record struct Sample(FrameKind Kind, byte[]? Jpeg = null,
    long HeadingRevision = 0, TimeSpan CapturedAt = default)
{
    public bool IsCurrent(long currentRevision, TimeSpan now, TimeSpan maxAge) =>
        Kind == FrameKind.Fresh && Jpeg != null && HeadingRevision == currentRevision &&
        CapturedAt - now <= PixelGate.MaxFutureLead && now - CapturedAt <= maxAge;
}

// Keep only the digest between polls. A single changed glyph anywhere in
// the fixture should trigger OCR, even if its JPEG looks nearly identical.
sealed class PixelGate
{
    byte[]? digest, heading;
    public long HeadingRevision { get; private set; }

    public void Invalidate()
    {
        digest = heading = null;
        HeadingRevision++;
    }

    int width, height;

    // Both SystemRelativeTime and Stopwatch use the Windows performance counter.
    // DWM stamps SystemRelativeTime to the target compositor VBlank, which can
    // lead Stopwatch.GetElapsedTime(0) by up to one display refresh (~16.7 ms
    // at 60 Hz, ~33 ms at 30 Hz). Keep the strict 1 s staleness ceiling intact.
    public static readonly TimeSpan MaxFutureLead = TimeSpan.FromMilliseconds(50);

    public static bool Recent(TimeSpan captured, TimeSpan now) =>
        captured - now <= MaxFutureLead && now - captured <= TimeSpan.FromSeconds(1);

    public FrameKind Compare(int w, int h, ReadOnlySpan<byte> bgra, bool force = false, bool remember = true, uint dpi = 96)
    {
        if (w <= 0 || h <= 0 || checked(w * h * 4) != bgra.Length)
            throw new InvalidDataException("Invalid BGRA frame.");
        if (dpi == 0) throw new InvalidDataException("Missing fixture DPI.");
        byte[] next = SHA256.HashData(bgra);
        if (!force && width == w && height == h && next.AsSpan().SequenceEqual(digest))
            return FrameKind.Unchanged;
        if (remember)
        {
            // The synthetic fixture has a 32 pt heading immediately below its
            // title bar. Ignore counter repaints even when the window is maximized.
            // Tiny test frames fall back to the full image.
            int top = checked((int)(40L * dpi / 96));
            int bottom = Math.Min(h, checked((int)(106L * dpi / 96)));
            if (top >= bottom) top = 0;
            var band = SHA256.HashData(bgra[(top * w * 4)..(bottom * w * 4)]);
            if (width != w || height != h || !band.AsSpan().SequenceEqual(heading))
                HeadingRevision++;
            heading = band;
            digest = next;
            width = w;
            height = h;
        }
        return FrameKind.Fresh;
    }
}
