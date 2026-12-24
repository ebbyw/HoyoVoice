static class ConsentTests
{
    static void Require(bool valid, string message)
    {
        if (!valid) throw new Exception(message);
    }

    public static void Run()
    {
        var list = TargetConsent.LabCandidates();
        Require(list.Count == 6, "Expected six synthetic lab consent entries");

        // Pre-launch selection rules: reject null, display, decoy, closed, and mismatched PID.
        Require(!TargetConsent.EvaluateSelection(null).Allowed, "Null candidate allowed");
        foreach (var item in list)
        {
            var decision = TargetConsent.EvaluateSelection(item);
            if (item.Kind == CandidateKind.SyntheticWindow)
                Require(decision.Allowed && decision.Approved == item, $"Valid lab candidate rejected: {item.Id}");
            else
                Require(!decision.Allowed && decision.Approved == null, $"Unsafe candidate allowed: {item.Id}");
        }

        // Distinguish same-title WinForms vs GPU synthetic targets vs ORCHID decoy.
        var winforms = list.First(c => c.Id == "lab-winforms");
        var gpu = list.First(c => c.Id == "lab-d3d11-gpu");
        var decoy = list.First(c => c.Id == "decoy-orchid");
        Require(winforms.WindowTitle == decoy.WindowTitle && gpu.WindowTitle == decoy.WindowTitle,
            "Expected same window title across synthetic targets and decoy");
        Require(gpu.GpuSwapchain && !winforms.GpuSwapchain, "Unexpected GPU flag");

        // Post-launch live ownership checks: exact HWND + PID + not minimized.
        var bound = gpu with { ExpectedPid = 4242, WindowHandle = 0x1234 };
        Require(TargetConsent.VerifyLiveOwnership(bound, _ => new(true, 4242, false, true)).Allowed,
            "Healthy owned window rejected");
        Require(!TargetConsent.VerifyLiveOwnership(bound, _ => new(false, 4242, false, true)).Allowed,
            "Closed handle allowed");
        Require(!TargetConsent.VerifyLiveOwnership(bound, _ => new(true, 9999, false, false)).Allowed,
            "Reused or mismatched PID allowed");
        Require(!TargetConsent.VerifyLiveOwnership(bound, _ => new(true, 4242, true, true)).Allowed,
            "Minimized window allowed");
        Require(!TargetConsent.VerifyLiveOwnership(bound with { WindowHandle = 0 }, _ => new(true, 4242, false, true)).Allowed,
            "Zero handle allowed");
        Require(!TargetConsent.VerifyLiveOwnership(decoy with { ExpectedPid = 4242, WindowHandle = 0x1234 },
            _ => new(true, 4242, false, true)).Allowed, "Decoy bypassed live ownership check");

        Console.WriteLine("Consent selection, same-title decoy rejection, display rejection and live ownership checks passed");
    }
}
