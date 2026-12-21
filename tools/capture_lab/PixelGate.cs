using System.Security.Cryptography;

enum FrameKind { None, Unchanged, Fresh }
readonly record struct Sample(FrameKind Kind, byte[]? Jpeg = null);

// Keep only the digest between polls. A single changed glyph anywhere in
// the fixture should trigger OCR, even if its JPEG looks nearly identical.
sealed class PixelGate
{
    byte[]? digest;
    int width, height;

    // Both SystemRelativeTime and Stopwatch use the Windows performance counter.
    public static bool Recent(TimeSpan captured, TimeSpan now) =>
        captured <= now && now - captured <= TimeSpan.FromSeconds(1);

    public FrameKind Compare(int w, int h, ReadOnlySpan<byte> bgra, bool force = false, bool remember = true)
    {
        if (w <= 0 || h <= 0 || checked(w * h * 4) != bgra.Length)
            throw new InvalidDataException("Invalid BGRA frame.");
        byte[] next = SHA256.HashData(bgra);
        if (!force && width == w && height == h && next.AsSpan().SequenceEqual(digest))
            return FrameKind.Unchanged;
        if (remember)
        {
            digest = next;
            width = w;
            height = h;
        }
        return FrameKind.Fresh;
    }
}
