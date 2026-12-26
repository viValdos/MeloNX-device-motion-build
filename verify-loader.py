#!/usr/bin/env python3
"""Feed Swift-generated mod settings into the real MeloNX loader on synthetic files.

Run after verify-mods.swift with MELONX_TEST_EXPORT set to its export directory.
Requires .NET 10. Only the document root and logger are substituted. No game,
patch instructions or emulation are involved.
"""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

src = Path(sys.argv[1]).resolve() / "src"
dotnet = str(Path(sys.argv[2]).resolve()) if len(sys.argv) > 2 else "dotnet"
loader = (src / "Ryujinx.HLE/HOS/ModLoader.cs").read_text(encoding="utf-8-sig")
assert "if (!mod.AllowsPatch(patchFile))" in loader
assert "MELONX_TEST_EXPORT" in os.environ
prefix = """
using System;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Globalization;
using System.Collections.Generic;
using System.Text;
using Ryujinx.Common.Configuration;
using Ryujinx.Common.Utilities;
using Ryujinx.Library;
static class AppDataManager {
    public static string BaseDirPath => Path.Combine(Environment.CurrentDirectory, "sandbox");
    public static string GamesDirPath => Path.Combine(BaseDirPath, "games");
    public static string GetModsPath() => Path.Combine(BaseDirPath, "mods");
    public static string GetSdModsPath() => Path.Combine(BaseDirPath, "sdcard", "atmosphere");
}
enum LogClass { ModLoader }
class Logger {
    public static Logger Info => null;
    public static Logger Warning => null;
    public void Print(LogClass c, string text) => Console.WriteLine(text);
}
"""
tests = r'''
        const ulong AppId = 0x0100abcd1234e000;
        static readonly string id = AppId.ToString("x16");
        static int count;
        static void Check(bool ok, string name) {
            if (!ok) throw new Exception("FAIL " + name);
            Console.WriteLine("PASS  " + name);
            count++;
        }
        static ModCache Read() {
            var ml = new ModLoader();
            ml.CollectMods(new[]{AppId}, GetModsBasePath(), GetSdModsBasePath());
            return ml._appMods[AppId];
        }
        static unsafe int Extract(string archive, string destination) {
            var zip = Encoding.UTF8.GetBytes(archive + "\0");
            var dir = Encoding.UTF8.GetBytes(destination + Path.DirectorySeparatorChar + "\0");
            delegate* unmanaged<byte*, byte*, int, int> extract = &ZipNative.ExtractZip;
            fixed (byte* a = zip, b = dir) { return extract(a, b, 0); }
        }
        static void Main() {
            var export = Environment.GetEnvironmentVariable("MELONX_TEST_EXPORT");
            var root = Path.Combine(GetModsBasePath(), "contents", id.ToUpperInvariant());
            var pack = Path.Combine(root, "Ocean");
            var alt = Path.Combine(GetSdModsBasePath(), "contents", id, "Ocean", "romfs");
            var json = Path.Combine(AppDataManager.GamesDirPath, id, "mods.json");
            Directory.CreateDirectory(Path.GetDirectoryName(json));
            Directory.CreateDirectory(Path.Combine(pack, "romfs"));
            Directory.CreateDirectory(Path.Combine(pack, "exefs"));
            Directory.CreateDirectory(alt);
            File.Copy(Path.Combine(export, "mods.json"), json);
            var app = Read();
            Check(!app.ExefsDirs.Single().Enabled, "Swift setting disables named ExeFS after app relocation");
            Check(!app.RomfsDirs.Single(d => d.Path.Parent.FullName == pack).Enabled,
                  "Same setting disables named RomFS");
            Check(app.RomfsDirs.Single(d => d.Path.FullName == alt).Enabled, "SD mod with the same name unaffected");
            var newRoot = Path.Combine(GetModsBasePath(), "contents", id);
            string staging = Path.Combine(GetModsBasePath(), "temporary");
            Directory.Move(root, staging);
            Directory.Move(staging, newRoot);
            string direct = Path.Combine(newRoot, "exefs");
            Directory.CreateDirectory(direct);
            var a = new FileInfo(Path.Combine(direct, "1.0.1.pchtxt"));
            var b = new FileInfo(Path.Combine(direct, "Neighbor.ips"));
            File.WriteAllText(a.FullName, "fixture A");
            File.WriteAllText(b.FullName, "fixture B");
            File.Copy(Path.Combine(export, "loose.json"), json, true);
            app = Read();
            var folder = app.ExefsDirs.Single(d => d.Path.FullName == direct);
            Check(folder.Enabled && !folder.AllowsPatch(a), "Exact loose PCHTXT file disabled after relocation");
            Check(folder.AllowsPatch(b), "Sibling IPS still enabled");
            var named = app.ExefsDirs.Single(d => d.Name == "Ocean");
            Check(named.AllowsPatch(new FileInfo(Path.Combine(named.Path.FullName, a.Name))),
                  "Same patch filename in a named folder is unaffected");
            var metadata = JsonHelper.DeserializeFromFile(json, _serializerContext.ModMetadata);
            Check(metadata.Mods.Any(m => m.Name == "My widescreen mod"), "User label survives native deserialization");
            foreach (var m in metadata.Mods) m.Enabled = true;
            metadata.Mods.Add(new Mod { Name="Neighbor", Path=b.FullName, Enabled=false });
            File.WriteAllText(json, JsonHelper.Serialize(metadata, _serializerContext.ModMetadata));
            folder = Read().ExefsDirs.Single(d => d.Path.FullName == direct);
            Check(folder.AllowsPatch(a) && !folder.AllowsPatch(b), "Re-enable one patch and disable just its neighbor");
            metadata.Mods.Add(new Mod { Name="Legacy", Path=direct, Enabled=false });
            File.WriteAllText(json, JsonHelper.Serialize(metadata, _serializerContext.ModMetadata));
            folder = Read().ExefsDirs.Single(d => d.Path.FullName == direct);
            Check(!folder.Enabled && !folder.AllowsPatch(a), "Parent switch takes precedence");
            File.WriteAllText(json, "{\"mods\":null}");
            Check(Read().ExefsDirs.All(d => d.Enabled), "Null metadata is tolerated");
            Check(File.ReadAllText(a.FullName)=="fixture A" && File.ReadAllText(b.FullName)=="fixture B",
                  "Neither patch file was rewritten");
            string archive = Path.Combine(AppDataManager.BaseDirPath, "sample.zip");
            ZipFile.CreateFromDirectory(newRoot, archive);
            string imported = Path.Combine(AppDataManager.BaseDirPath, "unzipped");
            Check(Extract(archive, imported) == 0 && File.ReadAllText(Path.Combine(imported, "exefs", a.Name)) == "fixture A",
                  "Native ZIP reader extracts a mod with an ExeFS subdirectory");
            Check(Extract(archive, imported) != 0, "ZIP copy mode refuses to overwrite an existing file");
            Console.WriteLine($"Completed {count} native checks.");
        }
    }
}
'''
with tempfile.TemporaryDirectory(prefix="melonx-loader-") as directory:
    work = Path(directory)
    (work / "Probe.csproj").write_text(
        '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>net10.0</TargetFramework>'
        '<OutputType>Exe</OutputType><AllowUnsafeBlocks>true</AllowUnsafeBlocks>'
        '<NuGetAudit>false</NuGetAudit><ImplicitUsings>disable</ImplicitUsings></PropertyGroup></Project>',
        encoding="utf-8")
    (work / "NuGet.Config").write_text('<configuration><packageSources><clear/></packageSources></configuration>', encoding="utf-8")
    for path in ["Configuration/Mod.cs", "Configuration/ModMetadata.cs",
                 "Configuration/ModMetadataJsonSerializerContext.cs", "Utilities/JsonHelper.cs"]:
        shutil.copyfile(src / "Ryujinx.Common" / path, work / Path(path).name)
    shutil.copyfile(src / "Ryujinx.Library/Compression/NativeZip.cs", work / "NativeZip.cs")
    body = loader[loader.index("namespace Ryujinx.HLE.HOS"):loader.index("        internal IStorage ApplyRomFsMods")]
    (work / "Program.cs").write_text(prefix + body + tests, encoding="utf-8")
    env = dict(os.environ, DOTNET_CLI_HOME=str(work), DOTNET_CLI_TELEMETRY_OPTOUT="1", DOTNET_NOLOGO="1",
               DOTNET_SKIP_FIRST_TIME_EXPERIENCE="1", DOTNET_CLI_WORKLOAD_UPDATE_NOTIFY_DISABLE="1",
               DOTNET_GENERATE_ASPNET_CERTIFICATE="false", NUGET_PACKAGES=str(work / "pkg"))
    subprocess.run([dotnet, "run", "--project", "Probe.csproj", "--disable-build-servers"], cwd=work, env=env, check=True)
