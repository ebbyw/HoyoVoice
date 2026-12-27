#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
dest='HoyoVoice Lab.app/Contents'
mkdir -p "$dest/MacOS" .voice-lab/module-cache
cp voice_lab/mac/Info.plist "$dest/"
swiftc -module-cache-path "$PWD/.voice-lab/module-cache" voice_lab/mac/main.swift -o "$dest/MacOS/VoiceLab"
