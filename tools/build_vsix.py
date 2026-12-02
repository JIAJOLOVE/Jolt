#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 editors/vscode 打包成 VSIX（纯 zip，不需要 npm / vsce）。

用法:
    python tools/build_vsix.py
产物:
    dist/jolt-<version>.vsix
"""

import json
import os
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "editors", "vscode")
DIST = os.path.join(ROOT, "dist")

CONTENT_TYPES = """<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension=".json" ContentType="application/json" />
  <Default Extension=".js" ContentType="application/javascript" />
  <Default Extension=".vsixmanifest" ContentType="text/xml" />
  <Default Extension=".xml" ContentType="text/xml" />
  <Default Extension=".md" ContentType="text/markdown" />
</Types>
"""

MANIFEST_TMPL = """<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011" xmlns:d="http://schemas.microsoft.com/developer/vsx-schema-design/2011">
  <Metadata>
    <Identity Language="en-US" Id="{name}" Version="{version}" Publisher="{publisher}" />
    <DisplayName>{displayName}</DisplayName>
    <Description xml:space="preserve">{description}</Description>
    <Tags>jolt,jol,ail</Tags>
    <Categories>Programming Languages</Categories>
    <GalleryFlags>Public</GalleryFlags>
    <Properties>
      <Property Id="Microsoft.VisualStudio.Code.Engine" Value="{engine}" />
      <Property Id="Microsoft.VisualStudio.Code.ExtensionKind" Value="workspace" />
      <Property Id="Microsoft.VisualStudio.Code.ExtensionDependencies" Value="" />
      <Property Id="Microsoft.VisualStudio.Code.ExtensionPack" Value="" />
      <Property Id="Microsoft.VisualStudio.Code.LocalizedLanguages" Value="" />
    </Properties>
  </Metadata>
  <Installation>
    <InstallationTarget Id="Microsoft.VisualStudio.Code" />
  </Installation>
  <Dependencies />
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true" />
  </Assets>
</PackageManifest>
"""


def main():
    pkg_path = os.path.join(SRC, "package.json")
    with open(pkg_path, "r", encoding="utf-8-sig") as fh:
        pkg = json.load(fh)

    name = pkg["name"]
    version = pkg["version"]
    publisher = pkg["publisher"]
    engine = pkg.get("engines", {}).get("vscode", "^1.70.0")

    os.makedirs(DIST, exist_ok=True)
    out = os.path.join(DIST, f"{name}-{version}.vsix")

    manifest = MANIFEST_TMPL.format(
        name=name,
        version=version,
        publisher=publisher,
        displayName=pkg.get("displayName", name),
        description=pkg.get("description", ""),
        engine=engine,
    )

    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", CONTENT_TYPES)
        zf.writestr("extension.vsixmanifest", manifest)

        for dirpath, dirnames, filenames in os.walk(SRC):
            dirnames.sort()
            for fn in sorted(filenames):
                full = os.path.join(dirpath, fn)
                rel = os.path.relpath(full, SRC).replace("\\", "/")
                zf.write(full, "extension/" + rel)

    size = os.path.getsize(out)
    print(f"built {out}  ({size} bytes)")

    # GitHub 的 Release 附件不接受 .vsix，再套一层 zip
    zip_out = out + ".zip"
    with zipfile.ZipFile(zip_out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(out, os.path.basename(out))
    print(f"packed {zip_out}  ({os.path.getsize(zip_out)} bytes)  <- 上传这个")

    with zipfile.ZipFile(out) as zf:
        for n in sorted(zf.namelist()):
            print("  ", n)


if __name__ == "__main__":
    main()
