using System.Media;
using NAudio.CoreAudioApi;
using NAudio.Wave;

sealed class Fixture : Form
{
    [STAThread]
    static void Main(string[] args)
    {
        ApplicationConfiguration.Initialize();
        if (args.Length == 0 || args is ["--decoy"])
            Application.Run(new Fixture(args.Length != 0));
        else if (args is ["--fixture"] && Console.IsInputRedirected && Console.IsOutputRedirected)
            Application.Run(new TargetWindow());
        else
            MessageBox.Show("Only --decoy is supported.");
    }

    readonly Button start = new() { Text = "&Start separate fixture and capture", AutoSize = true };
    readonly Button stop = new() { Text = "S&top capture", AutoSize = true, Enabled = false };
    readonly CheckBox mute = new() { Text = "Silent fi&xture", AutoSize = true };
    readonly CheckBox speech = new() { Text = "&Voice fixture (SAPI)", AutoSize = true };
    readonly CheckBox benchmark = new() { Text = "Run voice &detection alongside OCR", AutoSize = true, Checked = true };
    readonly Label isolation = new() { AutoSize = true };
    readonly Button snapshot = new() { Text = "R&ead results", AutoSize = true };
    readonly TextBox results = new() { Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Vertical,
        Width = 600, Height = 145, AccessibleName = "Results snapshot" };
    string summary = "";
    bool VoiceActive => speech.Checked && !mute.Checked;
    LabTarget? target;
    Signals? meter;
    readonly Label status = new() { AutoSize = true, Text = "Idle. No capture." };
    readonly Label metrics = new() { AutoSize = true };
    readonly SoundPlayer player = new();
    readonly bool decoy;
    CancellationTokenSource? run;
    long toneChanged;
    bool closing;
    string reason = "";

    Fixture(bool decoy)
    {
        this.decoy = decoy;
        Text = decoy ? "HoyoVoice capture lab" : "HoyoVoice capture controller";
        ClientSize = new Size(720, decoy ? 320 : 575);
        MinimumSize = new Size(600, 340);
        var panel = new FlowLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(16),
            FlowDirection = FlowDirection.TopDown, WrapContents = false, AutoScroll = true };
        Controls.Add(panel);
        panel.Controls.Add(new Label { AutoSize = true, Font = new Font("Segoe UI", 32),
            Text = decoy ? "ORCHID" : "Controller" });
        panel.Controls.AddRange([start, stop, mute]);
        if (!decoy)
        {
            mute.Enabled = false;
            panel.Controls.AddRange([speech, benchmark]);
        }
        panel.Controls.AddRange([status, metrics]);
        if (!decoy) panel.Controls.AddRange([isolation, snapshot, results]);
        snapshot.Click += (_, _) =>
        {
            results.Text = Report();
            results.Focus();
            results.SelectAll();
        };
        status.LiveSetting = System.Windows.Forms.Automation.AutomationLiveSetting.Polite;
        if (decoy)
        {
            start.Text = "&Play comparison tone only";
            stop.Text = "S&top comparison tone";
        }
        start.Click += async (_, _) => await Run();
        stop.Click += (_, _) => Stop("Stopped.");
        mute.CheckedChanged += (_, _) =>
        {
            if (mute.Checked) meter?.BeginIsolation();
            else meter?.EndIsolation();
            speech.Enabled = !mute.Checked;
            UpdateSound();
        };
        speech.CheckedChanged += (_, _) => UpdateSound();
        CancelButton = stop;
        FormClosing += (_, e) =>
        {
            if (run == null) return;
            closing = true;
            e.Cancel = true;
            Stop("Closed.");
        };
        Resize += (_, _) =>
        {
            if (WindowState == FormWindowState.Minimized) Stop("Window minimized.");
        };
        FormClosed += (_, _) => player.Dispose();
    }

    string Report() => string.Join(Environment.NewLine, status.Text, summary,
        meter?.IsolationStatus ?? isolation.Text);

    void UpdateSound()
    {
        toneChanged = Environment.TickCount64;
        if (run == null || run.IsCancellationRequested) return;
        try
        {
            if (decoy) Play();
            else if (meter != null && target != null)
            {
                if (VoiceActive) meter.SpeechMode = true;
                target.Play(mute.Checked, speech.Checked);
            }
        }
        catch { Stop("Audio playback failed."); }
    }

    void Play()
    {
        player.Stop();
        player.Stream?.Dispose();
        player.Stream = Signals.Wave(mute.Checked ? 0 : Signals.Decoy);
        player.PlayLooping();
    }

    void Stop(string message)
    {
        if (run == null || run.IsCancellationRequested) return;
        reason = message;
        status.Text = "Stopping.";
        metrics.Text = "";
        player.Stop();
        run.Cancel();
    }

    async Task Run()
    {
        using var lifetime = new CancellationTokenSource();
        run = lifetime;
        var token = lifetime.Token;
        reason = "Stopped.";
        benchmark.Enabled = false;
        summary = results.Text = isolation.Text = "";
        stop.Enabled = true;
        stop.Focus();
        start.Enabled = false;
        try
        {
            if (decoy)
            {
                Play();
                status.Text = "Comparison only. No capture.";
                await Task.Delay(Timeout.Infinite, token);
                return;
            }
            status.Text = "Loading local OCR.";
            using var reader = new MarkerReader();
            await reader.Ready(token).WaitAsync(TimeSpan.FromSeconds(45), token);
            using var vad = benchmark.Checked ? new VadBenchmark() : null;
            if (vad != null)
            {
                status.Text = "Loading Silero voice detection.";
                await vad.Ready(token).WaitAsync(TimeSpan.FromSeconds(45), token);
            }
            status.Text = "Opening separate fixture.";
            using var fixture = new LabTarget();
            await fixture.Ready(token);
            status.Text = "Starting audio.";
            var pending = new WasapiRecorderBuilder()
                .WithProcessLoopback(fixture.Pid, ProcessLoopbackMode.IncludeTargetProcessTree)
                .WithFormat(new WaveFormat(Signals.Rate, 16, 2))
                .BuildAsync();
            WasapiRecorder audio;
            try { audio = await pending.WaitAsync(TimeSpan.FromSeconds(10), token); }
            catch
            {
                _ = pending.ContinueWith(t => t.Result.Dispose(), TaskContinuationOptions.OnlyOnRanToCompletion);
                throw;
            }
            await using var recorder = audio;
            token.ThrowIfCancellationRequested();
            status.Text = "Starting window capture.";
            using var feed = new WindowFeed(fixture);
            var signals = new Signals();
            recorder.DataAvailable += (bytes, flags, _, _) =>
            {
                bool silent = (flags & AudioClientBufferFlags.Silent) != 0;
                signals.Accept(bytes, silent, (flags & AudioClientBufferFlags.DataDiscontinuity) != 0);
                vad?.Accept(bytes, silent);
            };
            recorder.RecordingStopped += (_, _) => signals.Stopped = true;
            var format = recorder.WaveFormat;
            if (format.SampleRate != Signals.Rate || format.BitsPerSample != 16 ||
                format.Channels != 2 || format.Encoding != WaveFormatEncoding.Pcm)
                throw new InvalidDataException("Unexpected process audio format.");
            recorder.StartRecording();
            mute.Enabled = true;
            target = fixture;
            meter = signals;
            UpdateSound();
            status.Text = "Capturing separate fixture only.";
            try { await Measure(feed, reader, signals, vad, token); }
            finally
            {
                signals.EndIsolation();
                isolation.Text = signals.IsolationStatus;
                vad?.Check();
            }
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        catch (InvalidDataException ex) { reason = "Stopped. " + ex.Message; }
        catch (Exception ex) { reason = $"Stopped. {status.Text} {ex.GetType().Name} (0x{ex.HResult:X8})"; }
        finally
        {
            player.Stop();
            player.Stream?.Dispose();
            player.Stream = null;
            meter = null;
            target = null;
            run = null;
            if (!decoy)
            {
                mute.Checked = false;
                mute.Enabled = false;
            }
            metrics.Text = "";
            status.Text = reason;
            results.Text = Report();
            benchmark.Enabled = true;
            start.Enabled = true;
            if (!closing) start.Focus();
            stop.Enabled = false;
            if (closing) Close();
        }
    }

    async Task Measure(WindowFeed feed, MarkerReader reader, Signals audio, VadBenchmark? vad, CancellationToken token)
    {
        long lastFrame = Environment.TickCount64, lastMatch = lastFrame;
        var stats = new OcrStats();
        void Check()
        {
            audio.Check(feed.Closed, lastFrame, Environment.TickCount64);
            vad?.Check();
            isolation.Text = audio.IsolationStatus;
        }
        while (true)
        {
            await Task.Delay(250, token);
            Check();
            var jpeg = await feed.ReadAsync().WaitAsync(TimeSpan.FromSeconds(3), token);
            if (jpeg == null) continue;
            lastFrame = Environment.TickCount64;
            var result = reader.Check(jpeg, token);
            while (!result.IsCompleted)
            {
                await Task.WhenAny(result, Task.Delay(50, token));
                token.ThrowIfCancellationRequested();
                Check();
            }
            bool matched = await result;
            long latency = Environment.TickCount64 - lastFrame;
            token.ThrowIfCancellationRequested();
            Check();
            if (!VoiceActive && Environment.TickCount64 - toneChanged > 500) audio.SpeechMode = false;
            if (!VoiceActive && Environment.TickCount64 - toneChanged > 3000 && audio.HeardTarget == mute.Checked)
                throw new InvalidDataException("Target tone disagrees with the silent setting.");
            if (matched) lastMatch = Environment.TickCount64;
            if (Environment.TickCount64 - lastMatch > 5000)
                throw new InvalidDataException("Fixture text missing.");
            stats.Add(latency, matched);
            string source = VoiceActive ? "Voice selected" :
                audio.HeardTarget ? "Tone present" : "Tone absent";
            metrics.Text = $"Marker {(matched ? "found" : "missing")}. OCR {latency} ms. {source}.";
            summary = string.Join(Environment.NewLine, metrics.Text, stats.ToString(),
                vad?.Summary ?? "Voice detection disabled.");
        }
    }
}
