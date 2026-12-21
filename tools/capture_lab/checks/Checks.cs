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

static void MustStop(Signals signals, bool closed = false, long lastFrame = 5000)
{
    try { signals.Check(closed, lastFrame, 5000); }
    catch (InvalidDataException) { return; }
    throw new Exception("Capture was allowed to continue");
}

MustStop(meter);
var healthy = new Signals { LastPacket = 5000 };
healthy.Check(false, 5000, 5000);
MustStop(healthy, closed: true);
MustStop(healthy, lastFrame: 1000);
MustStop(new Signals { Stopped = true, LastPacket = 5000 });
MustStop(new Signals { LastPacket = 1000 });
Console.WriteLine("Source loss checks passed");
