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
        else
            MessageBox.Show("Only --decoy is supported.");
    }

    readonly Button start = new() { Text = "&Start this window and lab audio", AutoSize = true };
    readonly Button stop = new() { Text = "S&top capture", AutoSize = true, Enabled = false };
    readonly CheckBox mute = new() { Text = "Silent fi&xture", AutoSize = true };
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
        Text = "HoyoVoice capture lab";
        ClientSize = new Size(720, 320);
        MinimumSize = new Size(600, 340);
        var panel = new FlowLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(16),
            FlowDirection = FlowDirection.TopDown, WrapContents = false, AutoScroll = true };
        Controls.Add(panel);
        panel.Controls.Add(new Label { AutoSize = true, Font = new Font("Segoe UI", 32),
            Text = decoy ? "ORCHID" : "LANTERN" });
        panel.Controls.AddRange([start, stop, mute, status, metrics]);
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
            toneChanged = Environment.TickCount64;
            if (run == null || run.IsCancellationRequested || player.Stream == null) return;
            try { Play(); }
            catch { Stop("Audio playback failed."); }
        };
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

    void Play()
    {
        player.Stop();
        player.Stream?.Dispose();
        player.Stream = Signals.Wave(mute.Checked ? 0 : decoy ? Signals.Decoy : Signals.Target);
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
            status.Text = "Starting audio.";
            var pending = new WasapiRecorderBuilder()
                .WithProcessLoopback((uint)Environment.ProcessId, ProcessLoopbackMode.IncludeTargetProcessTree)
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
            using var feed = new WindowFeed(this);
            var signals = new Signals();
            recorder.DataAvailable += (bytes, flags, _, _) =>
                signals.Accept(bytes, (flags & AudioClientBufferFlags.Silent) != 0);
            recorder.RecordingStopped += (_, _) => signals.Stopped = true;
            var format = recorder.WaveFormat;
            if (format.SampleRate != Signals.Rate || format.BitsPerSample != 16 ||
                format.Channels != 2 || format.Encoding != WaveFormatEncoding.Pcm)
                throw new InvalidDataException("Unexpected process audio format.");
            recorder.StartRecording();
            Play();
            toneChanged = Environment.TickCount64;
            status.Text = "Capturing this fixture only.";
            await Measure(feed, reader, signals, token);
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        catch (InvalidDataException ex) { reason = "Stopped. " + ex.Message; }
        catch (Exception ex) { reason = $"Stopped. {status.Text} {ex.GetType().Name} (0x{ex.HResult:X8})"; }
        finally
        {
            player.Stop();
            player.Stream?.Dispose();
            player.Stream = null;
            run = null;
            metrics.Text = "";
            status.Text = reason;
            start.Enabled = true;
            if (!closing) start.Focus();
            stop.Enabled = false;
            if (closing) Close();
        }
    }

    async Task Measure(WindowFeed feed, MarkerReader reader, Signals audio, CancellationToken token)
    {
        long lastFrame = Environment.TickCount64, lastMatch = lastFrame;
        int samples = 0;
        while (true)
        {
            await Task.Delay(250, token);
            audio.Check(feed.Closed, lastFrame, Environment.TickCount64);
            var jpeg = await feed.ReadAsync().WaitAsync(TimeSpan.FromSeconds(3), token);
            if (jpeg == null) continue;
            lastFrame = Environment.TickCount64;
            long requested = lastFrame;
            var result = reader.Check(jpeg, token);
            while (!result.IsCompleted)
            {
                await Task.WhenAny(result, Task.Delay(50, token));
                token.ThrowIfCancellationRequested();
                audio.Check(feed.Closed, lastFrame, Environment.TickCount64);
            }
            bool matched = await result;
            long latency = Environment.TickCount64 - requested;
            token.ThrowIfCancellationRequested();
            audio.Check(feed.Closed, lastFrame, Environment.TickCount64);
            if (Environment.TickCount64 - toneChanged > 3000 && audio.HeardTarget == mute.Checked)
                throw new InvalidDataException("Target tone disagrees with the silent setting.");
            if (matched) lastMatch = Environment.TickCount64;
            if (Environment.TickCount64 - lastMatch > 5000)
                throw new InvalidDataException("Fixture text missing.");
            metrics.Text = $"Sample {++samples}. Marker {(matched ? "found" : "missing")}. " +
                $"OCR {latency} ms. Target tone {(audio.HeardTarget ? "present" : "absent")}.";
        }
    }
}
