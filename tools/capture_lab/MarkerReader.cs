using System.Diagnostics;

sealed class MarkerReader : IDisposable
{
    // Run from the repository root, never through a shell or a network listener.
    readonly Process worker = Process.Start(new ProcessStartInfo(
        Path.GetFullPath(@".venv\Scripts\python.exe"), "-I tools/capture_lab/marker.py")
    {
        UseShellExecute = false, CreateNoWindow = true,
        RedirectStandardInput = true, RedirectStandardOutput = true
    }) ?? throw new IOException();

    public bool Exited => worker.HasExited;

    public async Task Ready(CancellationToken token)
    {
        if (await worker.StandardOutput.ReadLineAsync(token) != "ready")
            throw new IOException();
    }

    public async Task<string?> Check(byte[] jpeg, CancellationToken token)
    {
        var input = worker.StandardInput.BaseStream;
        await input.WriteAsync(BitConverter.GetBytes(jpeg.Length), token);
        await input.WriteAsync(jpeg, token);
        await input.FlushAsync(token);
        return await worker.StandardOutput.ReadLineAsync(token) switch
        {
            "LANTERN" => "LANTERN",
            "BEACON" => "BEACON",
            "unknown" => null,
            "mixed" => throw new InvalidDataException("Conflicting fixture markers."),
            "foreign" => throw new InvalidDataException("Unexpected fixture text."),
            _ => throw new InvalidDataException("Invalid OCR response.")
        };
    }

    public void Dispose()
    {
        try { if (!worker.HasExited) worker.Kill(); }
        finally { worker.Dispose(); }
    }
}
