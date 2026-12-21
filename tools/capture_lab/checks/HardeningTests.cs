static class HardeningTests
{
    static void Require(bool valid, string why)
    {
        if (!valid) throw new Exception(why);
    }

    public static void Run()
    {
        static Sample Frame(long revision, long ms) =>
            new(FrameKind.Fresh, [1], revision, TimeSpan.FromMilliseconds(ms));
        var queue = new ReadingQueue();
        queue.Offer(Frame(1, 0), 1, 0);
        queue.Offer(Frame(1, 400), 1, 400);
        var submitted = queue.Take(450);
        Require(submitted.CapturedAt.TotalMilliseconds == 400, "Counter repaint starved the heading");
        queue.Offer(Frame(1, 500), 1, 500);
        Require(queue.AcceptReply(submitted, 1), "Same heading reply rejected");

        long time = 600;
        for (int i = 0; i < 9; i++)
        {
            queue.Offer(Frame(i + 2, time), i + 2, time);
            Require(queue.Take(time + 350).Jpeg == null, "Transient marker dispatched");
            if (i < 8) time += i % 2 == 0 ? 150 : 350;
        }
        Require(!queue.AcceptReply(submitted, 10), "Obsolete result announced");
        var final = queue.Take(time + 450);
        Require(final.HeadingRevision == 10 && queue.AcceptReply(final, 10), "Final repaint lost");
        Require(!queue.HasFrame, "Identical final frame dispatched again");
        Require(!queue.NeedsCheck(final, TimeSpan.FromMilliseconds(time + 1000)) &&
            queue.NeedsCheck(final, TimeSpan.FromMilliseconds(time + 1001)), "Queued age threshold");
        queue.Offer(Frame(10, time), 10, time);
        queue.Offer(default, 11, time + 1);
        Require(!queue.HasFrame && !queue.AcceptReply(final, 11), "Resize kept stale pixels");

        queue.Offer(Frame(11, time), 11, time);
        queue.Clear();
        Require(queue.Take(time + 500).Jpeg == null, "Lost stream kept queued pixels");

        var scene = new IndependentScene(0);
        scene.Frame(FrameKind.Fresh, 100);
        scene.Probe(FrameKind.Unchanged, 1200, queuedCheck: true);
        scene.Read(null, 1300, 1400);
        scene.Probe(FrameKind.Fresh, 2300, queuedCheck: true);
        Require(!scene.Retry, "Retry could clear a pending divergence");
        Require(!scene.NeedsProbe(2400) && scene.Differences == 1, "Divergence reset");
        bool stopped = false;
        try { scene.Check(3801); }
        catch (InvalidDataException) { stopped = true; }
        Require(stopped, "Early proof weakened the divergence timeout");

        var schedule = new SoakSchedule(0);
        int moves = 0, bursts = 0, finishes = 0;
        for (long t = 0; t <= 1810000; t += 500)
        {
            switch (schedule.Advance(t))
            {
                case SoakSchedule.Step.Motion: moves++; break;
                case SoakSchedule.Step.Burst: bursts++; break;
                case SoakSchedule.Step.Finish: finishes++; break;
            }
        }
        Require(moves == 6 && bursts == 6 && finishes == 1, "Incorrect soak schedule");
        Console.WriteLine("Rapid replacements, stale replies, revalidation and 30 minute schedule passed");
    }
}
