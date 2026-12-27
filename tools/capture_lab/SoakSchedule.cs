// Only the synthetic target uses this clock. The controller never sees it.
sealed class SoakSchedule(long start)
{
    public enum Step { None, Motion, Burst, Finish }
    int next;

    public Step Advance(long now)
    {
        if (next > 12) return Step.None;
        // Six five-minute cycles, each with a minute of motion before the burst.
        long due = start + next / 2 * 300000L + next % 2 * 60000L;
        if (now < due) return Step.None;
        if (now - due > 5000) throw new InvalidDataException("Fixture schedule interrupted.");
        int step = next++;
        return step == 12 ? Step.Finish : step % 2 == 0 ? Step.Motion : Step.Burst;
    }
}
