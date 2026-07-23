#!/usr/bin/env bash
# One-shot Belo capture harness (run from the repo root):
#     ! bash tools/belo_emulator_capture.sh
#
# Boots a rooted Android emulator, trusts the mitmproxy CA (system store), installs
# the apk-mitm-patched Belo app (SSL pin removed), points its traffic at mitmproxy,
# and starts capturing. Then YOU log into Belo in the emulator window; the exact
# /auth/login headers (x-name/x-publicId/x-systemId/x-mode/...), the OTP step, and
# /balances get dumped to captures/belo/ for the connector.
#
# Safe to re-run: it tears down any previous emulator/mitmdump first.
set -uo pipefail

REPO="/Users/mac/Documents/github/sneak"
SCRATCH="/private/tmp/claude-501/-Users-mac-Documents-github-sneak/53b9a2ef-56ea-45b8-878a-e4b8e7ea26f1/scratchpad"
export ANDROID_HOME="$HOME/Library/Android/sdk"
export ANDROID_SDK_ROOT="$ANDROID_HOME"          # avdmanager resolves images via this
export JAVA_HOME="/opt/homebrew/opt/openjdk"
export PATH="$JAVA_HOME/bin:$ANDROID_HOME/platform-tools:$PATH"   # tools need `java` on PATH
ADB="$ANDROID_HOME/platform-tools/adb"
EMU="$ANDROID_HOME/emulator/emulator"
AVDM="$ANDROID_HOME/cmdline-tools/latest/bin/avdmanager"   # under SDK root so images resolve
MITM="$REPO/.venv/bin/mitmdump"
ADDON="$REPO/tools/belo_capture.py"
CA="$HOME/.mitmproxy/mitmproxy-ca-cert.pem"
PATCHED="$SCRATCH/patched"
# API 33 (Android 13): still honors /system/etc/security/cacerts at runtime, so the
# system-CA install below actually works. API 34 moved the store to the Conscrypt
# APEX and silently ignores /system certs — do NOT bump this to 34.
IMG="system-images;android-33;google_apis;arm64-v8a"

say() { printf "\n\033[1;35m>>> %s\033[0m\n" "$*"; }

say "0/8  Preconditions"
for f in "$ADB" "$EMU" "$AVDM" "$MITM" "$ADDON" "$CA" \
         "$PATCHED/com.belo.android.apk" "$PATCHED/config.arm64_v8a.apk"; do
  [ -e "$f" ] || { echo "MISSING: $f"; exit 1; }
done
echo "all inputs present."

say "1/8  Tear down any previous run"
pkill -f "qemu-system|emulator/emulator" 2>/dev/null
pkill -f "mitmdump -s .*belo_capture" 2>/dev/null
sleep 2

say "2/8  Create AVD 'belo' (always recreate, so image changes take effect)"
echo "no" | "$AVDM" create avd -n belo -k "$IMG" -d pixel_6 --force

say "3/8  Start mitmproxy on 127.0.0.1:8080 (logs -> captures/belo/mitm.log)"
mkdir -p "$REPO/captures/belo"
cd "$REPO"
nohup "$MITM" -s "$ADDON" --listen-host 127.0.0.1 --listen-port 8080 \
      > "$REPO/captures/belo/mitm.log" 2>&1 &
echo "mitmdump pid $!"
sleep 3

say "4/8  Boot emulator (writable system + proxy -> mitmproxy). A window opens."
nohup "$EMU" -avd belo -writable-system -no-snapshot \
      -http-proxy http://127.0.0.1:8080 -no-boot-anim \
      > "$SCRATCH/emulator.log" 2>&1 &
echo "emulator pid $!  — waiting for device..."
"$ADB" wait-for-device
# wait for full boot
until [ "$("$ADB" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = "1" ]; do
  sleep 3; printf "."
done
echo " booted."

say "5/8  Install mitmproxy CA into the system trust store"
"$ADB" root; sleep 3; "$ADB" wait-for-device
if ! "$ADB" remount 2>/dev/null | grep -qi "remount succeeded"; then
  "$ADB" disable-verity 2>/dev/null
  "$ADB" reboot; "$ADB" wait-for-device
  until [ "$("$ADB" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = "1" ]; do sleep 3; done
  "$ADB" root; sleep 3; "$ADB" remount
fi
HASH="$(openssl x509 -inform PEM -subject_hash_old -in "$CA" 2>/dev/null | head -1)"
cp "$CA" "$SCRATCH/${HASH}.0"
"$ADB" push "$SCRATCH/${HASH}.0" /system/etc/security/cacerts/ \
  && "$ADB" shell chmod 644 "/system/etc/security/cacerts/${HASH}.0" \
  && echo "system CA installed as ${HASH}.0"
# fallback copy for manual UI import if needed:
"$ADB" push "$CA" /sdcard/Download/mitmproxy-ca.cer >/dev/null 2>&1

say "6/8  Install the patched Belo app (split install)"
"$ADB" install-multiple -r "$PATCHED/com.belo.android.apk" "$PATCHED/config.arm64_v8a.apk" \
  && echo "Belo installed." || echo "install failed — paste output above."

say "7/8  Launch Belo"
"$ADB" shell monkey -p com.belo.android -c android.intent.category.LAUNCHER 1 >/dev/null 2>&1
echo "Belo launched in the emulator window."

say "8/8  NOW: log into Belo in the emulator (username = your email, password, then"
echo "     the email OTP if asked), and open your wallet/balances screen."
echo
echo "Captures land in: captures/belo/   (HOLDINGS_*.json = the balances call)"
echo "Live feed:        tail -f captures/belo/mitm.log"
echo "When you've reached the wallet, tell Claude and it will read the capture."
