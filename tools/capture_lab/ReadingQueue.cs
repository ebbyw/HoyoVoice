// Only keep the latest frame. The heading needs to outlast the longest
// (350 ms) burst step plus a polling interval. Counter ticks stay independent.
sealed class ReadingQueue
{
    Sample latest;
    long revision, changed;
    int replaced, discarded, rechecked;
    public bool HasFrame => latest.Jpeg != null;
    public string Summary => $"Replaced queued frames {replaced}. Stale replies {discarded}. Age checks {rechecked}.";

    public void Clear() => latest = default;

    public void Offer(Sample sample, long current, long now)
    {
        if (revision != current)
        {
            revision = current;
            changed = now;
            if (HasFrame) replaced++;
            latest = default;
        }
        if (sample.Jpeg == null || sample.HeadingRevision != current) return;
        if (HasFrame) replaced++;
        latest = sample;
    }

    public Sample Take(long now)
    {
        if (!HasFrame || now - changed < 450) return default;
        var result = latest;
        latest = default;
        return result;
    }

    public bool NeedsCheck(Sample sample, TimeSpan now)
    {
        if (sample.IsCurrent(revision, now, TimeSpan.FromSeconds(1))) return false;
        rechecked++;
        return true;
    }

    public bool AcceptReply(Sample submitted, long current)
    {
        if (submitted.HeadingRevision == current) return true;
        discarded++;
        return false;
    }
}
