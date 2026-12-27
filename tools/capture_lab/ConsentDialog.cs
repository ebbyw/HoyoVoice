using System.Windows.Forms.Automation;

// Keyboard-only NVDA-accessible lab target selection and explicit consent UI.
// Strictly scoped to verified synthetic lab candidates — never enumerates or
// selects external desktop applications, games, or display monitors.
sealed class ConsentDialog : Form
{
    readonly IReadOnlyList<ConsentCandidate> candidates = TargetConsent.LabCandidates();
    readonly ListBox list = new()
    {
        Width = 620,
        Height = 165,
        AccessibleName = "Available synthetic lab targets"
    };
    readonly Label details = new()
    {
        AutoSize = true,
        MaximumSize = new Size(620, 0),
        LiveSetting = AutomationLiveSetting.Polite
    };
    readonly Label feedback = new()
    {
        AutoSize = true,
        MaximumSize = new Size(620, 0),
        LiveSetting = AutomationLiveSetting.Polite,
        Text = "Choose a synthetic lab window and press Confirm and start."
    };
    readonly Button confirm = new() { Text = "C&onfirm and start", AutoSize = true };
    readonly Button cancel = new() { Text = "&Cancel", AutoSize = true };

    public ConsentCandidate? Approved { get; private set; }

    public ConsentDialog(bool preselectGpu)
    {
        Text = "Select synthetic lab target";
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = false;
        MinimizeBox = false;
        StartPosition = FormStartPosition.CenterParent;
        ClientSize = new Size(660, 410);

        var panel = new FlowLayoutPanel
        {
            Dock = DockStyle.Fill,
            Padding = new Padding(16),
            FlowDirection = FlowDirection.TopDown,
            WrapContents = false,
            AutoScroll = true
        };
        Controls.Add(panel);

        panel.Controls.Add(new Label
        {
            AutoSize = true,
            MaximumSize = new Size(620, 0),
            Text = "Explicit capture consent (synthetic lab only). Selecting a verified synthetic target " +
                   "captures only that single window via Windows Graphics Capture and its own process-tree " +
                   "audio via WASAPI loopback. Whole displays, comparison decoys and mismatched PIDs are rejected."
        });

        foreach (var item in candidates)
            list.Items.Add(item.DisplayLabel);
        list.SelectedIndex = preselectGpu ? 1 : 0;
        list.SelectedIndexChanged += (_, _) => UpdateDetails();
        panel.Controls.Add(list);
        panel.Controls.Add(details);
        panel.Controls.Add(feedback);

        var buttons = new FlowLayoutPanel
        {
            AutoSize = true,
            FlowDirection = FlowDirection.LeftToRight,
            WrapContents = false
        };
        buttons.Controls.AddRange([confirm, cancel]);
        panel.Controls.Add(buttons);

        confirm.Click += (_, _) => TryConfirm();
        cancel.Click += (_, _) =>
        {
            DialogResult = DialogResult.Cancel;
            Close();
        };

        AcceptButton = confirm;
        CancelButton = cancel;
        UpdateDetails();
        Shown += (_, _) => list.Focus();
    }

    ConsentCandidate? SelectedCandidate =>
        list.SelectedIndex >= 0 && list.SelectedIndex < candidates.Count
            ? candidates[list.SelectedIndex]
            : null;

    void UpdateDetails()
    {
        var item = SelectedCandidate;
        details.Text = item is ConsentCandidate c
            ? $"Window title: \"{c.WindowTitle}\". {c.ScopeSummary}"
            : "No item selected.";
    }

    void TryConfirm()
    {
        var decision = TargetConsent.EvaluateSelection(SelectedCandidate);
        feedback.Text = decision.Message;
        if (!decision.Allowed)
        {
            feedback.AccessibilityObject.RaiseAutomationNotification(
                AutomationNotificationKind.ActionAborted,
                AutomationNotificationProcessing.ImportantMostRecent,
                decision.Message);
            list.Focus();
            return;
        }
        Approved = decision.Approved;
        DialogResult = DialogResult.OK;
        Close();
    }
}
