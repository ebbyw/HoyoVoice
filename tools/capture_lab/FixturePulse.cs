// The fixture and controller share a machine clock. Use the sender's time
// so draining a backed-up pipe cannot make a stalled UI look responsive.
sealed record FixturePulse(long Generation, bool Frozen, long ChangedAt, long SentAt)
{
    public string Marker => Generation / 2 % 2 == 0 ? "LANTERN" : "BEACON";
    public bool Fresh(long now) => now - SentAt is >= 0 and <= 3000;

    public static FixturePulse? Parse(string? line, FixturePulse? prior, long now)
    {
        if (line?.Split(' ') is not [var generation, var frozen, var changed, var sent] ||
            !long.TryParse(generation, out long id) || id < 0 ||
            !bool.TryParse(frozen, out bool still) || still != (id % 2 == 1) ||
            !long.TryParse(changed, out long since) || !long.TryParse(sent, out long at) ||
            since < 0 || since > at) return null;
        if (prior == null && id != 0) return null;
        if (prior != null && (!prior.Fresh(at) || id < prior.Generation ||
            id > prior.Generation + 1 || since < prior.ChangedAt ||
            id == prior.Generation && since != prior.ChangedAt)) return null;
        var pulse = new FixturePulse(id, still, since, at);
        return pulse.Fresh(now) ? pulse : null;
    }
}
