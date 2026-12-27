using System.Runtime.InteropServices;

static void Require(bool valid, string message)
{
    if (!valid) throw new Exception(message);
}

using var target = Signals.Wave(Signals.Target);
using var decoy = Signals.Wave(Signals.Decoy);
var data = target.ToArray().AsSpan(44);
var foreign = decoy.ToArray().AsSpan(44);
Require(data.Length == 192000, "Expected one second of stereo 48 kHz s16le");
var meter = new Signals();
for (int i = 0; i < data.Length; i += 1920)
    meter.Accept(data.Slice(i, 1920), false);
Require(meter.HeardTarget && !meter.HeardDecoy, "Target in 10 ms packets");
meter.Accept(data, true);
Require(!meter.HeardTarget && !meter.HeardDecoy, "Silent packets can contain stale bytes");
var mixed = MemoryMarshal.Cast<byte, short>(data);
var other = MemoryMarshal.Cast<byte, short>(foreign);
for (int i = 0; i < mixed.Length; i++) mixed[i] += other[i];
meter.Accept(data, false);
Require(meter.HeardTarget && meter.HeardDecoy, "Concurrent tones");
meter.Accept(data, true);
Require(meter.HeardDecoy, "Leak must stay latched until restart");
meter = new Signals();
Require(!meter.HeardDecoy, "Fresh run");
meter.Accept(foreign, false);
Require(!meter.HeardTarget && meter.HeardDecoy, "Comparison alone");
Console.WriteLine("Audio checks passed");

static void MustStop(Signals signals)
{
    try { signals.Check(5000); }
    catch (InvalidDataException) { return; }
    throw new Exception("Capture was allowed to continue");
}

MustStop(meter);
var healthy = new Signals { LastPacket = 5000 };
healthy.Check(5000);
MustStop(new Signals { Stopped = true, LastPacket = 5000 });
MustStop(new Signals { LastPacket = 1000 });
Console.WriteLine("Source loss checks passed");

long now = 0;
var probe = new Signals(() => now);
Require(!probe.BeginIsolation(), "No positive control");
var control = target.ToArray()[44..];
var packet = new byte[1920];
void Begin()
{
    probe.Accept(control, false);
    Require(probe.BeginIsolation(), "Expected tone before mute");
    now += 1000;
    probe.Accept(control, false, true);
    now += 1000;
}
void Finish(bool sparse = false)
{
    for (int i = 0; i < 2000; i++)
    {
        probe.Accept(packet, true);
        now += sparse ? 20 : 10;
    }
    probe.Accept(packet, true);
}
Begin();
Finish();
Require(probe.IsolationStatus.Contains("No audio above floor. 960000 frames"), probe.IsolationStatus);
Begin();
var stereo = MemoryMarshal.Cast<byte, short>(packet.AsSpan());
stereo[0] = 50;
stereo[1] = -50;
stereo[2] = short.MinValue;
stereo[3] = 7;
probe.Accept(packet, false);
now += 10;
Finish();
Require(probe.IsolationStatus.Contains("Unexpected audio.") &&
        probe.IsolationStatus.Contains("peak 32768, 3 samples"), probe.IsolationStatus);
Begin();
Finish(true);
Require(probe.IsolationStatus.Contains("coverage"), probe.IsolationStatus);
Begin();
probe.Accept(packet, true, true);
Require(probe.IsolationStatus.Contains("discontinuity"), probe.IsolationStatus);
Begin();
now += 300;
probe.Accept(packet, true);
Require(probe.IsolationStatus.Contains("gap"), probe.IsolationStatus);
Begin();
probe.EndIsolation();
Require(probe.IsolationStatus.Contains("interrupted"), probe.IsolationStatus);
now += 500;
Require(!probe.BeginIsolation(), "Stale control");
Console.WriteLine("Speech isolation checks passed");
Begin();
probe.SpeechMode = true;
Require(probe.IsolationStatus.Contains("interrupted"), probe.IsolationStatus);
probe.Accept(foreign, false);
Require(!probe.HeardDecoy, "Speech may contain the comparison frequency");
probe.Accept(control, false);
Require(!probe.BeginIsolation(), "Refuse control while speech is active");
probe.SpeechMode = false;
probe.Accept(foreign, false);
Require(probe.HeardDecoy, "Resume tone checks after speech");
Console.WriteLine("Speech mode checks passed");

var stats = new OcrStats();
stats.Add(2500, true);
for (int i = 1; i <= 20; i++) stats.Add(i, i != 1);
Require(stats.ToString().Contains("p95 19, max 20") &&
        stats.ToString().Contains("misses 1 of 21"), "Exclude warmup from latency only");
Console.WriteLine("OCR statistics passed");

StaticSceneTests.Run();

PixelGateTests.Run();
IndependentTests.Run();

HardeningTests.Run();
SoakTests.Run();
ConsentTests.Run();
GpuSurfaceTests.Run();
