using System.Diagnostics;
using System.Drawing.Imaging;
using System.Media;
using System.Runtime.InteropServices;

// Synthetic hardware-accelerated Direct3D 11 + DXGI flip-model (FLIP_DISCARD)
// 60 fps swapchain target. Supports windowed and borderless fullscreen modes,
// timed static stillness (pauses Present), rapid 9-flip bursts, UI hang, and
// direct or child-process audio. Strictly synthetic — no game code or hooks.
sealed class GpuTargetWindow : Form
{
    const string Phrase = "Follow the river to the village.";

    [DllImport("d3d11.dll", PreserveSig = false)]
    static extern void D3D11CreateDevice(nint adapter, int driver, nint software,
        uint flags, nint levels, uint count, uint sdk, out nint device,
        out uint selectedLevel, out nint context);

    [DllImport("user32.dll")]
    static extern uint GetDpiForWindow(nint hwnd);

    [StructLayout(LayoutKind.Sequential)]
    struct DXGI_SAMPLE_DESC { public uint Count, Quality; }

    [StructLayout(LayoutKind.Sequential)]
    struct DXGI_SWAP_CHAIN_DESC1
    {
        public uint Width, Height, Format;
        public int Stereo;
        public DXGI_SAMPLE_DESC SampleDesc;
        public uint BufferUsage, BufferCount, Scaling, SwapEffect, AlphaMode, Flags;
    }

    [StructLayout(LayoutKind.Sequential)]
    struct D3D11_TEXTURE2D_DESC
    {
        public uint Width, Height, MipLevels, ArraySize, Format;
        public DXGI_SAMPLE_DESC SampleDesc;
        public uint Usage, BindFlags, CPUAccessFlags, MiscFlags;
    }

    [StructLayout(LayoutKind.Sequential)]
    struct D3D11_MAPPED_SUBRESOURCE
    {
        public nint pData;
        public uint RowPitch, DepthPitch;
    }

    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    delegate int GetParentFn(nint self, in Guid riid, out nint parent);

    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    delegate int MakeWindowAssociationFn(nint self, nint hwnd, uint flags);

    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    delegate int CreateSwapChainForHwndFn(nint self, nint device, nint hwnd,
        in DXGI_SWAP_CHAIN_DESC1 desc, nint fullscreenDesc, nint restrictOutput, out nint swapChain);

    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    delegate int PresentFn(nint self, uint syncInterval, uint flags);

    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    delegate int GetBufferFn(nint self, uint buffer, in Guid riid, out nint surface);

    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    delegate int ResizeBuffersFn(nint self, uint bufferCount, uint width, uint height, uint format, uint flags);

    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    delegate int CreateTexture2DFn(nint self, in D3D11_TEXTURE2D_DESC desc, nint initialData, out nint texture);

    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    delegate int MapFn(nint self, nint resource, uint subresource, uint mapType, uint mapFlags, out D3D11_MAPPED_SUBRESOURCE mapped);

    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    delegate void UnmapFn(nint self, nint resource, uint subresource);

    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    delegate void CopyResourceFn(nint self, nint dst, nint src);

    static T VTable<T>(nint obj, int slot) where T : Delegate =>
        Marshal.GetDelegateForFunctionPointer<T>(Marshal.ReadIntPtr(Marshal.ReadIntPtr(obj), slot * IntPtr.Size));

    static readonly Guid IID_IDXGIDevice = new("54ec77fa-1377-44e6-8c32-88fd5f44c84c");
    static readonly Guid IID_IDXGIAdapter = new("2411e7e1-12ac-4ccf-bd14-9798e8534dc0");
    static readonly Guid IID_IDXGIFactory2 = new("50c83a1c-e072-4c48-87b0-3630fa36a6d0");
    static readonly Guid IID_ID3D11Texture2D = new("6f15aaf2-d208-4e89-9ab4-489535d34f9c");

    const uint DXGI_FORMAT_B8G8R8A8_UNORM = 87;
    const uint DXGI_USAGE_RENDER_TARGET_OUTPUT = 0x20;
    const uint DXGI_SWAP_EFFECT_FLIP_DISCARD = 4;
    const uint DXGI_ALPHA_MODE_IGNORE = 3;
    const uint DXGI_MWA_NO_ALT_ENTER = 2;
    const uint D3D11_USAGE_STAGING = 3;
    const uint D3D11_CPU_ACCESS_WRITE = 0x10000;
    const uint D3D11_MAP_WRITE = 2;

    readonly bool useChildAudio;
    readonly SoundPlayer tone = new();
    readonly System.Windows.Forms.Timer clock = new() { Interval = 250 };
    readonly System.Windows.Forms.Timer burstTimer = new();
    AudioChildHost? audioChild;
    dynamic? voice;

    readonly AutoResetEvent wakeRender = new(false);
    Thread? renderThread;
    volatile bool running;
    volatile bool borderless;
    volatile bool frozen;
    volatile bool holdCounter;
    volatile bool needPresent = true;
    volatile bool resizeRequested;
    volatile int reqWidth, reqHeight;
    volatile uint reqDpi = 96;
    volatile string currentMarker = "LANTERN";

    long generation, resumeAt;
    int burstFlips;
    Rectangle savedBounds;
    FormBorderStyle savedBorder = FormBorderStyle.Sizable;

    protected override bool ShowWithoutActivation => true;

    public GpuTargetWindow(bool childAudio = false)
    {
        useChildAudio = childAudio;
        Text = "HoyoVoice capture lab";
        AccessibleName = "HoyoVoice GPU capture lab";
        AccessibleDescription = "Direct3D 11 DXGI flip-model synthetic capture target. " +
            "Alt+F freeze, Alt+1/2/3 timed stillness, Alt+B burst, Alt+W toggle borderless fullscreen, Alt+H hang 8 seconds, Escape stop.";
        KeyPreview = true;
        SetStyle(ControlStyles.AllPaintingInWmPaint | ControlStyles.Opaque | ControlStyles.UserPaint, true);
        uint initDpi = (uint)DeviceDpi;
        var area = Screen.PrimaryScreen?.WorkingArea ?? new Rectangle(0, 0, 1280, 720);
        int w = Math.Min(area.Width - 120, Math.Max(720, (int)(520L * initDpi / 96)));
        int h = Math.Min(area.Height - 120, Math.Max(460, (int)(320L * initDpi / 96)));
        ClientSize = new Size(w, h);
        MinimumSize = new Size(540, 340);

        burstTimer.Tick += (_, _) => StepBurst();
        clock.Tick += (_, _) =>
        {
            if (resumeAt != 0 && Environment.TickCount64 >= resumeAt) SetFrozen(false);
            try
            {
                if (voice is not null && voice.WaitUntilDone(0)) voice!.Speak(Phrase, 1);
            }
            catch { Close(); }
        };

        Resize += (_, _) =>
        {
            if (WindowState == FormWindowState.Minimized) { Close(); return; }
            RequestResize();
        };
        DpiChanged += (_, _) => RequestResize();

        Shown += async (_, _) =>
        {
            StartRenderer();
            await Receive();
        };

        FormClosed += (_, _) =>
        {
            StopRenderer();
            burstTimer.Dispose();
            clock.Dispose();
            audioChild?.Dispose();
            audioChild = null;
            tone.Stop();
            tone.Stream?.Dispose();
            tone.Dispose();
            if (voice is not null)
            {
                try { voice.Speak("", 3); }
                catch { }
                voice = null;
            }
            wakeRender.Dispose();
        };
    }

    protected override void OnPaintBackground(PaintEventArgs e) { }
    protected override void OnPaint(PaintEventArgs e) { }

    protected override bool ProcessCmdKey(ref Message msg, Keys keyData)
    {
        switch (keyData)
        {
            case Keys.Escape:
            case Keys.Alt | Keys.T:
                Close();
                return true;
            case Keys.Alt | Keys.F:
                if (!burstTimer.Enabled) SetFrozen(!frozen);
                return true;
            case Keys.Alt | Keys.D1:
                StartTimedFreeze(30);
                return true;
            case Keys.Alt | Keys.D2:
                StartTimedFreeze(120);
                return true;
            case Keys.Alt | Keys.D3:
                StartTimedFreeze(300);
                return true;
            case Keys.Alt | Keys.B:
                StartBurst();
                return true;
            case Keys.Alt | Keys.W:
                ToggleBorderless();
                return true;
            case Keys.Alt | Keys.H:
                Thread.Sleep(8000);
                return true;
        }
        return base.ProcessCmdKey(ref msg, keyData);
    }

    void StartTimedFreeze(int seconds)
    {
        if (burstTimer.Enabled) return;
        resumeAt = Environment.TickCount64 + seconds * 1000L;
        SetFrozen(true);
    }

    void SetFrozen(bool value)
    {
        holdCounter = false;
        frozen = value;
        if (!value) resumeAt = 0;
        generation++;
        currentMarker = new FixturePulse(generation, value, 0, 0).Marker;
        needPresent = true;
        wakeRender.Set();
    }

    void StartBurst()
    {
        if (burstTimer.Enabled || frozen) return;
        holdCounter = true;
        burstFlips = 0;
        StepBurst();
        burstTimer.Start();
    }

    void StepBurst()
    {
        generation += 2;
        currentMarker = new FixturePulse(generation, false, 0, 0).Marker;
        needPresent = true;
        wakeRender.Set();
        if (++burstFlips == 9)
        {
            burstTimer.Stop();
            return;
        }
        burstTimer.Interval = burstFlips % 2 == 1 ? 150 : 350;
    }

    void ToggleBorderless()
    {
        if (!borderless)
        {
            savedBounds = Bounds;
            savedBorder = FormBorderStyle;
            var screen = Screen.FromHandle(Handle);
            borderless = true;
            FormBorderStyle = FormBorderStyle.None;
            Bounds = screen.Bounds;
        }
        else
        {
            borderless = false;
            FormBorderStyle = savedBorder;
            Bounds = savedBounds;
        }
        RequestResize();
    }

    void RequestResize()
    {
        if (!IsHandleCreated) return;
        int w = Math.Max(64, ClientSize.Width);
        int h = Math.Max(64, ClientSize.Height);
        reqWidth = w;
        reqHeight = h;
        reqDpi = Math.Max(96u, GetDpiForWindow(Handle));
        resizeRequested = true;
        needPresent = true;
        wakeRender.Set();
    }

    void StartRenderer()
    {
        RequestResize();
        nint hwnd = Handle;
        running = true;
        renderThread = new Thread(() => RenderLoop(hwnd))
        {
            IsBackground = true,
            Name = "D3D11GpuTargetRender"
        };
        renderThread.Start();
    }

    void StopRenderer()
    {
        running = false;
        wakeRender.Set();
        if (renderThread != null && renderThread.IsAlive)
            renderThread.Join(1500);
        renderThread = null;
    }

    static byte[] RenderHeaderBand(int width, int bandHeight, uint dpi, string markerText, bool isBorderless)
    {
        using var bmp = new Bitmap(width, bandHeight, PixelFormat.Format32bppArgb);
        bmp.SetResolution(dpi, dpi);
        using (var g = Graphics.FromImage(bmp))
        {
            g.Clear(Color.FromArgb(244, 244, 244));
            g.TextRenderingHint = System.Drawing.Text.TextRenderingHint.AntiAliasGridFit;
            int left = (int)(16L * dpi / 96);
            // Align the 32 pt heading squarely into PixelGate's [40..106] * dpi / 96
            // band in both windowed (with title bar) and borderless (no title bar) modes.
            int headY = isBorderless ? (int)(44L * dpi / 96) : (int)(12L * dpi / 96);
            using var headFont = new Font("Segoe UI", 32f, FontStyle.Regular, GraphicsUnit.Point);
            using var bodyFont = new Font("Segoe UI", 10f, FontStyle.Regular, GraphicsUnit.Point);
            using var ink = new SolidBrush(Color.FromArgb(18, 18, 18));
            using var muted = new SolidBrush(Color.FromArgb(70, 70, 70));
            g.DrawString(markerText, headFont, ink, left, headY);
            int phraseY = headY + (int)(74L * dpi / 96);
            if (phraseY + 24 < bandHeight)
                g.DrawString(Phrase, bodyFont, ink, left, phraseY);
            int infoY = phraseY + (int)(22L * dpi / 96);
            if (infoY + 24 < bandHeight)
            {
                string mode = isBorderless ? "Borderless fullscreen" : "Windowed";
                g.DrawString($"D3D11 DXGI FLIP_DISCARD 60 fps ({mode}) | Alt+F freeze, Alt+1/2/3 timed, Alt+B burst, Alt+W borderless, Alt+H hang",
                    bodyFont, muted, left, infoY);
            }
        }
        var bytes = new byte[width * bandHeight * 4];
        var data = bmp.LockBits(new Rectangle(0, 0, width, bandHeight), ImageLockMode.ReadOnly, PixelFormat.Format32bppArgb);
        try
        {
            for (int y = 0; y < bandHeight; y++)
                Marshal.Copy(data.Scan0 + y * data.Stride, bytes, y * width * 4, width * 4);
        }
        finally { bmp.UnlockBits(data); }
        return bytes;
    }

    static nint CreateStaging(nint device, int w, int h)
    {
        var td = new D3D11_TEXTURE2D_DESC
        {
            Width = (uint)w,
            Height = (uint)h,
            MipLevels = 1,
            ArraySize = 1,
            Format = DXGI_FORMAT_B8G8R8A8_UNORM,
            SampleDesc = new DXGI_SAMPLE_DESC { Count = 1, Quality = 0 },
            Usage = D3D11_USAGE_STAGING,
            BindFlags = 0,
            CPUAccessFlags = D3D11_CPU_ACCESS_WRITE,
            MiscFlags = 0
        };
        Marshal.ThrowExceptionForHR(VTable<CreateTexture2DFn>(device, 5)(device, in td, 0, out nint tex));
        return tex;
    }

    void RenderLoop(nint hwnd)
    {
        nint device = 0, context = 0, dxgiDevice = 0, adapter = 0, factory = 0, swapChain = 0;
        try
        {
            D3D11CreateDevice(0, 1, 0, 0x20, 0, 0, 7, out device, out _, out context);
            Marshal.ThrowExceptionForHR(Marshal.QueryInterface(device, in IID_IDXGIDevice, out dxgiDevice));
            Marshal.ThrowExceptionForHR(VTable<GetParentFn>(dxgiDevice, 6)(dxgiDevice, in IID_IDXGIAdapter, out adapter));
            Marshal.ThrowExceptionForHR(VTable<GetParentFn>(adapter, 6)(adapter, in IID_IDXGIFactory2, out factory));
            Marshal.ThrowExceptionForHR(VTable<MakeWindowAssociationFn>(factory, 8)(
                factory, hwnd, DXGI_MWA_NO_ALT_ENTER));

            resizeRequested = false;
            int curW = Math.Max(64, reqWidth);
            int curH = Math.Max(64, reqHeight);
            uint curDpi = Math.Max(96u, reqDpi);
            bool curBorderless = borderless;

            var scDesc = new DXGI_SWAP_CHAIN_DESC1
            {
                Width = (uint)curW,
                Height = (uint)curH,
                Format = DXGI_FORMAT_B8G8R8A8_UNORM,
                Stereo = 0,
                SampleDesc = new DXGI_SAMPLE_DESC { Count = 1, Quality = 0 },
                BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT,
                BufferCount = 2,
                Scaling = 0,
                SwapEffect = DXGI_SWAP_EFFECT_FLIP_DISCARD,
                AlphaMode = DXGI_ALPHA_MODE_IGNORE,
                Flags = 0
            };
            Marshal.ThrowExceptionForHR(VTable<CreateSwapChainForHwndFn>(factory, 15)(
                factory, device, hwnd, in scDesc, 0, 0, out swapChain));
            var present = VTable<PresentFn>(swapChain, 8);
            var getBuffer = VTable<GetBufferFn>(swapChain, 9);
            var resizeBuffers = VTable<ResizeBuffersFn>(swapChain, 13);
            using var surface = new GpuSurface(curW, curH,
                (w, h) => CreateStaging(device, w, h),
                texture => Marshal.Release(texture),
                (w, h) => resizeBuffers(swapChain, 2, (uint)w, (uint)h, DXGI_FORMAT_B8G8R8A8_UNORM, 0),
                () => present(swapChain, 1, 0));
            var map = VTable<MapFn>(context, 14);
            var unmap = VTable<UnmapFn>(context, 15);
            var copyResource = VTable<CopyResourceFn>(context, 47);

            int bandH = Math.Min(curH, Math.Max(140, (int)(160L * curDpi / 96)));
            byte[] lanternBand = RenderHeaderBand(curW, bandH, curDpi, "LANTERN", curBorderless);
            byte[] beaconBand = RenderHeaderBand(curW, bandH, curDpi, "BEACON", curBorderless);
            byte[] rowBuf = new byte[curW * 4];
            int animFrame = 0;
            while (running)
            {
                bool isStatic = frozen || holdCounter;
                if (isStatic && !needPresent && !resizeRequested)
                {
                    wakeRender.WaitOne(50);
                    continue;
                }

                if (resizeRequested || curBorderless != borderless)
                {
                    resizeRequested = false;
                    int nextW = Math.Max(64, reqWidth);
                    int nextH = Math.Max(64, reqHeight);
                    uint nextDpi = Math.Max(96u, reqDpi);
                    bool nextBorderless = borderless;
                    if (nextW != curW || nextH != curH)
                    {
                        surface.Resize(nextW, nextH);
                        curW = nextW;
                        curH = nextH;
                        rowBuf = new byte[curW * 4];
                    }
                    curDpi = nextDpi;
                    curBorderless = nextBorderless;
                    bandH = Math.Min(curH, Math.Max(140, (int)(160L * curDpi / 96)));
                    lanternBand = RenderHeaderBand(curW, bandH, curDpi, "LANTERN", curBorderless);
                    beaconBand = RenderHeaderBand(curW, bandH, curDpi, "BEACON", curBorderless);
                }

                bool advancing = !(frozen || holdCounter);
                if (advancing) animFrame++;
                needPresent = false;
                byte[] header = currentMarker == "BEACON" ? beaconBand : lanternBand;

                nint staging = surface.Texture;
                Marshal.ThrowExceptionForHR(map(context, staging, 0, D3D11_MAP_WRITE, 0, out var mapped));
                try
                {
                    int stride = (int)mapped.RowPitch;
                    int srcStride = curW * 4;
                    for (int y = 0; y < bandH; y++)
                        Marshal.Copy(header, y * srcStride, mapped.pData + y * stride, srcStride);

                    // Lower animated region strictly below PixelGate's heading band.
                    int barPos = (animFrame * 6) % Math.Max(1, curW);
                    int barW = Math.Max(40, curW / 10);
                    for (int x = 0; x < curW; x++)
                    {
                        bool inBar = (x >= barPos && x < barPos + barW) ||
                            (barPos + barW > curW && x < (barPos + barW) - curW);
                        int off = x * 4;
                        if (inBar)
                        {
                            rowBuf[off] = (byte)(60 + (animFrame * 3) % 160);
                            rowBuf[off + 1] = 155;
                            rowBuf[off + 2] = 235;
                            rowBuf[off + 3] = 255;
                        }
                        else
                        {
                            byte shade = (byte)(24 + ((x + animFrame * 2) / 8) % 36);
                            rowBuf[off] = shade;
                            rowBuf[off + 1] = (byte)(shade + 8);
                            rowBuf[off + 2] = (byte)(shade + 14);
                            rowBuf[off + 3] = 255;
                        }
                    }
                    for (int y = bandH; y < curH; y++)
                        Marshal.Copy(rowBuf, 0, mapped.pData + y * stride, srcStride);
                }
                finally { unmap(context, staging, 0); }

                Marshal.ThrowExceptionForHR(getBuffer(swapChain, 0, in IID_ID3D11Texture2D, out nint backBuffer));
                try { copyResource(context, backBuffer, staging); }
                finally { Marshal.Release(backBuffer); }

                surface.Present();
            }
        }
        catch (Exception ex)
        {
            // A responsive window with a dead renderer looks like a verified
            // still scene. Close it so the controller stops both streams.
            // Never block here: FormClosed joins this thread.
            Debug.WriteLine(ex);
            if (running)
            {
                try { BeginInvoke(Close); }
                catch (InvalidOperationException) when (!running || !IsHandleCreated) { }
            }
        }
        finally
        {
            if (swapChain != 0) Marshal.Release(swapChain);
            if (factory != 0) Marshal.Release(factory);
            if (adapter != 0) Marshal.Release(adapter);
            if (dxgiDevice != 0) Marshal.Release(dxgiDevice);
            if (context != 0) Marshal.Release(context);
            if (device != 0) Marshal.Release(device);
        }
    }

    async Task Receive()
    {
        using var input = new StreamReader(Console.OpenStandardInput());
        using var output = new StreamWriter(Console.OpenStandardOutput()) { AutoFlush = true };
        try
        {
            var nonce = await Task.Run(() => input.ReadLine()).WaitAsync(TimeSpan.FromSeconds(10));
            if (IsDisposed || !Guid.TryParseExact(nonce, "N", out _)) return;
            if (useChildAudio) audioChild = new AudioChildHost();
            output.WriteLine($"{nonce} {Handle}");
            clock.Start();
            while (await Task.Run(() => input.ReadLine()) is { } mode && !IsDisposed)
            {
                if (mode is not ("mute" or "tone" or "speech")) return;
                if (audioChild != null)
                {
                    audioChild.SetMode(mode);
                    continue;
                }
                tone.Stop();
                tone.Stream?.Dispose();
                if (voice is not null)
                {
                    voice.Speak("", 3);
                    voice = null;
                }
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
        }
        catch { }
        finally { if (!IsDisposed) Close(); }
    }
}
