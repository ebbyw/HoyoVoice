using System.Runtime.InteropServices;

// The staging texture belongs to one swapchain size. Any failed resize,
// allocation or present must leave the render loop before another Map.
sealed class GpuSurface(int width, int height, Func<int, int, nint> create,
    Action<nint> release, Func<int, int, int> resizeBuffers, Func<int> present) : IDisposable
{
    nint texture = create(width, height);
    public nint Texture => texture != 0 ? texture :
        throw new InvalidOperationException("No GPU staging texture.");

    public void Resize(int w, int h)
    {
        Marshal.ThrowExceptionForHR(resizeBuffers(w, h));
        ReleaseTexture();
        texture = create(w, h);
    }

    public void Present() => Marshal.ThrowExceptionForHR(present());

    void ReleaseTexture()
    {
        var old = texture;
        texture = 0;
        if (old != 0) release(old);
    }

    public void Dispose() => ReleaseTexture();
}
