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

    [DllImport("user32.dll", ExactSpelling = true)]
    static extern nint SendMessageTimeoutW(nint hwnd, uint message, nuint wParam,
        nint lParam, uint flags, uint timeoutMs, out nuint result);

    readonly Process child;
    public bool Independent { get; }
    long responsiveAt;
    volatile bool probing;
    nint window;

    volatile FixturePulse? current;
    public FixturePulse State => current ?? throw new InvalidDataException("Fixture not responding.");

    public LabTarget(bool independent = false)
    {
        Independent = independent;
        var path = Environment.ProcessPath;
        if (!string.Equals(Path.GetFileName(path), "CaptureLab.exe", StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("Run CaptureLab.exe directly.");
        child = Process.Start(new ProcessStartInfo(path!, independent ? "--independent-fixture" : "--fixture")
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
            !nint.TryParse(handle, out window))
            throw new InvalidDataException("Fixture handshake failed.");
        if (Independent)
        {
            // The private pipe supplies identity only. Do not consume any
            // fixture state, including its clock, marker or freeze transitions.
            int pid = child.Id;
            if (child.HasExited || !await Task.Run(() => Responds(pid), token))
                throw new InvalidDataException("Fixture UI not responding.");
            token.ThrowIfCancellationRequested();
            Interlocked.Exchange(ref responsiveAt, Environment.TickCount64);
            probing = true;
            _ = Task.Run(() => ProbeLoop(pid, token));
            return;
        }
        var output = child.StandardOutput;
        var first = await output.ReadLineAsync(token).AsTask().WaitAsync(TimeSpan.FromSeconds(3), token);
        current = FixturePulse.Parse(first, null, Environment.TickCount64);
        if (!Valid) throw new InvalidDataException("Fixture not responding.");
        _ = Watch(output, token);
    }

    async Task Watch(StreamReader output, CancellationToken token)
    {
        try
        {
            while (true)
            {
                var line = await output.ReadLineAsync(token).ConfigureAwait(false);
                current = FixturePulse.Parse(line, current, Environment.TickCount64);
                if (current == null) return;
            }
        }
        catch (Exception e) when (e is IOException or OperationCanceledException or ObjectDisposedException) { }
        finally { current = null; }
    }

    bool OwnedWindow(int expected) => window != 0 &&
        GetWindowThreadProcessId(window, out var pid) != 0 &&
        pid == expected && !IsIconic(window);

    bool Responds(int pid)
    {
        // WM_NULL is a no-op. Probe only our own verified child, on a worker
        // with a one-second limit so a hung UI cannot block Stop or NVDA.
        const uint block = 1, abortIfHung = 2, errorOnExit = 0x20;
        return OwnedWindow(pid) &&
            SendMessageTimeoutW(window, 0, 0, 0, block | abortIfHung | errorOnExit, 1000, out _) != 0 &&
            OwnedWindow(pid);
    }

    async Task ProbeLoop(int pid, CancellationToken token)
    {
        try
        {
            while (probing)
            {
                await Task.Delay(500, token).ConfigureAwait(false);
                if (!probing || !Responds(pid)) break;
                Interlocked.Exchange(ref responsiveAt, Environment.TickCount64);
            }
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        finally { probing = false; }
    }

    public bool Valid => !child.HasExited && OwnedWindow(child.Id) &&
        (Independent ? probing && Environment.TickCount64 - Interlocked.Read(ref responsiveAt) <= 3000
                     : current?.Fresh(Environment.TickCount64) == true);

    public nint Handle => Valid ? window : throw new InvalidDataException("Fixture unavailable.");
    public uint Pid => Valid ? (uint)child.Id : throw new InvalidDataException("Fixture unavailable.");

    public void Play(bool muted, bool speech)
    {
        if (!Valid) throw new InvalidDataException("Fixture unavailable.");
        child.StandardInput.WriteLine(muted ? "mute" : speech ? "speech" : "tone");
    }

    public void Dispose()
    {
        probing = false;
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
    const string Phrase = "Follow the river to the village.";
    readonly SoundPlayer tone = new();
    readonly System.Windows.Forms.Timer clock = new() { Interval = 500 };
    readonly Label counter = new() { AutoSize = true };
    readonly Label marker = new() { AutoSize = true, Font = new Font("Segoe UI", 32), Text = "LANTERN" };
    readonly CheckBox freeze = new() { AutoSize = true, Text = "&Freeze counter" };
    readonly FlowLayoutPanel durations = new() { AutoSize = true };
    StreamWriter? pipe;
    bool suppressHeartbeat;
    long generation, changedAt = Environment.TickCount64, resumeAt;
    dynamic? voice;
    int tick;

    protected override bool ShowWithoutActivation => true;

    public TargetWindow(bool independent = false)
    {
        suppressHeartbeat = independent;
        Text = "HoyoVoice capture lab";
        ClientSize = new Size(680, independent ? 420 : 320);
        MinimumSize = new Size(540, 340);
        var panel = new FlowLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(16),
            FlowDirection = FlowDirection.TopDown, AutoScroll = true, WrapContents = false };
        panel.Controls.Add(marker);
        panel.Controls.Add(new Label { AutoSize = true, Text = Phrase });
        if (!independent) panel.Controls.Add(counter);
        panel.Controls.Add(freeze);
        foreach (var (key, seconds) in new[] { (1, 30), (2, 120), (3, 300) })
        {
            var button = new Button { AutoSize = true, Text = $"&{key}. {seconds} s" };
            button.Click += (_, _) =>
            {
                freeze.Focus();
                resumeAt = Environment.TickCount64 + seconds * 1000;
                freeze.Checked = true;
            };
            durations.Controls.Add(button);
        }
        durations.AutoSizeMode = AutoSizeMode.GrowAndShrink;
        panel.Controls.Add(durations);
        bool holdCounter = false;
        var burst = new Button { AutoSize = true, Text = "&Burst headings", Visible = independent };
        var soak = new Button { AutoSize = true, Text = "Ru&n 30 minute test", Visible = independent };
        SoakSchedule? schedule = null;
        freeze.CheckedChanged += (_, _) =>
        {
            holdCounter = false;
            soak.Enabled = burst.Enabled = durations.Enabled = !freeze.Checked;
            if (!freeze.Checked) resumeAt = 0;
            changedAt = Environment.TickCount64;
            var next = new FixturePulse(++generation, freeze.Checked, changedAt, changedAt);
            marker.Text = next.Marker;
            marker.Refresh();
            SendBeat();
        };
        var fault = new Button { AutoSize = true, Text = independent ? "&Hang UI for 8 s" : "Drop &heartbeat" };
        fault.Click += (_, _) =>
        {
            suppressHeartbeat = true;
            fault.Enabled = false;
            // The lab should notice this even while the counter is frozen.
            if (independent) Thread.Sleep(8000);
        };
        panel.Controls.Add(fault);
        var stop = new Button { Text = "S&top fixture", AutoSize = true };
        panel.Controls.Add(stop);
        panel.Controls.Add(burst);
        panel.Controls.Add(soak);
        if (independent)
        {
            var timer = new System.Windows.Forms.Timer();
            FormClosed += (_, _) => timer.Dispose();
            int flips = 0;
            void Flip()
            {
                // Two generations per flip keep the next freeze/unfreeze in phase.
                generation += 2;
                marker.Text = new FixturePulse(generation, false, 0, 0).Marker;
                marker.Refresh();
                if (++flips == 9)
                {
                    timer.Stop();
                    freeze.Enabled = durations.Enabled = burst.Enabled = soak.Enabled = schedule == null;
                    return;
                }
                timer.Interval = flips % 2 == 1 ? 150 : 350;
            }
            timer.Tick += (_, _) => Flip();
            void Burst()
            {
                if (timer.Enabled || freeze.Checked) return;
                freeze.Enabled = durations.Enabled = burst.Enabled = soak.Enabled = false;
                // Force the last changed heading to survive even if OCR was busy
                // and no more frames are delivered after the last flip.
                holdCounter = true;
                flips = 0;
                Flip();
                timer.Start();
            }
            burst.Click += (_, _) => Burst();
            soak.Click += (_, _) =>
            {
                schedule = new SoakSchedule(Environment.TickCount64);
                freeze.Enabled = durations.Enabled = burst.Enabled = soak.Enabled = false;
                soak.Text = "30 minute test running";
            };
            clock.Tick += (_, _) =>
            {
                if (schedule == null) return;
                SoakSchedule.Step step;
                try { step = schedule.Advance(Environment.TickCount64); }
                catch (InvalidDataException) { Close(); return; }
                switch (step)
                {
                    case SoakSchedule.Step.Motion:
                        holdCounter = false;
                        break;
                    case SoakSchedule.Step.Burst:
                        Burst();
                        break;
                    case SoakSchedule.Step.Finish:
                        schedule = null;
                        soak.Text = "Complete. Ru&n 30 minute test again";
                        freeze.Enabled = durations.Enabled = burst.Enabled = soak.Enabled = true;
                        break;
                }
            };
        }
        Controls.Add(panel);
        if (independent)
        {
            // Keep ordinary counter motion away from the heading during resize.
            counter.Dock = DockStyle.Bottom;
            counter.Padding = new Padding(16, 0, 0, 4);
            Controls.Add(counter);
        }
        CancelButton = stop;
        stop.Click += (_, _) => Close();
        Resize += (_, _) => { if (WindowState == FormWindowState.Minimized) Close(); };
        // Keep the external source changing independently of OCR completion.
        clock.Tick += (_, _) =>
        {
            if (resumeAt != 0 && Environment.TickCount64 >= resumeAt) freeze.Checked = false;
            if (!freeze.Checked && !holdCounter) counter.Text = $"Frame {++tick}";
            try
            {
                if (voice is not null && voice.WaitUntilDone(0)) voice!.Speak(Phrase, 1);
            }
            catch { Close(); return; }
            SendBeat();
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

    void SendBeat()
    {
        if (suppressHeartbeat) return;
        try { pipe?.WriteLine($"{generation} {freeze.Checked} {changedAt} {Environment.TickCount64}"); }
        catch (IOException) { Close(); }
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
            pipe = output;
            SendBeat();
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
