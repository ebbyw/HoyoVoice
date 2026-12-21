using System.Buffers;
using System.Diagnostics;
using System.Runtime.InteropServices.WindowsRuntime;
using System.Runtime.InteropServices;
using Windows.Graphics.Capture;
using Windows.Graphics.DirectX;
using Windows.Graphics.DirectX.Direct3D11;
using Windows.Graphics.Imaging;
using Windows.Storage.Streams;
using WinRT;

sealed class WindowFeed : IDisposable
{
    [ComImport, Guid("3628e81b-3cac-4c60-b7f4-23ce0e0c3356"),
     InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IGraphicsCaptureItemInterop
    {
        nint CreateForWindow(nint hwnd, in Guid iid);
    }

    [DllImport("d3d11.dll", PreserveSig = false)]
    static extern void D3D11CreateDevice(nint adapter, int driver, nint software,
        uint flags, nint levels, uint count, uint sdk, out nint device,
        nint selectedLevel, nint context);

    [DllImport("d3d11.dll", PreserveSig = false)]
    static extern void CreateDirect3D11DeviceFromDXGIDevice(nint dxgi, out nint device);

    static IDirect3DDevice CreateDevice()
    {
        // D3D_DRIVER_TYPE_HARDWARE, BGRA support, D3D11_SDK_VERSION.
        D3D11CreateDevice(0, 1, 0, 0x20, 0, 0, 7, out var d3d, 0, 0);
        nint dxgi = 0, winrt = 0;
        try
        {
            var iid = new Guid("54ec77fa-1377-44e6-8c32-88fd5f44c84c");
            Marshal.ThrowExceptionForHR(Marshal.QueryInterface(d3d, in iid, out dxgi));
            CreateDirect3D11DeviceFromDXGIDevice(dxgi, out winrt);
            return MarshalInterface<IDirect3DDevice>.FromAbi(winrt);
        }
        finally
        {
            if (winrt != 0) Marshal.Release(winrt);
            if (dxgi != 0) Marshal.Release(dxgi);
            Marshal.Release(d3d);
        }
    }

    const DirectXPixelFormat Format = DirectXPixelFormat.B8G8R8A8UIntNormalized;
    readonly GraphicsCaptureItem item;
    readonly IDirect3DDevice device;
    readonly Direct3D11CaptureFramePool pool;
    readonly GraphicsCaptureSession session;
    Windows.Graphics.SizeInt32 size;
    readonly LabTarget target;
    volatile bool closed;
    public bool Closed => closed || !target.Valid;
    TimeSpan? previous;

    public WindowFeed(LabTarget fixture, bool independent = false)
    {
        target = fixture;
        if (!GraphicsCaptureSession.IsSupported()) throw new NotSupportedException();
        var iid = new Guid("79c3f95b-31f7-4ec2-a464-632ef5d30760");
        var interop = GraphicsCaptureItem.As<IGraphicsCaptureItemInterop>();
        var ptr = interop.CreateForWindow(fixture.Handle, in iid);
        try { item = GraphicsCaptureItem.FromAbi(ptr); }
        finally { Marshal.Release(ptr); }

        try
        {
            if (!fixture.Valid) throw new InvalidDataException("Fixture unavailable.");
            size = item.Size;
            device = CreateDevice();
            pool = Direct3D11CaptureFramePool.CreateFreeThreaded(device, Format, 2, size);
            session = pool.CreateCaptureSession(item);
            if (independent) session.IsCursorCaptureEnabled = false;
            item.Closed += OnClosed;
            if (Closed) throw new InvalidDataException("Fixture unavailable.");
            session.StartCapture();
        }
        catch { Dispose(); throw; }
    }

    void OnClosed(GraphicsCaptureItem sender, object args) => closed = true;

    // Drain at most the two pool slots. A repaint or resize while the fixture
    // is static must not leave a pre-resume frame queued behind the new marker.
    public int Drain()
    {
        for (int i = 0; i < 2; i++)
        {
            using var frame = pool.TryGetNextFrame();
            if (frame == null) return i;
            previous = frame.SystemRelativeTime;
        }
        return 2;
    }

    [DllImport("user32.dll")]
    static extern uint GetDpiForWindow(nint hwnd);

    readonly PixelGate gate = new();
    public long HeadingRevision => gate.HeadingRevision;
    int rejected, aged, probeRejected;
    public string Diagnostics => $"Rejected timestamps: primary {rejected}, probes {probeRejected}. Primary outside age window {aged}, non-increasing {rejected - aged}.";

    public async Task<byte[]?> ReadAsync() => (await ReadFrame(false, false)).Jpeg;

    public Task<Sample> SampleAsync(bool force = false) => ReadFrame(true, force);

    FrameKind Compare(SoftwareBitmap bitmap, bool force = false, bool remember = true)
    {
        if (bitmap.BitmapPixelFormat != BitmapPixelFormat.Bgra8)
            throw new InvalidDataException("Unexpected capture format.");
        int length = checked(bitmap.PixelWidth * bitmap.PixelHeight * 4);
        byte[] pixels = ArrayPool<byte>.Shared.Rent(length);
        try
        {
            bitmap.CopyToBuffer(pixels.AsBuffer(0, length));
            return gate.Compare(bitmap.PixelWidth, bitmap.PixelHeight, pixels.AsSpan(0, length),
                force, remember, GetDpiForWindow(target.Handle));
        }
        finally { ArrayPool<byte>.Shared.Return(pixels, clearArray: true); }
    }

    async Task<Sample> ReadFrame(bool independent, bool force)
    {
        if (Closed) throw new InvalidDataException("Fixture unavailable.");
        var frame = pool.TryGetNextFrame();
        if (frame == null) return default;
        if (independent)
        {
            // Two slots. Prefer the newest capture after a slow OCR read.
            try
            {
                var newer = pool.TryGetNextFrame();
                if (newer != null)
                {
                    frame.Dispose();
                    frame = newer;
                }
            }
            catch { frame.Dispose(); throw; }
        }
        var next = frame.ContentSize;
        if (next.Width != size.Width || next.Height != size.Height)
        {
            frame.Dispose();
            if (next.Width <= 0 || next.Height <= 0) throw new InvalidDataException("Window unavailable.");
            gate.Invalidate();
            pool.Recreate(device, Format, 2, size = next);
            return default;
        }

        using var owned = frame;
        bool expired = independent && !PixelGate.Recent(frame.SystemRelativeTime, Stopwatch.GetElapsedTime(0));
        if (previous >= frame.SystemRelativeTime || expired)
        {
            if (expired) aged++;
            rejected++;
            return default;
        }
        previous = frame.SystemRelativeTime;
        using var bitmap = await SoftwareBitmap.CreateCopyFromSurfaceAsync(frame.Surface);
        if (independent && Compare(bitmap, force) == FrameKind.Unchanged)
        {
            if (Closed) throw new InvalidDataException("Fixture unavailable.");
            return new Sample(FrameKind.Unchanged, null, HeadingRevision, frame.SystemRelativeTime);
        }
        using var stream = new InMemoryRandomAccessStream();
        var encoder = await BitmapEncoder.CreateAsync(BitmapEncoder.JpegEncoderId, stream);
        encoder.SetSoftwareBitmap(bitmap);
        await encoder.FlushAsync();
        using var reader = new DataReader(stream.GetInputStreamAt(0));
        var bytes = new byte[stream.Size];
        await reader.LoadAsync((uint)bytes.Length);
        reader.ReadBytes(bytes);
        if (Closed) throw new InvalidDataException("Fixture unavailable.");
        return new Sample(FrameKind.Fresh, bytes, HeadingRevision, frame.SystemRelativeTime);
    }

    // Use the same consented item, never a new HWND lookup or display source.
    // A reference image can challenge the primary stream but cannot replace it.
    public async Task<FrameKind> ProbeAsync(Action check, CancellationToken token)
    {
        check();
        using var reference = Direct3D11CaptureFramePool.CreateFreeThreaded(device, Format, 1, size);
        using var probe = reference.CreateCaptureSession(item);
        probe.IsCursorCaptureEnabled = false;
        var started = Stopwatch.GetElapsedTime(0);
        probe.StartCapture();
        while (Stopwatch.GetElapsedTime(0) - started < TimeSpan.FromSeconds(2))
        {
            await Task.Delay(50, token);
            check();
            using var frame = reference.TryGetNextFrame();
            if (frame == null) continue;
            if (frame.SystemRelativeTime < started ||
                !PixelGate.Recent(frame.SystemRelativeTime, Stopwatch.GetElapsedTime(0)))
            {
                probeRejected++;
                continue;
            }
            if (frame.ContentSize.Width != size.Width || frame.ContentSize.Height != size.Height)
                return FrameKind.Fresh;
            using var bitmap = await SoftwareBitmap.CreateCopyFromSurfaceAsync(frame.Surface)
                .AsTask(token).WaitAsync(TimeSpan.FromSeconds(1), token);
            check();
            return Compare(bitmap, remember: false);
        }
        return FrameKind.None;
    }

    public void Dispose()
    {
        item.Closed -= OnClosed;
        session?.Dispose();
        pool?.Dispose();
        device?.Dispose();
    }
}
