// Keep a fixed histogram for the run. Durations above the watchdog limit are
// failures and never enter the distribution.
sealed class OcrStats
{
    readonly int[] histogram = new int[3001];
    int total, misses;
    long sum, maximum;

    public void Add(long milliseconds, bool matched)
    {
        if (milliseconds < 0 || milliseconds >= histogram.Length)
            throw new InvalidDataException("OCR exceeded three seconds.");
        total++;
        if (!matched) misses++;
        if (total == 1) return;
        histogram[milliseconds]++;
        sum += milliseconds;
        maximum = Math.Max(milliseconds, maximum);
    }

    public override string ToString()
    {
        if (total < 2) return $"OCR warming up ({total} sample).";
        int n = total - 1;
        int rank = (int)Math.Ceiling(0.95 * n);
        int p95 = 0;
        while (histogram[p95] < rank)
        {
            rank -= histogram[p95];
            p95++;
        }
        return $"OCR {n} timed after warmup. Mean {sum / (double)n:F0}, p95 {p95}, max {maximum} ms. " +
               $"Marker misses {misses} of {total}.";
    }
}
