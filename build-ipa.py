#!/usr/bin/env python3
import argparse
import os
import plistlib
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from zipfile import BadZipFile, ZipFile


ROOT = Path(__file__).resolve().parent
CYAN = "https://github.com/asdfzxcvbn/pyzule-rw/archive/740d3716dcd98c20c000f12cdb88f1f0b2a533a4.zip"
EXTENSION = Path("Extensions/OpenYouTubeSafariExtension/OpenYouTubeSafariExtension.appex")


def copy_sources(build):
    # Match CI's non-recursive checkout without discarding local source edits.
    def ignore(directory, _files):
        excluded = {".git", ".theos", "packages", ".DS_Store"}
        if Path(directory) == ROOT / "Tweaks/iSponsorBlock/Headers":
            excluded.add("YouTubeHeader")
        return excluded

    for name in ("Makefile", "control", "SideloadFixes.xm", "YTMinimal.plist"):
        shutil.copy2(ROOT / name, build / name)
    for name in ("Headers", "Tweaks", "Extensions"):
        shutil.copytree(ROOT / name, build / name, symlinks=True, ignore=ignore)


def build_package(build):
    command = [shutil.which("gmake") or "make", "package", "FINALPACKAGE=1", "TARGET_DSYMUTIL=dsymutil"]
    if os.environ.get("ENABLE_ISPONSORBLOCK", "1") == "1":
        # Alderis targets iOS 12, which recent Xcode versions no longer accept.
        sdk = subprocess.check_output(["xcrun", "--sdk", "iphoneos", "--show-sdk-path"], text=True).strip()
        with (Path(sdk) / "SDKSettings.plist").open("rb") as settings:
            minimum = plistlib.load(settings)["SupportedTargets"]["iphoneos"]["MinimumDeploymentTarget"]
        if int(minimum.split(".")[0]) > 12:
            command.append(f"ADDITIONAL_XCODEFLAGS=IPHONEOS_DEPLOYMENT_TARGET={minimum}")
    subprocess.run(command, cwd=build, check=True)
    return (build / ".theos/last_package").read_text().strip()


def main():
    parser = argparse.ArgumentParser(description="Build a local YTMinimal IPA and matching dSYMs.")
    parser.add_argument("ipa", type=Path, help="Decrypted YouTube IPA")
    args = parser.parse_args()
    ipa = args.ipa.resolve()
    if not ipa.is_file():
        parser.error(f"IPA not found: {ipa}")
    if not os.environ.get("THEOS") or not (Path(os.environ["THEOS"]) / "sdks/iPhoneOS16.5.sdk").is_dir():
        parser.error("Set THEOS to a Theos installation with sdks/iPhoneOS16.5.sdk.")
    if not (ROOT / EXTENSION / "Info.plist").is_file():
        parser.error("Run git submodule update --init from the repository root.")
    if shutil.which("cyan"):
        cyan = ["cyan"]
    elif shutil.which("uvx"):
        cyan = ["uvx", "--from", CYAN, "cyan"]
    else:
        parser.error("Install cyan or uv (brew install uv).")

    try:
        with ZipFile(ipa) as archive:
            info = plistlib.loads(archive.read("Payload/YouTube.app/Info.plist"))
    except (BadZipFile, KeyError, plistlib.InvalidFileException) as error:
        parser.error(f"Invalid YouTube IPA: {error}")
    youtube_version = info.get("CFBundleShortVersionString", "")
    if not isinstance(youtube_version, str) or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)*", youtube_version):
        parser.error("Invalid YouTube version in Info.plist.")
    version = re.search(r"^Version: ([\w.+~-]+)$", (ROOT / "control").read_text(), re.M)
    if not version:
        parser.error("Missing or invalid Version in control.")
    name = f"YTMinimal_{version.group(1)} ({youtube_version})"
    output = ROOT / "packages" / f"{name}.ipa"
    symbol_zip = output.with_name(f"{name}_dSYMs.zip")
    if ipa in (output.resolve(), symbol_zip.resolve()):
        parser.error("The input IPA cannot be the build output.")

    with tempfile.TemporaryDirectory(prefix="ytminimal-") as tmp:
        build = Path(tmp)
        copy_sources(build)
        deb = build_package(build)
        result = build / "YTMinimal.ipa"
        subprocess.run([*cyan, "-i", ipa, "-o", result, "-uwef", deb, EXTENSION], cwd=build, check=True)
        with ZipFile(result) as archive:
            archive.getinfo("Payload/YouTube.app/Frameworks/YTMinimal.dylib")
            archive.getinfo(f"Payload/YouTube.app/PlugIns/{EXTENSION.name}/Info.plist")
        symbols = build / "dSYMs"
        symbols.mkdir()
        for path in (build / ".theos").rglob("*.dSYM"):
            shutil.copytree(path, symbols / path.name)
        if not (symbols / "YTMinimal.dylib.dSYM").is_dir():
            parser.error("Theos did not generate YTMinimal debug symbols.")
        archive_path = shutil.make_archive(str(symbols), "zip", symbols)
        output.parent.mkdir(exist_ok=True)
        shutil.move(archive_path, symbol_zip)
        shutil.move(result, output)
        print(output)
        print(symbol_zip)


if __name__ == "__main__":
    main()
