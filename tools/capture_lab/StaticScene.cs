// Only the cooperating fixture can explicitly suspend delivery. Window validity,
// heartbeat, audio and the timeout on each pending operation remain independent.
sealed class StaticScene(long started)
{
    public long Generation { get; private set; }
    public bool Frozen { get; private set; }
    public long? RecoveryMs { get; private set; }
    public int Recoveries { get; private set; }
    public int Discarded { get; private set; }

    long lastFrame = started, lastMatch = started, transition = started;
    bool verified, pending;

    public void Check(long generation, bool frozen, long changedAt, long now)
    {
        if (!Frozen)
        {
            if (now - lastFrame > 3000)
                throw new InvalidDataException("Active fixture stopped delivering frames.");
            if (now - lastMatch > 5000)
                throw new InvalidDataException("Expected fixture marker missing.");
        }
        if (generation == Generation && frozen == Frozen) return;
        if (generation != Generation + 1 || frozen == Frozen ||
            changedAt < transition || changedAt > now)
            throw new InvalidDataException("Invalid or skipped fixture transition.");
        if (frozen && !verified)
            throw new InvalidDataException("Wait for the expected marker before freezing.");

        transition = changedAt;
        Generation = generation;
        Frozen = frozen;
        verified = false;
        RecoveryMs = null;
        if (!frozen)
        {
            // Start the recovery budget at the fixture change, not when the
            // controller finally observes it or a buffered frame arrives.
            if (now - changedAt > 3000)
                throw new InvalidDataException("Fixture resume arrived too late.");
            lastFrame = lastMatch = transition;
        }
    }

    // The caller snapshots the generation before awaiting a new frame.
    public bool BeginRead(long generation, long now)
    {
        if (Frozen || generation != Generation || pending) return false;
        pending = true;
        lastFrame = now;
        return true;
    }

    public bool Complete(long generation, bool matched, long now)
    {
        if (!pending) return false;
        pending = false;
        if (Frozen || generation != Generation)
        {
            Discarded++;
            return false;
        }
        if (matched)
        {
            if (!verified && Generation != 0)
            {
                RecoveryMs = now - transition;
                Recoveries++;
            }
            verified = true;
            lastMatch = now;
        }
        return true;
    }
}
