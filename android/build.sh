#!/usr/bin/env bash
# Builds the app with the tools of the Android SDK alone: it has no libraries, so no Gradle.
# Usage: ANDROID_HOME=... VERSION=3 android/build.sh maankeuken.apk
# With TEST_CA=ca.pem the app also trusts that certificate, for the test only.
# Signs with KEYSTORE and KEYSTORE_PASSWORD, or else with a key that is thrown away.
set -euo pipefail
out=$(realpath "$1")
[[ -z "${TEST_CA:-}" ]] || TEST_CA=$(realpath "$TEST_CA")
cd "$(dirname "$0")"
api=36
tools=$(ls -d "$ANDROID_HOME"/build-tools/3[5-9].* | grep -v rc | sort -V | tail -1)
platform="$ANDROID_HOME/platforms/android-$api/android.jar"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

cp -r res AndroidManifest.xml java "$work"
if [[ -n "${TEST_CA:-}" ]]; then
    mkdir "$work/res/raw"
    cp "$TEST_CA" "$work/res/raw/test_ca.pem"
    echo '<network-security-config><base-config><trust-anchors><certificates src="@raw/test_ca" />
        </trust-anchors></base-config></network-security-config>' > "$work/res/xml/network.xml"
    sed -i 's|<application|<application android:networkSecurityConfig="@xml/network"|' "$work/AndroidManifest.xml"
fi
cd "$work"

"$tools/aapt2" compile --dir res -o "$work/res.zip"
"$tools/aapt2" link "$work/res.zip" -I "$platform" --manifest AndroidManifest.xml \
    --java "$work/gen" --min-sdk-version 33 --target-sdk-version $api \
    --version-code "${VERSION:-1}" --version-name "1.${VERSION:-0}" -o "$work/app.apk"
mkdir "$work/classes"
find java "$work/gen" -name '*.java' -print0 |
    xargs -0 javac --release 17 -Xlint:all,-deprecation,-serial,-options -classpath "$platform" -d "$work/classes"
find "$work/classes" -name '*.class' -print0 |
    xargs -0 "$tools/d8" --release --min-api 33 --lib "$platform" --output "$work"
(cd "$work" && zip -q app.apk classes.dex)
"$tools/zipalign" -f 4 "$work/app.apk" "$work/aligned.apk"

if [[ -z "${KEYSTORE:-}" ]]; then
    KEYSTORE="$work/key.p12"
    KEYSTORE_PASSWORD=$(head -c 24 /dev/urandom | base64)
    export KEYSTORE_PASSWORD
    keytool -genkeypair -keystore "$KEYSTORE" -storepass:env KEYSTORE_PASSWORD -alias maankeuken \
        -keyalg RSA -keysize 3072 -validity 10000 -dname "CN=Maankeuken" 2>/dev/null
fi
"$tools/apksigner" sign --ks "$KEYSTORE" --ks-pass env:KEYSTORE_PASSWORD --out "$out" "$work/aligned.apk"
"$tools/apksigner" verify --print-certs "$out" | grep SHA-256
