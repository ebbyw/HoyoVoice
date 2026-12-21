using System.Diagnostics;
using System.Media;
using System.Runtime.InteropServices;

// The controller can only launch its own fixture. It never accepts a PID,
// a title or a window handle from the command line or the desktop.
sealed class LabTarget : IDisposable
{
    [DllImport("user32.dll")]
    static extern uint GetWindowThreadProcessId(nint hwnd, out uint pid);

    [DllImport("user32.dll")]
    static extern bool IsIconic(nint hwnd);

    readonly Process child;
    nint window;

    public LabTarget()
    {
        var path = Environment.ProcessPath;
        if (!string.Equals(Path.GetFileName(path), "CaptureLab.exe", StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("Run CaptureLab.exe directly.");
        child = Process.Start(new ProcessStartInfo(path!, "--fixture")
        {
            UseShellExecute = false, RedirectStandardInput = true, RedirectStandardOutput = true,
            CreateNoWindow = true
        }) ?? throw new IOException();
    }

    public async Task Ready(CancellationToken token)
    {
        var nonce = Guid.NewGuid().ToString("N");
        child.StandardInput.WriteLine(nonce);
        var reply = await child.StandardOutput.ReadLineAsync(token).AsTask()
            .WaitAsync(TimeSpan.FromSeconds(10), token);
        if (reply?.Split(' ') is not [var echoed, var handle] || echoed != nonce ||
            !nint.TryParse(handle, out window) || !Valid)
            throw new InvalidDataException("Fixture handshake failed.");
    }

    public bool Valid => !child.HasExited && window != 0 &&
        GetWindowThreadProcessId(window, out var pid) != 0 &&
        pid == child.Id && !IsIconic(window);

    public nint Handle => Valid ? window : throw new InvalidDataException("Fixture unavailable.");
    public uint Pid => Valid ? (uint)child.Id : throw new InvalidDataException("Fixture unavailable.");

    public void Play(bool muted, bool speech)
    {
        if (!Valid) throw new InvalidDataException("Fixture unavailable.");
        child.StandardInput.WriteLine(muted ? "mute" : speech ? "speech" : "tone");
    }

    public void Dispose()
    {
        try
        {
            try { child.StandardInput.Close(); }
            catch (IOException) { /* The fixture already closed its end. */ }
            if (!child.WaitForExit(300)) child.Kill();
        }
        finally { child.Dispose(); }
    }
}

sealed class TargetWindow : Form
{
    const string Phrase = "Follow the lantern along the river to the village.";
    readonly SoundPlayer tone = new();
    readonly System.Windows.Forms.Timer clock = new() { Interval = 500 };
    readonly Label counter = new() { AutoSize = true };
    dynamic? voice;
    int tick;

    protected override bool ShowWithoutActivation => true;

    public TargetWindow()
    {
        Text = "HoyoVoice capture lab";
        ClientSize = new Size(680, 240);
        MinimumSize = new Size(540, 260);
        var panel = new FlowLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(16),
            FlowDirection = FlowDirection.TopDown };
        panel.Controls.Add(new Label { AutoSize = true, Font = new Font("Segoe UI", 32), Text = "LANTERN" });
        panel.Controls.Add(new Label { AutoSize = true, Text = Phrase });
        panel.Controls.Add(counter);
        var freeze = new CheckBox { AutoSize = true, Text = "&Freeze counter" };
        panel.Controls.Add(freeze);
        var stop = new Button { Text = "S&top fixture", AutoSize = true };
        panel.Controls.Add(stop);
        Controls.Add(panel);
        CancelButton = stop;
        stop.Click += (_, _) => Close();
        Resize += (_, _) => { if (WindowState == FormWindowState.Minimized) Close(); };
        // Keep the external source changing independently of OCR completion.
        clock.Tick += (_, _) =>
        {
            if (!freeze.Checked) counter.Text = $"Frame {++tick}";
            try
            {
                if (voice is not null && voice.WaitUntilDone(0)) voice!.Speak(Phrase, 1);
            }
            catch { Close(); }
        };
        Shown += async (_, _) => await Receive();
        FormClosed += (_, _) =>
        {
            clock.Dispose();
            tone.Stop();
            tone.Stream?.Dispose();
            tone.Dispose();
        };
    }

    async Task Receive()
    {
        using var input = new StreamReader(Console.OpenStandardInput());
        using var output = new StreamWriter(Console.OpenStandardOutput()) { AutoFlush = true };
        try
        {
            var nonce = await Task.Run(() => input.ReadLine()).WaitAsync(TimeSpan.FromSeconds(10));
            if (IsDisposed || !Guid.TryParseExact(nonce, "N", out _)) return;
            output.WriteLine($"{nonce} {Handle}");
            clock.Start();
            while (await Task.Run(() => input.ReadLine()) is { } mode && !IsDisposed)
            {
                tone.Stop();
                tone.Stream?.Dispose();
                if (voice is not null)
                {
                    voice.Speak("", 3); // Async purge of the queued phrase.
                    voice = null;
                }
                if (mode == "speech")
                {
                    voice = Activator.CreateInstance(Type.GetTypeFromProgID("SAPI.SpVoice", true)!)!;
                    voice.Speak(Phrase, 1);
                }
                else if (mode is "mute" or "tone")
                {
                    tone.Stream = Signals.Wave(mode == "mute" ? 0 : Signals.Target);
                    tone.PlayLooping();
                }
                else return;
            }
        }
        catch { /* A broken controller pipe or unavailable audio ends the fixture. */ }
        finally { if (!IsDisposed) Close(); }
    }
}
