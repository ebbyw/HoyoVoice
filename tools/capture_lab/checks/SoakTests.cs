static class SoakTests
{
    public static void Run()
    {
        long time = 0;
        int reads = 0;
        var stats = new SoakStats(() => time, () => ++reads switch
        {
            1 => new(1 << 20, 10, 3, 4, 500),
            2 => new(3 << 20, 14, 9, 4, 1500),
            3 => new(2 << 20, 12, 5, 8, 2000),
            _ => new(2 << 20, 11, 4, 7, 2020)
        });
        for (time = 0; time < 10001; time++) stats.Poll();
        if (reads != 3) throw new Exception("Controller counters sampled too frequently");
        stats.Poll(final: true);
        string result = stats.Summary;
        foreach (var expected in new[] { "10 s, 4 samples", "mean 15.2%, peak 20.0%",
            "1.0/3.0/2.0", "10/14/11", "3/9/4", "4/8/7" })
            if (!result.Contains(expected)) throw new Exception(result);

        time = 0;
        var retry = new SoakStats(() => time, () => time == 0 ? throw new InvalidOperationException() : default);
        if (!retry.Summary.Contains("unavailable")) throw new Exception("Missing data reported as zero");
        time = 5000;
        retry.Poll();
        if (!retry.Summary.Contains("1 samples, 1 missed") || !retry.Summary.Contains("warming up"))
            throw new Exception(retry.Summary);
        Console.WriteLine("Controller telemetry cadence, peak, final sample and recovery passed");
    }
}
