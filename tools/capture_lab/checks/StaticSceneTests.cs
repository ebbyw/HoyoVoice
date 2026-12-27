static class StaticSceneTests
{
    static void Require(bool valid, string message)
    {
        if (!valid) throw new Exception(message);
    }

    static void MustStop(Action check)
    {
        try { check(); }
        catch (InvalidDataException) { return; }
        throw new Exception("Expected unsafe scene to stop capture.");
    }

    static StaticScene Active()
    {
        var scene = new StaticScene(0);
        scene.Check(0, false, 0, 100);
        Require(scene.BeginRead(0, 100) && scene.Complete(0, true, 200), "Initial fixture");
        return scene;
    }

    public static void Run()
    {
        var first = FixturePulse.Parse("0 False 10 100", null, 110);
        Require(first?.Marker == "LANTERN", "Initial marker");
        var frozen = FixturePulse.Parse("1 True 200 200", first, 200);
        Require(frozen != null && frozen.Fresh(3200) && !frozen.Fresh(3201), "Heartbeat expiry");
        foreach (string? bad in new string?[] { null, "", "0 False 10 201", "3 True 210 210",
            "1 False 200 210", "1 True 200 199", "1 True 201 210", "1 True 200 221" })
            Require(FixturePulse.Parse(bad, frozen, 220) == null, "Invalid heartbeat accepted");
        Require(FixturePulse.Parse("1 True 200 210", frozen, 3300) == null, "Queued heartbeat");
        Require(FixturePulse.Parse("1 True 200 3300", frozen, 3300) == null, "Dead UI revived");
        Require(FixturePulse.Parse("2 False 700 700", frozen, 710)?.Marker == "BEACON", "New marker");
        Console.WriteLine("Fixture heartbeat and marker checks passed");

        MustStop(() => new StaticScene(0).Check(1, true, 5, 5));
        MustStop(() => Active().Check(0, false, 0, 3101));
        MustStop(() => Active().Check(1, true, 3101, 3101));
        MustStop(() => Active().Check(0, true, 300, 300));
        MustStop(() => Active().Check(2, false, 300, 300));
        MustStop(() => Active().Check(1, true, 301, 300));

        foreach (int duration in new[] { 30000, 120000, 300000 })
        {
            var scene = Active();
            Require(scene.BeginRead(0, 300), "Start OCR");
            scene.Check(1, true, 400, 400);
            Require(!scene.Complete(0, true, 500) && scene.Discarded == 1, "Outstanding OCR published");
            for (int t = 500; t < duration + 400; t += 250)
            {
                scene.Check(1, true, 400, t);
                Require(!scene.BeginRead(1, t), "Frozen frame read twice");
            }
            long resume = duration + 400;
            scene.Check(2, false, resume, resume + 100);
            Require(!scene.BeginRead(1, resume + 200), "Old frame processed");
            Require(scene.BeginRead(2, resume + 300) && scene.Complete(2, false, resume + 400),
                "Unexpected marker must be counted as a miss");
            Require(scene.RecoveryMs == null, "Wrong marker accepted");
            Require(scene.BeginRead(2, resume + 500) && scene.Complete(2, true, resume + 600),
                "Missing first fresh marker");
            Require(scene.BeginRead(2, resume + 700) && scene.Complete(2, true, resume + 800),
                "Missing second fresh marker");
            Require(scene.RecoveryMs == 600 && scene.Recoveries == 1, "Duplicate recovery");
        }

        var sequence = Active();
        long now = 250;
        foreach (int duration in new[] { 30000, 120000, 300000 })
        {
            long id = sequence.Generation;
            sequence.Check(id + 1, true, now, now);
            now += duration;
            sequence.Check(id + 2, false, now, now);
            Require(sequence.BeginRead(id + 2, now + 50) &&
                sequence.Complete(id + 2, true, now + 100), "Failed to resume");
            now += 200;
        }
        Require(sequence.Recoveries == 3 && sequence.RecoveryMs == 100, "Recovery count reset");
        var rapid = Active();
        rapid.BeginRead(0, 250);
        rapid.Check(1, true, 260, 260);
        rapid.Check(2, false, 400, 400);
        Require(!rapid.Complete(0, true, 500) && rapid.Recoveries == 0, "Old reply after resume");

        var failed = Active();
        failed.Check(1, true, 500, 500);
        MustStop(() => failed.Check(0, false, 500, 600));
        failed.Check(2, false, 10000, 10050);
        MustStop(() => failed.Check(3, true, 11000, 11000));
        MustStop(() => failed.Check(2, false, 10000, 13001));

        var missing = Active();
        missing.Check(1, true, 500, 500);
        missing.Check(2, false, 10000, 10000);
        for (long time = 11000; time < 15000; time += 1000)
        {
            missing.Check(2, false, 10000, time);
            Require(missing.BeginRead(2, time) && missing.Complete(2, false, time + 100), "Marker miss");
        }
        MustStop(() => missing.Check(2, false, 10000, 15001));
        Console.WriteLine("Static intervals, generation safety and recovery deadlines passed");
    }
}
