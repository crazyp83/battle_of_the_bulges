#!/bin/bash
# Turn a built .app into an unsigned IPA eSign can import and re-sign.
# eSign (via zsign) replaces the signature, so the archive must be a normal
# zip whose only top-level folder is Payload/<App>.app, with no leftover
# Mac resource forks, profiles, or signatures.

set -euo pipefail

APP=""
OUTPUT=""
BUNDLE_ID=""
DISPLAY_NAME="Battle of the Bulges"
SHORT_VERSION="1.0"
BUILD_VERSION="1"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --app) APP="$2"; shift 2 ;;
    --output) OUTPUT="$2"; shift 2 ;;
    --bundle-id) BUNDLE_ID="$2"; shift 2 ;;
    --display-name) DISPLAY_NAME="$2"; shift 2 ;;
    --short-version) SHORT_VERSION="$2"; shift 2 ;;
    --build-version) BUILD_VERSION="$2"; shift 2 ;;
    *) echo "Unknown argument: $1" >&2; exit 1 ;;
  esac
done

if [[ -z "$APP" || -z "$OUTPUT" || -z "$BUNDLE_ID" ]]; then
  echo "Usage: package_esign_ipa.sh --app App.app --output App.ipa --bundle-id id" >&2
  exit 1
fi

if [[ ! -d "$APP" ]]; then
  echo "App bundle not found: $APP" >&2
  exit 1
fi

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
APP_NAME=$(basename "$APP")
WORK=$(mktemp -d)
PAYLOAD="$WORK/Payload"
STAGE="$PAYLOAD/$APP_NAME"
cleanup() { rm -rf "$WORK"; }
trap cleanup EXIT

export COPYFILE_DISABLE=1

echo "Copying $APP into Payload/$APP_NAME"
mkdir -p "$PAYLOAD"
ditto --norsrc "$APP" "$STAGE"
xattr -cr "$STAGE" || true
if command -v dot_clean >/dev/null 2>&1; then
  dot_clean -m "$STAGE" || true
fi
find "$STAGE" -name '.DS_Store' -delete
find "$STAGE" -name '._*' -delete

# iOS and zsign both reject symlinks inside an app bundle.
for _pass in 1 2 3 4 5; do
  find "$STAGE" -type l > "$WORK/links"
  if [[ ! -s "$WORK/links" ]]; then
    break
  fi
  while IFS= read -r link; do
    target=$(readlink "$link")
    link_dir=$(dirname "$link")
    if [[ "$target" = /* ]]; then
      resolved="$target"
    else
      resolved="$link_dir/$target"
    fi
    if [[ -d "$resolved" ]]; then
      rm "$link"
      ditto --norsrc "$resolved" "$link"
    elif [[ -f "$resolved" ]]; then
      rm "$link"
      cp -p "$resolved" "$link"
    else
      echo "Dangling symlink: $link -> $target" >&2
      exit 1
    fi
  done < "$WORK/links"
done
if find "$STAGE" -type l | grep -q .; then
  echo "Symlinks remain inside the app bundle" >&2
  find "$STAGE" -type l
  exit 1
fi

thin_to_arm64() {
  bin="$1"
  if ! lipo -info "$bin" >/dev/null 2>&1; then
    return 0
  fi
  archs=$(lipo -archs "$bin" 2>/dev/null || true)
  case " $archs " in
    *" arm64 "*) ;;
    *)
      echo "Mach-O has no arm64 slice: $bin ($archs)" >&2
      return 1
      ;;
  esac
  if [[ "$archs" != "arm64" ]]; then
    echo "Thinning $bin ($archs) to arm64"
    lipo "$bin" -extract arm64 -output "$bin.thin"
    mv "$bin.thin" "$bin"
  fi
}

echo "Thinning Mach-O files to arm64 and removing signatures"
find "$STAGE" -type f \
  ! -name '*.png' ! -name '*.jpg' ! -name '*.jpeg' ! -name '*.JPG' \
  ! -name '*.rpyc' ! -name '*.rpy' ! -name '*.ogg' ! -name '*.mp3' \
  ! -name '*.wav' ! -name '*.ttf' ! -name '*.txt' ! -name '*.json' \
  -print > "$WORK/candidates"
while IFS= read -r candidate; do
  if file -b "$candidate" | grep -q 'Mach-O'; then
    thin_to_arm64 "$candidate"
    codesign --remove-signature "$candidate" || true
  fi
done < "$WORK/candidates"

find "$STAGE" -name '_CodeSignature' -type d -prune -exec rm -rf {} + || true
find "$STAGE" -name 'CodeResources' -delete || true
find "$STAGE" -name 'embedded.mobileprovision' -delete || true
find "$STAGE" -name '*.mobileprovision' -delete || true
find "$STAGE" -name 'archived-expanded-entitlements.xcent' -delete || true

python3 "$SCRIPT_DIR/finalize_ios_app.py" \
  --app "$STAGE" \
  --bundle-id "$BUNDLE_ID" \
  --display-name "$DISPLAY_NAME" \
  --short-version "$SHORT_VERSION" \
  --build-version "$BUILD_VERSION"

EXE=$(python3 -c 'import plistlib,sys; print(plistlib.load(open(sys.argv[1],"rb"))["CFBundleExecutable"])' "$STAGE/Info.plist")
EXE_PATH="$STAGE/$EXE"
if [[ ! -f "$EXE_PATH" ]]; then
  echo "Executable missing after plist update: $EXE_PATH" >&2
  exit 1
fi

echo "Executable architectures: $(lipo -archs "$EXE_PATH")"
if [[ "$(lipo -archs "$EXE_PATH")" != "arm64" ]]; then
  echo "Main executable is not thin arm64" >&2
  exit 1
fi
VTOOL=$(xcrun --find vtool 2>/dev/null || true)
if [[ -z "$VTOOL" ]] && command -v vtool >/dev/null 2>&1; then
  VTOOL=$(command -v vtool)
fi
if [[ -n "$VTOOL" ]]; then
  "$VTOOL" -show-build "$EXE_PATH" || true
  if "$VTOOL" -show-build "$EXE_PATH" 2>/dev/null | grep -q SIMULATOR; then
    echo "Main executable is an iOS Simulator binary" >&2
    exit 1
  fi
else
  echo "vtool is not available; the iphoneos SDK build is the device check"
fi

echo "Largest files in the app:"
find "$STAGE" -type f -size +20M -exec ls -lh {} \;

mkdir -p "$(dirname "$OUTPUT")"
rm -f "$OUTPUT"
(
  cd "$WORK"
  # -X drops Mac extra fields that make zsign reject the archive.
  # -q keeps a multi-gigabyte game from filling the build log.
  zip -q -r -X -1 "$OUTPUT" Payload
)

# Read the listing once. A pipe into grep -q exits early, and pipefail
# then treats the resulting SIGPIPE as a missing Info.plist.
listing=$(zipinfo -1 "$OUTPUT")
nl=$'\n'
case "${nl}${listing}${nl}" in
  *"${nl}"*"_CodeSignature"*|*"${nl}"*"embedded.mobileprovision"*|*"${nl}"*"__MACOSX"*)
    echo "IPA still contains a signature, profile, or __MACOSX folder" >&2
    exit 1
    ;;
esac
outside=$(printf '%s\n' "$listing" | grep -v '^Payload/' || true)
if [[ -n "$outside" ]]; then
  echo "IPA contains entries outside Payload/" >&2
  printf '%s\n' "$outside" | head
  exit 1
fi
case "${nl}${listing}${nl}" in
  *"${nl}Payload/${APP_NAME}/Info.plist${nl}"*) ;;
  *)
    echo "IPA is missing Payload/$APP_NAME/Info.plist" >&2
    exit 1
    ;;
esac

# Store the absolute path. zip was given an absolute --output, so this is it.
IPA_SIZE=$(stat -f%z "$OUTPUT")
echo "IPA_SIZE=$IPA_SIZE"
echo "Created $(du -h "$OUTPUT" | awk '{print $1}') IPA at $OUTPUT ($IPA_SIZE bytes)"
if [[ "$IPA_SIZE" -ge 2147483648 ]]; then
  echo "IPA is ${IPA_SIZE} bytes, which is GitHub's 2 GiB release limit or larger." >&2
  exit 1
fi
