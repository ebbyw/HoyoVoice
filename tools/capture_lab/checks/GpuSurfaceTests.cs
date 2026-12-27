static class GpuSurfaceTests
{
    public static void Run()
    {
        const int failure = unchecked((int)0x80004005);
        foreach (var fault in new[] { "none", "resize", "allocation", "missing", "present" })
        {
            var events = new List<string>();
            nint Create(int w, int h)
            {
                events.Add($"create {w}x{h}");
                if (fault == "allocation" && w == 200) throw new OutOfMemoryException();
                if (fault == "missing" && w == 200) return 0;
                return w;
            }

            try
            {
                using var surface = new GpuSurface(100, 60, Create,
                    texture => events.Add($"release {texture}"),
                    (w, h) => { events.Add($"resize {w}x{h}"); return fault == "resize" ? failure : 0; },
                    () => { events.Add("present"); return fault == "present" ? failure : 0; });
                surface.Resize(200, 120);
                events.Add($"map {surface.Texture}");
                surface.Present();
                events.Add("next frame");
            }
            catch (OutOfMemoryException) when (fault == "allocation") { }
            catch (InvalidOperationException) when (fault == "missing") { }
            catch (Exception ex) when (ex.HResult == failure && fault is "resize" or "present") { }

            var expected = new List<string> { "create 100x60", "resize 200x120", "release 100" };
            if (fault != "resize") expected.Add("create 200x120");
            if (fault is "none" or "present")
            {
                expected.AddRange(["map 200", "present"]);
                if (fault == "none") expected.Add("next frame");
                expected.Add("release 200");
            }
            if (!events.SequenceEqual(expected))
                throw new Exception($"GPU {fault}: {string.Join(", ", events)}");
        }
        Console.WriteLine("GPU resize, failed allocation, presentation and texture cleanup passed");
    }
}
