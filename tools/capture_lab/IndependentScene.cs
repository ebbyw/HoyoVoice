// A healthy window is not proof of a healthy capture stream. A quiet primary
// needs fresh evidence from the same capture item before we can call it idle.
sealed class IndependentScene(long started)
{
    long lastFrame = started, lastChange = started, lastProof = started;
    long? missingSince, divergence;
    string? heading;
    bool proved;
    public int Frames { get; private set; }
    public int Identical { get; private set; }
    public int Probes { get; private set; }
    public int Differences { get; private set; }
    public int Changes { get; private set; }
    public long? LastChangeOcrMs { get; private set; }
    public bool Retry => missingSince.HasValue && divergence == null;
    public string LastHeading => heading ?? "none";

    public void Check(long now)
    {
        if (Frames == 0 && now - lastFrame > 3000)
            throw new InvalidDataException("No initial capture frame.");
        if (divergence is long since && now - since > 1500)
            throw new InvalidDataException("Window changed without a matching primary update.");
        if (missingSince is long missed && now - missed > 5000)
            throw new InvalidDataException("No readable marker on changed frames.");
        if (now - lastProof > 6000)
            throw new InvalidDataException("Fresh window evidence expired.");
    }

    public bool NeedsProbe(long now) =>
        Frames > 0 && divergence == null && now - lastProof >= 3000;

    public void Probe(FrameKind kind, long now, bool queuedCheck = false)
    {
        Check(now);
        if (Frames == 0 || divergence.HasValue || (!queuedCheck && !NeedsProbe(now)) || kind == FrameKind.None)
            throw new InvalidDataException("No fresh proof from the same window.");
        Probes++;
        if (kind == FrameKind.Unchanged)
        {
            lastProof = now;
            proved = true;
        }
        else
        {
            // Never feed a probe image into OCR. Allow the primary stream a
            // short interval to deliver the change even during a resize.
            divergence = now;
            Differences++;
        }
    }

    public void Frame(FrameKind kind, long now)
    {
        Check(now);
        if (kind == FrameKind.None) return;
        Frames++;
        lastFrame = lastProof = now;
        if (kind == FrameKind.Unchanged)
        {
            Identical++;
            proved = true;
            return;
        }
        lastChange = now;
        divergence = null;
        proved = false;
    }

    // Only the primary OCR worker knows the heading. No expected marker,
    // duration, frame counter or scene transitions arrive from the target.
    public bool Read(string? marker, long requested, long now)
    {
        Check(now);
        if (marker == null)
        {
            missingSince ??= requested;
            return false;
        }
        missingSince = null;
        if (marker == heading) return false;
        if (heading != null)
        {
            Changes++;
            LastChangeOcrMs = now - requested;
        }
        heading = marker;
        return true;
    }

    public string State(long now)
    {
        if (divergence.HasValue) return "Waiting for primary update";
        if (Retry) return "Marker unconfirmed";
        if (heading == null) return "Waiting for first marker";
        if (now - lastProof >= 3000) return "Checking quiet capture";
        if (proved && now - lastChange >= 3000) return "Unchanged pixels verified";
        return "Monitoring";
    }

    public string Summary(long now) =>
        $"Primary frames {Frames}, identical {Identical}, last frame {now - lastFrame} ms ago. " +
        $"Probes {Probes}, differences {Differences}.\r\nLast recognized {LastHeading}. " +
        $"Heading changes {Changes}." +
        (LastChangeOcrMs is long ms ? $" Last change OCR {ms} ms." : "");
}
