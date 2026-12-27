static class IndependentTests
{
    static void Require(bool valid, string message)
    {
        if (!valid) throw new Exception(message);
    }

    static void MustStop(Action action)
    {
        try { action(); }
        catch (InvalidDataException) { return; }
        throw new Exception("Unsafe capture continued.");
    }

    static IndependentScene Start()
    {
        var state = new IndependentScene(0);
        state.Frame(FrameKind.Fresh, 100);
        Require(state.Read("LANTERN", 100, 600), "Missing first marker");
        return state;
    }

    public static void Run()
    {
        MustStop(() => new IndependentScene(0).Frame(FrameKind.Fresh, 3001));
        var run = Start();
        long now = 100;
        foreach (int seconds in new[] { 30, 120, 300 })
        {
            int before = run.Changes;
            for (int i = 0; i < seconds * 4; i++)
            {
                now += 250;
                run.Frame(FrameKind.None, now);
                if (run.NeedsProbe(now)) run.Probe(FrameKind.Unchanged, now);
            }
            Require(run.State(now) == "Unchanged pixels verified" && run.Changes == before,
                "Quiet stream invented a transition");
            run.Frame(FrameKind.Fresh, now += 250);
            var heading = before % 2 == 0 ? "BEACON" : "LANTERN";
            Require(run.Read(heading, now, now + 100), "Missed heading");
            run.Frame(FrameKind.Fresh, now += 250);
            Require(!run.Read(heading, now, now + 100), "Duplicate announcement");
        }
        Require(run.Changes == 3 && run.Probes == 150, "Incorrect probe or transition count");
        var repeats = Start();
        for (int i = 1; i <= 100; i++) repeats.Frame(FrameKind.Unchanged, 100 + i * 500);
        Require(repeats.Identical == 100 && !repeats.NeedsProbe(50100), "Repeated frames lost");
        MustStop(() => Start().Probe(FrameKind.None, 3100));
        MustStop(() => Start().Check(6101));
        var loss = Start();
        loss.Probe(FrameKind.Fresh, 3100);
        loss.Frame(FrameKind.Unchanged, 3300);
        MustStop(() => loss.Check(4601));
        var race = Start();
        race.Probe(FrameKind.Fresh, 3100);
        race.Frame(FrameKind.Fresh, 3400);
        Require(race.Read("BEACON", 3400, 4800), "Primary did not recover");
        var unreadable = Start();
        unreadable.Frame(FrameKind.Fresh, 1200);
        unreadable.Read(null, 1200, 1800);
        Require(unreadable.Retry, "Missing retry");
        unreadable.Frame(FrameKind.Fresh, 3700);
        unreadable.Read(null, 3700, 4300);
        MustStop(() => unreadable.Check(6201));
        Console.WriteLine("Independent quiet periods, duplicates, probe divergence and deadlines passed");
    }
}
