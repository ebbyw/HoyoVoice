using System.Diagnostics;
using System.Media;

// Spawns a separate --audio-child process under the synthetic target so the
// target window itself produces zero audio. Proves WASAPI IncludeTargetProcessTree
// captures child-process audio while still excluding NVDA, HoyoVoice and ORCHID.
sealed class AudioChildHost : IDisposable
{
    readonly Process child;
    public int ChildPid { get; }

    public AudioChildHost()
    {
        var path = Environment.ProcessPath;
        if (!string.Equals(Path.GetFileName(path), "CaptureLab.exe", StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("Run CaptureLab.exe directly.");
        child = Process.Start(new ProcessStartInfo(path!, "--audio-child")
        {
            UseShellExecute = false,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            CreateNoWindow = true
        }) ?? throw new IOException("Unable to start audio child.");

        try
        {
            var nonce = Guid.NewGuid().ToString("N");
            child.StandardInput.WriteLine(nonce);
            child.StandardInput.Flush();
            var task = Task.Run(() => child.StandardOutput.ReadLine());
            if (!task.Wait(TimeSpan.FromSeconds(5)))
                throw new InvalidDataException("Audio child handshake timed out.");
            var reply = task.Result;
            if (reply?.Split(' ') is not [var echoed, var pidText] || echoed != nonce ||
                !int.TryParse(pidText, out int pid) || pid != child.Id)
                throw new InvalidDataException("Audio child handshake failed.");
            ChildPid = pid;
        }
        catch
        {
            Dispose();
            throw;
        }
    }

    public void SetMode(string mode)
    {
        if (child.HasExited) throw new InvalidDataException("Audio child exited.");
        child.StandardInput.WriteLine(mode);
        child.StandardInput.Flush();
    }

    public void Dispose()
    {
        try
        {
            try { child.StandardInput.Close(); }
            catch (IOException) { }
            if (!child.WaitForExit(300)) child.Kill(entireProcessTree: true);
        }
        catch { }
        finally { child.Dispose(); }
    }
}

// Hidden STA message-pump runner for --audio-child. Owns tone/SAPI playback and
// exits immediately on EOF or broken parent pipe so no orphan process remains.
sealed class AudioChildRunner : ApplicationContext
{
    const string Phrase = "Follow the river to the village.";
    readonly SoundPlayer tone = new();
    readonly System.Windows.Forms.Timer clock = new() { Interval = 500 };
    readonly SynchronizationContext ui;
    dynamic? voice;
    bool disposed;

    AudioChildRunner()
    {
        ui = SynchronizationContext.Current ?? new WindowsFormsSynchronizationContext();
        clock.Tick += (_, _) =>
        {
            try
            {
                if (voice is not null && voice.WaitUntilDone(0)) voice!.Speak(Phrase, 1);
            }
            catch { Shutdown(); }
        };
        clock.Start();
        _ = Task.Run(ReadLoop);
    }

    public static void Run()
    {
        using var runner = new AudioChildRunner();
        Application.Run(runner);
    }

    void ReadLoop()
    {
        try
        {
            using var input = new StreamReader(Console.OpenStandardInput());
            using var output = new StreamWriter(Console.OpenStandardOutput()) { AutoFlush = true };
            var nonce = input.ReadLine();
            if (!Guid.TryParseExact(nonce, "N", out _)) return;
            output.WriteLine($"{nonce} {Environment.ProcessId}");
            while (input.ReadLine() is { } mode)
            {
                if (mode is not ("mute" or "tone" or "speech")) return;
                ui.Post(_ => ApplyMode(mode), null);
            }
        }
        catch { }
        finally { ui.Post(_ => Shutdown(), null); }
    }

    void ApplyMode(string mode)
    {
        if (disposed) return;
        try
        {
            StopPlayback();
            if (mode == "speech")
            {
                voice = Activator.CreateInstance(Type.GetTypeFromProgID("SAPI.SpVoice", true)!)!;
                voice.Speak(Phrase, 1);
            }
            else
            {
                tone.Stream = Signals.Wave(mode == "mute" ? 0 : Signals.Target);
                tone.PlayLooping();
            }
        }
        catch { Shutdown(); }
    }

    void StopPlayback()
    {
        tone.Stop();
        tone.Stream?.Dispose();
        tone.Stream = null;
        if (voice is not null)
        {
            try { voice.Speak("", 3); }
            catch { }
            voice = null;
        }
    }

    void Shutdown()
    {
        if (disposed) return;
        disposed = true;
        clock.Stop();
        clock.Dispose();
        StopPlayback();
        tone.Dispose();
        ExitThread();
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing && !disposed)
        {
            disposed = true;
            clock.Stop();
            clock.Dispose();
            StopPlayback();
            tone.Dispose();
        }
        base.Dispose(disposing);
    }
}
