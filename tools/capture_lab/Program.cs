using System.Media;
using System.Diagnostics;
using NAudio.CoreAudioApi;
using NAudio.Wave;

sealed class Fixture : Form
{
    [STAThread]
    static void Main(string[] args)
    {
        ApplicationConfiguration.Initialize();
        if (args is ["--audio-child"] && Console.IsInputRedirected && Console.IsOutputRedirected)
            AudioChildRunner.Run();
        else if (args.Length is 1 or 2 &&
            args[0] is "--fixture" or "--independent-fixture" or "--gpu-fixture" &&
            (args.Length == 1 || args[1] == "--child-audio") &&
            Console.IsInputRedirected && Console.IsOutputRedirected)
        {
            bool childAudio = args.Length == 2;
            if (args[0] == "--gpu-fixture") Application.Run(new GpuTargetWindow(childAudio));
            else Application.Run(new TargetWindow(args[0] == "--independent-fixture", childAudio));
        }
        else if (args is ["--decoy"])
            Application.Run(new Fixture(decoy: true, independentMode: false, gpuMode: false, childAudioMode: false));
        else if (args.All(a => a is "--independent" or "--gpu" or "--child-audio"))
            Application.Run(new Fixture(decoy: false,
                independentMode: args.Contains("--independent") || args.Contains("--gpu"),
                gpuMode: args.Contains("--gpu"),
                childAudioMode: args.Contains("--child-audio")));
        else
            MessageBox.Show("Use --independent, --gpu, --child-audio or --decoy.");
    }

    readonly Font headingFont = new("Segoe UI", 32);
    readonly Button start = new() { Text = "&Start separate fixture and capture", AutoSize = true };
    readonly Button pickTarget = new() { Text = "Pic&k lab target...", AutoSize = true };
    readonly Button stop = new() { Text = "S&top capture", AutoSize = true, Enabled = false };
    readonly CheckBox mute = new() { Text = "Silent fi&xture", AutoSize = true };
    readonly CheckBox speech = new() { Text = "&Voice fixture (SAPI)", AutoSize = true };
    readonly CheckBox benchmark = new() { Text = "Run voice &detection alongside OCR", AutoSize = true, Checked = true };
    readonly CheckBox independent = new() { Text = "&Independent window (no scene signals)", AutoSize = true };
    readonly CheckBox gpu = new() { Text = "&GPU swapchain fixture (D3D11)", AutoSize = true };
    readonly CheckBox childAudio = new() { Text = "&Child audio process", AutoSize = true };
    readonly Button drop = new() { Text = "Si&mulate frame loss", AutoSize = true, Enabled = false };
    bool dropFrames;
    readonly Label isolation = new() { AutoSize = true };
    readonly Button snapshot = new() { Text = "R&ead results", AutoSize = true };
    readonly TextBox results = new() { Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Vertical,
        Width = 600, Height = 165, AccessibleName = "Results snapshot" };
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

    Fixture(bool decoy, bool independentMode, bool gpuMode, bool childAudioMode)
    {
        this.decoy = decoy;
        independent.Checked = independentMode || gpuMode;
        gpu.Checked = gpuMode;
        childAudio.Checked = childAudioMode;
        Text = decoy ? "HoyoVoice capture lab" : "HoyoVoice capture controller";
        ClientSize = new Size(720, decoy ? 320 : 760);
        MinimumSize = new Size(600, 340);
        var panel = new FlowLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(16),
            FlowDirection = FlowDirection.TopDown, WrapContents = false, AutoScroll = true };
        Controls.Add(panel);
        panel.Controls.Add(new Label { AutoSize = true, Font = headingFont,
            Text = decoy ? "ORCHID" : "Controller" });
        if (decoy)
            panel.Controls.AddRange([start, stop, mute]);
        else
        {
            mute.Enabled = false;
            panel.Controls.AddRange([start, pickTarget, stop, mute, speech, benchmark, independent, gpu, childAudio]);
        }
        panel.Controls.AddRange([status, metrics]);
        if (!decoy) panel.Controls.AddRange([isolation, snapshot, results, drop]);
        gpu.CheckedChanged += (_, _) =>
        {
            if (gpu.Checked && !independent.Checked) independent.Checked = true;
        };
        independent.CheckedChanged += (_, _) =>
        {
            if (!independent.Checked && gpu.Checked) gpu.Checked = false;
        };
        pickTarget.Click += async (_, _) =>
        {
            if (run != null) return;
            using var dlg = new ConsentDialog(gpu.Checked);
            if (dlg.ShowDialog(this) == DialogResult.OK && dlg.Approved is ConsentCandidate approved)
            {
                independent.Checked = approved.IndependentMode;
                gpu.Checked = approved.GpuSwapchain;
                status.Text = $"Consent confirmed. {approved.DisplayLabel}";
                await Run();
            }
            else
            {
                status.Text = "Target selection cancelled. No capture.";
                pickTarget.Focus();
            }
        };
        drop.Click += (_, _) =>
        {
            dropFrames = true;
            drop.Enabled = false;
            status.Text = "Simulating frame loss.";
        };
        snapshot.Click += (_, _) =>
        {
            bool alreadyFocused = results.Focused;
            int prevLength = results.TextLength;
            string report = Report();
            results.Text = report;
            results.Focus();
            results.SelectAll();
            if (alreadyFocused && report.Length == prevLength)
                results.AccessibilityObject.RaiseAutomationNotification(
                    System.Windows.Forms.Automation.AutomationNotificationKind.ActionCompleted,
                    System.Windows.Forms.Automation.AutomationNotificationProcessing.ImportantMostRecent,
                    report);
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
        FormClosed += (_, _) =>
        {
            player.Dispose();
            headingFont.Dispose();
        };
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
        independent.Enabled = gpu.Enabled = childAudio.Enabled = benchmark.Enabled = pickTarget.Enabled = false;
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
            status.Text = gpu.Checked ? "Opening separate D3D11 GPU fixture." : "Opening separate fixture.";
            using var fixture = new LabTarget(independent.Checked, gpu.Checked, childAudio.Checked);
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
            using var feed = new WindowFeed(fixture, fixture.Independent);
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
            dropFrames = false;
            drop.Enabled = true;
            mute.Enabled = true;
            target = fixture;
            meter = signals;
            UpdateSound();
            status.Text = "Capturing separate fixture only.";
            try
            {
                if (fixture.Independent) await MeasureIndependent(feed, reader, signals, vad, token);
                else await Measure(fixture, feed, reader, signals, vad, token);
            }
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
                drop.Enabled = false;
                mute.Checked = false;
                mute.Enabled = false;
            }
            metrics.Text = "";
            status.Text = reason;
            results.Text = Report();
            independent.Enabled = gpu.Enabled = childAudio.Enabled = benchmark.Enabled = pickTarget.Enabled = true;
            start.Enabled = true;
            if (!closing) start.Focus();
            stop.Enabled = false;
            if (closing) Close();
        }
    }

    void CheckHealth(WindowFeed feed, MarkerReader reader, Signals audio,
        VadBenchmark? vad, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        if (feed.Closed) throw new InvalidDataException("Fixture or capture session unavailable.");
        if (reader.Exited) throw new InvalidDataException("OCR worker stopped.");
        long now = Environment.TickCount64;
        audio.Check(now);
        vad?.Check();
        isolation.Text = audio.IsolationStatus;
        if (!VoiceActive && now - toneChanged > 500) audio.SpeechMode = false;
        if (!VoiceActive && now - toneChanged > 3000 && audio.HeardTarget == mute.Checked)
            throw new InvalidDataException("Target tone disagrees with the silent setting.");
    }

    async Task MeasureIndependent(WindowFeed feed, MarkerReader reader,
        Signals audio, VadBenchmark? vad, CancellationToken token)
    {
        var scene = new IndependentScene(Environment.TickCount64);
        var queue = new ReadingQueue();
        var soak = new SoakStats();
        var stats = new OcrStats();
        void Check()
        {
            CheckHealth(feed, reader, audio, vad, token);
            scene.Check(Environment.TickCount64);
            soak.Poll();
        }

        void Display()
        {
            long now = Environment.TickCount64;
            string source = VoiceActive ? "Voice selected" :
                audio.HeardTarget ? "Tone present" : "Tone absent";
            metrics.Text = $"{scene.State(now)}. {source}.";
            string targetKind = target?.Gpu == true ? "D3D11 GPU swapchain" : "WinForms fixture";
            string audioTree = target?.ChildAudio == true ? "child process tree" : "fixture process";
            summary = string.Join(Environment.NewLine, "Independent mode.", metrics.Text, scene.Summary(now), feed.Diagnostics,
                queue.Summary, stats.ToString(), vad?.Summary ?? "Voice detection disabled.", soak.Summary,
                $"Target: {targetKind}. Audio: {audioTree}.");
        }

        async Task PollPrimary(bool allowForce)
        {
            if (dropFrames)
            {
                queue.Clear();
                feed.Drain();
                return;
            }
            var next = await feed.SampleAsync(allowForce && scene.Retry).WaitAsync(TimeSpan.FromSeconds(3), token);
            Check();
            if (dropFrames)
            {
                return;
            }
            long now = Environment.TickCount64;
            scene.Frame(next.Kind, now);
            queue.Offer(next, feed.HeadingRevision, now);
        }

        async Task<bool> Verify(bool queued)
        {
            FrameKind proof;
            try { proof = await feed.ProbeAsync(Check, token); }
            finally { Display(); }
            Check();
            scene.Probe(proof, Environment.TickCount64, queued);
            if (proof != FrameKind.Unchanged) queue.Clear();
            return proof == FrameKind.Unchanged;
        }

        try
        {
            while (true)
            {
                await Task.Delay(queue.HasFrame ? 50 : 250, token);
                Check();
                await PollPrimary(allowForce: true);
                Display();
                long now = Environment.TickCount64;
                bool verifying = scene.NeedsProbe(now);
                if (verifying && !await Verify(false)) continue;
                if (dropFrames) continue;
                var input = queue.Take(now);
                if (input.Jpeg == null) continue;

                // A final repaint can sit behind a slow OCR request. Require a
                // fresh match on the same item before using an aged JPEG.
                if (!verifying && queue.NeedsCheck(input, Stopwatch.GetElapsedTime(0)) &&
                    !await Verify(true)) continue;
                if (dropFrames) continue;

                long requested = Environment.TickCount64;
                var result = reader.Check(input.Jpeg, token).WaitAsync(TimeSpan.FromSeconds(3), token);
                while (!result.IsCompleted)
                {
                    await Task.WhenAny(result, Task.Delay(50, token));
                    Check();
                    if (!result.IsCompleted) await PollPrimary(allowForce: false);
                }
                string? marker = await result;
                long received = Environment.TickCount64;
                Check();
                // Include the repaint that raced OCR completion. Always consume
                // the worker reply even when a newer heading superseded it.
                await PollPrimary(allowForce: false);
                if (dropFrames || !queue.AcceptReply(input, feed.HeadingRevision)) continue;
                stats.Add(received - requested, marker != null);
                if (scene.Read(marker, requested, received))
                    status.Text = $"Independent capture. Marker found. {marker}.";
                Display();
            }
        }
        finally
        {
            soak.Poll(final: true);
            Display();
        }
    }

    async Task Measure(LabTarget fixture, WindowFeed feed, MarkerReader reader,
        Signals audio, VadBenchmark? vad, CancellationToken token)
    {
        var scene = new StaticScene(Environment.TickCount64);
        var stats = new OcrStats();
        long idleMs = 0, frozenAt = 0;
        int idleFrames = 0;
        string reading = "Waiting for first marker.";

        FixturePulse Check()
        {
            CheckHealth(feed, reader, audio, vad, token);
            var state = fixture.State;
            long now = Environment.TickCount64;
            long prior = scene.Generation;
            scene.Check(state.Generation, state.Frozen, state.ChangedAt, now);
            if (prior != scene.Generation)
            {
                if (state.Frozen)
                {
                    frozenAt = state.ChangedAt;
                    idleFrames = 0;
                }
                else idleMs = state.ChangedAt - frozenAt;
                reading = state.Frozen ? "Static fixture. OCR idle." : "Waiting for the new marker.";
                status.Text = reading;
                results.Clear();
            }
            return state;
        }

        void Display()
        {
            string source = VoiceActive ? "Voice selected" :
                audio.HeardTarget ? "Tone present" : "Tone absent";
            metrics.Text = $"{reading} {source}.";
            long duration = scene.Frozen ? Environment.TickCount64 - frozenAt : idleMs;
            string recovery = scene.RecoveryMs is long ms ? $" Last recovery {ms} ms." : "";
            string audioTree = fixture.ChildAudio ? "child process tree" : "fixture process";
            summary = string.Join(Environment.NewLine, metrics.Text, stats.ToString(),
                $"Static {duration / 1000.0:F1} s, {idleFrames} frames drained. Recoveries {scene.Recoveries}.{recovery} " +
                $"Discarded OCR replies {scene.Discarded}.",
                vad?.Summary ?? "Voice detection disabled.",
                $"Target: WinForms fixture. Audio: {audioTree}.");
        }

        while (true)
        {
            await Task.Delay(250, token);
            var state = Check();
            Display();
            if (scene.Frozen || dropFrames)
            {
                int drained = feed.Drain();
                if (scene.Frozen) idleFrames += drained;
                continue;
            }

            var jpeg = await feed.ReadAsync().WaitAsync(TimeSpan.FromSeconds(3), token);
            Check();
            long requested = Environment.TickCount64;
            if (jpeg == null || !scene.BeginRead(state.Generation, requested)) continue;
            // Always consume the reply, even if a transition invalidates this
            // request. Leaving it in the pipe would shift every subsequent read.
            var result = reader.Check(jpeg, token).WaitAsync(TimeSpan.FromSeconds(3), token);
            while (!result.IsCompleted)
            {
                await Task.WhenAny(result, Task.Delay(50, token));
                Check();
                if (scene.Frozen) Display();
            }
            string? marker = await result;
            Check();
            long now = Environment.TickCount64;
            bool matched = marker == state.Marker;
            int before = scene.Recoveries;
            if (dropFrames || !scene.Complete(state.Generation, matched, now)) continue;
            stats.Add(now - requested, matched);
            reading = matched ? $"Marker found. {marker}." : "Expected marker missing.";
            reading += $" OCR {now - requested} ms.";
            if (scene.Recoveries != before) status.Text = $"Capture resumed. {marker} confirmed.";
            Display();
        }
    }
}
