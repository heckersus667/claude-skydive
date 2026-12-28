#!/bin/bash
# Builds the app without an Xcode project:  ios/build.sh simulator|device [output folder]
# "device" makes Skydive.ipa without a signature. The installer on the iPhone signs it.
set -euo pipefail
kind=${1:-}
here=$(cd "$(dirname "$0")" && pwd)
out=${2:-$here/../build/ios}
mkdir -p "$out"
out=$(cd "$out" && pwd)      # seen from the caller's folder, before the change of folder below
cd "$here"
case $kind in
  simulator) sdk=iphonesimulator; target="$(uname -m)-apple-ios16.0-simulator" ;;
  device) sdk=iphoneos; target=arm64-apple-ios16.0 ;;
  *) echo "simulator or device?" >&2; exit 2 ;;
esac
app="$out/$kind/Payload/Skydive.app"
rm -rf "${out:?}/$kind"
mkdir -p "$app/demo"

xcrun -sdk $sdk swiftc -target "$target" -swift-version 5 -parse-as-library -O -whole-module-optimization -module-name Skydive Skydive/*.swift -o "$app/Skydive"
[ "$kind" = simulator ] || xcrun strip -x "$app/Skydive"

cp Info.plist "$app/Info.plist"
printf 'APPL????' > "$app/PkgInfo"
xcrun actool Assets.xcassets --compile "$app" --platform $sdk --minimum-deployment-target 16.0 --target-device iphone \
  --app-icon AppIcon --accent-color AccentColor --output-partial-info-plist "$out/$kind/icon.plist" --output-format human-readable-text
/usr/libexec/PlistBuddy -c "Merge $out/$kind/icon.plist" "$app/Info.plist"
/usr/libexec/PlistBuddy -c "Set :CFBundleVersion ${BUILD_NUMBER:-1}" -c "Add :CFBundleSupportedPlatforms array" \
  -c "Add :CFBundleSupportedPlatforms:0 string $([ $sdk = iphoneos ] && echo iPhoneOS || echo iPhoneSimulator)" "$app/Info.plist"
plutil -convert binary1 "$app/Info.plist"

cp -R en.lproj de.lproj "$app/"
cp -R ../skydive/gui "$app/gui"
rm "$app/gui/sw.js"      # the app needs no saved copy
cp demo/demo.js ../phone/demo/scenes.json ../phone/demo/*.jpg "$app/demo/"

if [ "$kind" = device ]; then
  (cd "$out/device" && rm -f ../Skydive.ipa && zip -qry -X ../Skydive.ipa Payload)
  echo "$out/Skydive.ipa"
else
  codesign --force --sign - "$app"
  echo "$app"
fi
