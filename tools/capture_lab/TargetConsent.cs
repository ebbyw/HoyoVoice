// Synthetic capture-lab consent and window-ownership validation.
// Strictly scoped to verified synthetic lab candidates — never enumerates
// arbitrary desktop windows, external applications or games.
enum CandidateKind
{
    SyntheticWindow,
    ComparisonDecoy,
    DisplayMonitor,
    ClosedHandle,
    MismatchedPid
}

readonly record struct ConsentCandidate(
    string Id,
    string DisplayLabel,
    string WindowTitle,
    string ScopeSummary,
    CandidateKind Kind,
    uint ExpectedPid = 0,
    nint WindowHandle = 0,
    bool IndependentMode = true,
    bool GpuSwapchain = false);

readonly record struct OwnershipProbe(
    bool HandleValid,
    uint ActualPid,
    bool Minimized,
    bool OwnedByLab);

readonly record struct ConsentDecision(
    bool Allowed,
    string Message,
    ConsentCandidate? Approved = null);

static class TargetConsent
{
    public static IReadOnlyList<ConsentCandidate> LabCandidates() =>
    [
        new(
            Id: "lab-winforms",
            DisplayLabel: "LANTERN — Synthetic WinForms window (title: \"HoyoVoice capture lab\", Independent)",
            WindowTitle: "HoyoVoice capture lab",
            ScopeSummary: "Verified self-launched WinForms lab window + its process-tree audio only.",
            Kind: CandidateKind.SyntheticWindow,
            IndependentMode: true,
            GpuSwapchain: false),
        new(
            Id: "lab-d3d11-gpu",
            DisplayLabel: "LANTERN — Synthetic D3D11 GPU swapchain (title: \"HoyoVoice capture lab\", 60 fps DXGI flip-model)",
            WindowTitle: "HoyoVoice capture lab",
            ScopeSummary: "Verified self-launched D3D11 hardware flip-model window + its process-tree audio only.",
            Kind: CandidateKind.SyntheticWindow,
            IndependentMode: true,
            GpuSwapchain: true),
        new(
            Id: "decoy-orchid",
            DisplayLabel: "ORCHID — Same-title comparison decoy (title: \"HoyoVoice capture lab\", excluded)",
            WindowTitle: "HoyoVoice capture lab",
            ScopeSummary: "Same-title comparison decoy. Must never be selected or captured.",
            Kind: CandidateKind.ComparisonDecoy),
        new(
            Id: "display-primary",
            DisplayLabel: "Display 1 — Whole monitor capture (rejected)",
            WindowTitle: "Primary Display",
            ScopeSummary: "Full-display capture is prohibited by single-window consent rules.",
            Kind: CandidateKind.DisplayMonitor),
        new(
            Id: "stale-closed",
            DisplayLabel: "Stale lab window — Closed handle (rejected)",
            WindowTitle: "HoyoVoice capture lab",
            ScopeSummary: "Closed or destroyed window handle. Requires a fresh verified target.",
            Kind: CandidateKind.ClosedHandle),
        new(
            Id: "reused-pid",
            DisplayLabel: "Reused PID window — Ownership mismatch (rejected)",
            WindowTitle: "HoyoVoice capture lab",
            ScopeSummary: "Window handle belongs to a different process ID than expected.",
            Kind: CandidateKind.MismatchedPid)
    ];

    // Pre-launch consent check for UI selection before spawning the synthetic child.
    public static ConsentDecision EvaluateSelection(ConsentCandidate? candidate)
    {
        if (candidate is not ConsentCandidate selected)
            return new(false, "No target selected. Choose a synthetic lab window before confirming.");

        return selected.Kind switch
        {
            CandidateKind.DisplayMonitor =>
                new(false, "Rejected. Whole-display capture is not permitted; select a single synthetic lab window."),
            CandidateKind.ComparisonDecoy =>
                new(false, "Rejected. Same-title comparison decoy ORCHID is excluded from capture."),
            CandidateKind.ClosedHandle =>
                new(false, "Rejected. Selected window is closed or stale; select an active synthetic lab window."),
            CandidateKind.MismatchedPid =>
                new(false, "Rejected. Window ownership does not match expected PID; select a verified synthetic lab window."),
            CandidateKind.SyntheticWindow =>
                new(true, $"Confirmed synthetic lab target: {selected.DisplayLabel}", selected),
            _ =>
                new(false, "Rejected. Unrecognized target candidate.")
        };
    }

    // Post-launch binding check verifying that one HWND supplies both WGC and
    // GetWindowThreadProcessId for the exact launched lab child process.
    public static ConsentDecision VerifyLiveOwnership(ConsentCandidate? candidate, Func<nint, OwnershipProbe> probe)
    {
        var pre = EvaluateSelection(candidate);
        if (!pre.Allowed || candidate is not ConsentCandidate selected)
            return pre;

        if (selected.WindowHandle == 0 || selected.ExpectedPid == 0)
            return new(false, "Rejected. Missing verified window handle or process ID.");

        var live = probe(selected.WindowHandle);
        if (!live.HandleValid)
            return new(false, "Rejected. Selected window is closed or unavailable.");
        if (!live.OwnedByLab || live.ActualPid == 0 || live.ActualPid != selected.ExpectedPid)
            return new(false, "Rejected. Window ownership changed or PID was reused.");
        if (live.Minimized)
            return new(false, "Rejected. Selected window is minimized. Restore it before capturing.");

        return new(true, $"Verified live ownership for PID {live.ActualPid}.", selected);
    }
}
