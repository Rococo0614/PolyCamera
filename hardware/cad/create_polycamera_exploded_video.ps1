param(
    [ValidateSet('mode_a', 'mode_b')]
    [string]$State = 'mode_a',
    [ValidateRange(31, 181)]
    [int]$ExplosionFrames = 91,
    [string]$OutputPath = '',
    [switch]$SkipRender,
    [switch]$KeepRawFrames
)

$ErrorActionPreference = 'Stop'

$rendererPath = $MyInvocation.MyCommand.Path
$cadDirectory = Split-Path -Parent $MyInvocation.MyCommand.Path
$repositoryRoot = [IO.Path]::GetFullPath((Join-Path $cadDirectory '..\..'))
$designId = "polycamera_concept_v6_$State"
$assemblyPath = Join-Path $cadDirectory "${designId}_assembly.SLDASM"
$composerPath = Join-Path $cadDirectory 'compose_polycamera_exploded_video.py'
$renderRoot = Join-Path $repositoryRoot "outputs\cad_video\$designId"
$frameDirectory = Join-Path $renderRoot 'solidworks_frames'
$frameManifestPath = Join-Path $renderRoot 'solidworks_frame_manifest.json'
$videoDirectory = Join-Path $repositoryRoot 'hardware\videos'
if ([string]::IsNullOrWhiteSpace($OutputPath)) {
    $OutputPath = Join-Path $videoDirectory "${designId}_exploded_overview.mp4"
} else {
    $OutputPath = [IO.Path]::GetFullPath($OutputPath)
}
$posterPath = [IO.Path]::ChangeExtension($OutputPath, '.poster.png')
$manifestPath = [IO.Path]::ChangeExtension($OutputPath, '.json')

$solidWorksDirectory = 'C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\api\redist'
$sldworksInterop = Join-Path $solidWorksDirectory 'SolidWorks.Interop.sldworks.dll'
$swconstInterop = Join-Path $solidWorksDirectory 'SolidWorks.Interop.swconst.dll'

foreach ($path in @($assemblyPath, $composerPath, $sldworksInterop, $swconstInterop)) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Required video input is missing: $path"
    }
}
foreach ($directory in @($renderRoot, $frameDirectory, $videoDirectory, (Split-Path -Parent $OutputPath))) {
    if (-not (Test-Path -LiteralPath $directory)) {
        [void](New-Item -ItemType Directory -Path $directory)
    }
}

function Get-Sha256Hex {
    param([string]$Path)
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Get-ExpectedFramePaths {
    param(
        [string]$Directory,
        [int]$ExpectedExplosionFrames
    )

    $paths = @()
    foreach ($name in @(
        'assembled_isometric.png',
        'assembled_front.png',
        'assembled_top.png',
        'exploded_isometric.png'
    )) {
        $path = Join-Path $Directory $name
        if (-not (Test-Path -LiteralPath $path)) {
            throw "Required SolidWorks frame is missing: $path"
        }
        $paths += $path
    }
    for ($index = 0; $index -lt $ExpectedExplosionFrames; $index++) {
        $path = Join-Path $Directory ("explode_{0:D4}.png" -f $index)
        if (-not (Test-Path -LiteralPath $path)) {
            throw "Required SolidWorks frame is missing: $path"
        }
        $paths += $path
    }
    $actualFrames = @(Get-ChildItem -LiteralPath $Directory -Filter '*.png' -File)
    if ($actualFrames.Count -ne $paths.Count) {
        throw "Expected exactly $($paths.Count) SolidWorks PNG frames, found $($actualFrames.Count)."
    }
    return $paths
}

function Get-FrameSetSha256 {
    param([string[]]$Paths)

    $entries = @($Paths | Sort-Object | ForEach-Object {
        "$(Split-Path -Leaf $_):$(Get-Sha256Hex -Path $_)"
    })
    $payload = [Text.Encoding]::UTF8.GetBytes(($entries -join "`n") + "`n")
    $digest = [Security.Cryptography.SHA256]::Create()
    try {
        return (($digest.ComputeHash($payload) | ForEach-Object { $_.ToString('x2') }) -join '')
    } finally {
        $digest.Dispose()
    }
}

function Write-FrameManifest {
    $paths = @(Get-ExpectedFramePaths -Directory $frameDirectory -ExpectedExplosionFrames $ExplosionFrames)
    $report = [ordered]@{
        schema_version = 1
        generated_utc = [DateTime]::UtcNow.ToString('o')
        source_assembly = [IO.Path]::GetFileName($assemblyPath)
        source_assembly_sha256 = Get-Sha256Hex -Path $assemblyPath
        renderer = [IO.Path]::GetFileName($rendererPath)
        renderer_sha256 = Get-Sha256Hex -Path $rendererPath
        still_frame_count = 4
        explosion_frame_count = $ExplosionFrames
        frame_count = $paths.Count
        frame_set_sha256 = Get-FrameSetSha256 -Paths $paths
    }
    [IO.File]::WriteAllText(
        $frameManifestPath,
        (($report | ConvertTo-Json -Depth 4) + "`n"),
        [Text.UTF8Encoding]::new($false))
}

function Assert-FrameManifest {
    if (-not (Test-Path -LiteralPath $frameManifestPath)) {
        throw "SolidWorks frame manifest is missing: $frameManifestPath"
    }
    $report = Get-Content -LiteralPath $frameManifestPath -Raw | ConvertFrom-Json
    $paths = @(Get-ExpectedFramePaths -Directory $frameDirectory -ExpectedExplosionFrames $ExplosionFrames)
    if ([int]$report.schema_version -ne 1 -or
        [int]$report.explosion_frame_count -ne $ExplosionFrames -or
        [int]$report.frame_count -ne $paths.Count -or
        $report.source_assembly_sha256 -ne (Get-Sha256Hex -Path $assemblyPath) -or
        $report.renderer_sha256 -ne (Get-Sha256Hex -Path $rendererPath) -or
        $report.frame_set_sha256 -ne (Get-FrameSetSha256 -Paths $paths)) {
        throw 'The SolidWorks frame set does not match its source assembly and renderer provenance.'
    }
}

[void][Reflection.Assembly]::LoadFrom($sldworksInterop)
[void][Reflection.Assembly]::LoadFrom($swconstInterop)

$source = @'
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using SolidWorks.Interop.sldworks;
using SolidWorks.Interop.swconst;

public static class PolyCameraExplodedVideoRenderer
{
    private sealed class MovingComponent
    {
        public Component2 Component;
        public double[] BaseTransform;
        public double[] TranslationMm;
        public double Start;
        public double End;
    }

    private static double SmoothStep(double value)
    {
        value = Math.Max(0.0, Math.Min(1.0, value));
        return value * value * (3.0 - 2.0 * value);
    }

    private static double LocalProgress(double progress, double start, double end)
    {
        if (progress <= start) return 0.0;
        if (progress >= end) return 1.0;
        return SmoothStep((progress - start) / (end - start));
    }

    private static double[] CloneArray(double[] values)
    {
        double[] copy = new double[values.Length];
        Array.Copy(values, copy, values.Length);
        return copy;
    }

    private static bool StartsWith(string value, string prefix)
    {
        return value != null && value.StartsWith(prefix, StringComparison.OrdinalIgnoreCase);
    }

    private static double[] GetWorldCenter(MathUtility mathUtility, Component2 component)
    {
        object bodyInfo;
        object[] bodies = (object[])component.GetBodies3((int)swBodyType_e.swSolidBody, out bodyInfo);
        if (bodies == null || bodies.Length == 0)
            throw new InvalidOperationException("Video component has no solid bodies: " + component.Name2);
        double[] bounds = new double[]
        {
            double.PositiveInfinity, double.PositiveInfinity, double.PositiveInfinity,
            double.NegativeInfinity, double.NegativeInfinity, double.NegativeInfinity
        };
        MathTransform transform = component.Transform2;
        foreach (object entry in bodies)
        {
            Body2 body = (Body2)entry;
            double[] box = (double[])body.GetBodyBox();
            foreach (double x in new double[] { box[0], box[3] })
                foreach (double y in new double[] { box[1], box[4] })
                    foreach (double z in new double[] { box[2], box[5] })
                    {
                        MathPoint point = (MathPoint)mathUtility.CreatePoint(new double[] { x, y, z });
                        double[] world = (double[])((MathPoint)point.MultiplyTransform(transform)).ArrayData;
                        for (int axis = 0; axis < 3; axis++)
                        {
                            bounds[axis] = Math.Min(bounds[axis], world[axis] * 1000.0);
                            bounds[axis + 3] = Math.Max(bounds[axis + 3], world[axis] * 1000.0);
                        }
                    }
        }
        return new double[]
        {
            (bounds[0] + bounds[3]) * 0.5,
            (bounds[1] + bounds[4]) * 0.5,
            (bounds[2] + bounds[5]) * 0.5
        };
    }

    private static int CardinalIndex(double x, double y)
    {
        double angle = Math.Atan2(y, x) * 180.0 / Math.PI;
        if (angle < 0.0) angle += 360.0;
        return ((int)Math.Round(angle / 90.0, MidpointRounding.AwayFromZero)) % 4;
    }

    private static bool MotionFor(
        Component2 component,
        MathUtility mathUtility,
        out double[] translation,
        out double start,
        out double end)
    {
        string fileName = Path.GetFileName(component.GetPathName());
        double[] center = GetWorldCenter(mathUtility, component);
        double radialLength = Math.Sqrt(center[0] * center[0] + center[1] * center[1] + center[2] * center[2]);
        if (fileName.Equals("LUCID_PHX24_C_RJ45_613-563-B.SLDPRT", StringComparison.OrdinalIgnoreCase))
        {
            translation = new double[]
            {
                center[0] * 360.0 / radialLength,
                center[1] * 360.0 / radialLength,
                center[2] * 360.0 / radialLength
            };
            start = 0.00; end = 0.31; return true;
        }
        if (fileName.Equals("CCS_LDR2-90SW2.SLDPRT", StringComparison.OrdinalIgnoreCase))
        {
            translation = new double[]
            {
                -center[0] * 160.0 / radialLength,
                -center[1] * 160.0 / radialLength,
                -center[2] * 160.0 / radialLength
            };
            start = 0.10; end = 0.41; return true;
        }
        if (fileName.Equals("TPL_TSPOT4_head_bracket.SLDPRT", StringComparison.OrdinalIgnoreCase))
        {
            translation = new double[]
            {
                center[0] * 180.0 / radialLength,
                center[1] * 180.0 / radialLength,
                center[2] * 180.0 / radialLength
            };
            int index = CardinalIndex(center[0], center[1]);
            start = 0.24 + index * 0.06; end = start + 0.38; return true;
        }
        if (fileName.Equals("TPL_TSPOT4_controller.SLDPRT", StringComparison.OrdinalIgnoreCase))
        {
            double horizontal = Math.Sqrt(center[0] * center[0] + center[1] * center[1]);
            translation = new double[]
            {
                center[0] * 130.0 / horizontal,
                center[1] * 130.0 / horizontal,
                -55.0
            };
            int index = CardinalIndex(center[0], center[1]);
            start = 0.52 + index * 0.04; end = start + 0.36; return true;
        }
        translation = null;
        start = 0.0;
        end = 0.0;
        return false;
    }

    private static void SetProgress(MathUtility mathUtility, List<MovingComponent> moving, double progress)
    {
        foreach (MovingComponent item in moving)
        {
            double amount = LocalProgress(progress, item.Start, item.End);
            double[] data = CloneArray(item.BaseTransform);
            data[9] += item.TranslationMm[0] * amount / 1000.0;
            data[10] += item.TranslationMm[1] * amount / 1000.0;
            data[11] += item.TranslationMm[2] * amount / 1000.0;
            MathTransform transform = (MathTransform)mathUtility.CreateTransform(data);
            item.Component.Transform2 = transform;
            if (item.Component.Transform2 == null)
                throw new InvalidOperationException("SolidWorks rejected a video transform for " + item.Component.Name2 + ".");
        }
    }

    private static void SaveImage(ModelDoc2 model, string path)
    {
        model.GraphicsRedraw2();
        Thread.Sleep(45);
        int errors = 0;
        int warnings = 0;
        bool saved = model.Extension.SaveAs(
            path,
            (int)swSaveAsVersion_e.swSaveAsCurrentVersion,
            (int)swSaveAsOptions_e.swSaveAsOptions_Silent,
            null,
            ref errors,
            ref warnings);
        if (!saved || errors != 0 || !File.Exists(path))
            throw new InvalidOperationException("Could not save SolidWorks video frame " + path + ". Error=" + errors);
    }

    private static void ShowView(ModelDoc2 model, string name, swStandardViews_e view)
    {
        model.ShowNamedView2(name, (int)view);
        model.ViewZoomtofit2();
        model.GraphicsRedraw2();
        Thread.Sleep(250);
    }

    private static HashSet<int> ExistingProcessIds()
    {
        HashSet<int> ids = new HashSet<int>();
        foreach (Process process in Process.GetProcessesByName("SLDWORKS"))
            ids.Add(process.Id);
        return ids;
    }

    public static string Run(string assemblyPath, string frameDirectory, int frameCount)
    {
        Directory.CreateDirectory(frameDirectory);
        foreach (string stale in Directory.GetFiles(frameDirectory, "*.png")) File.Delete(stale);

        HashSet<int> processesBefore = ExistingProcessIds();
        Type applicationType = Type.GetTypeFromProgID("SldWorks.Application");
        if (applicationType == null) throw new InvalidOperationException("SolidWorks COM registration was not found.");
        SldWorks application = (SldWorks)Activator.CreateInstance(applicationType);
        int processId = application.GetProcessID();
        bool ownsApplication = !processesBefore.Contains(processId);
        bool previousCommandInProgress = application.CommandInProgress;
        bool previousVisible = application.Visible;
        ModelDoc2 model = null;
        List<string> openedTitles = new List<string>();
        try
        {
            object[] existingDocuments = (object[])application.GetDocuments();
            if (!ownsApplication && existingDocuments != null && existingDocuments.Length > 0)
                throw new InvalidOperationException(
                    "SolidWorks automation resolved to an existing session with open documents. " +
                    "Close that session or run the video build from a separate Windows session.");

            application.Visible = true;
            application.CommandInProgress = true;
            application.FrameState = (int)swWindowState_e.swWindowMaximized;

            int errors = 0;
            int warnings = 0;
            int options = (int)swOpenDocOptions_e.swOpenDocOptions_Silent |
                (int)swOpenDocOptions_e.swOpenDocOptions_ReadOnly;
            model = application.OpenDoc6(
                assemblyPath,
                (int)swDocumentTypes_e.swDocASSEMBLY,
                options,
                "",
                ref errors,
                ref warnings);
            if (model == null || errors != 0)
                throw new InvalidOperationException("Could not open the video assembly. Error=" + errors);

            object[] allOpen = (object[])application.GetDocuments();
            if (allOpen != null)
                foreach (object entry in allOpen) openedTitles.Add(((ModelDoc2)entry).GetTitle());

            AssemblyDoc assembly = (AssemblyDoc)model;
            assembly.ResolveAllLightWeightComponents(true);
            MathUtility mathUtility = (MathUtility)application.GetMathUtility();
            object[] components = (object[])assembly.GetComponents(true);
            if (components == null || components.Length != 12)
                throw new InvalidOperationException("Expected the authoritative 12-component v6 assembly.");

            List<MovingComponent> moving = new List<MovingComponent>();
            foreach (object entry in components)
            {
                Component2 component = (Component2)entry;
                double[] translation;
                double start;
                double end;
                if (!MotionFor(component, mathUtility, out translation, out start, out end)) continue;
                model.ClearSelection2(true);
                component.Select4(false, null, false);
                assembly.UnfixComponent();
                model.ClearSelection2(true);
                moving.Add(new MovingComponent
                {
                    Component = component,
                    BaseTransform = CloneArray((double[])component.Transform2.ArrayData),
                    TranslationMm = translation,
                    Start = start,
                    End = end
                });
            }
            if (moving.Count != 10)
                throw new InvalidOperationException("Expected ten independently exploded OEM components, found " + moving.Count + ".");

            SetProgress(mathUtility, moving, 0.0);
            ShowView(model, "*Isometric", swStandardViews_e.swIsometricView);
            SaveImage(model, Path.Combine(frameDirectory, "assembled_isometric.png"));
            ShowView(model, "*Front", swStandardViews_e.swFrontView);
            SaveImage(model, Path.Combine(frameDirectory, "assembled_front.png"));
            ShowView(model, "*Top", swStandardViews_e.swTopView);
            SaveImage(model, Path.Combine(frameDirectory, "assembled_top.png"));

            SetProgress(mathUtility, moving, 1.0);
            ShowView(model, "*Isometric", swStandardViews_e.swIsometricView);
            for (int index = 0; index < frameCount; index++)
            {
                double progress = frameCount == 1 ? 1.0 : (double)index / (double)(frameCount - 1);
                SetProgress(mathUtility, moving, progress);
                string path = Path.Combine(frameDirectory, "explode_" + index.ToString("D4", CultureInfo.InvariantCulture) + ".png");
                SaveImage(model, path);
            }
            SaveImage(model, Path.Combine(frameDirectory, "exploded_isometric.png"));

            SetProgress(mathUtility, moving, 0.0);
            return "process_id=" + processId + "; owned=" + ownsApplication + "; frames=" + frameCount;
        }
        finally
        {
            if (model != null)
            {
                try { application.CloseDoc(model.GetTitle()); } catch { }
            }
            if (ownsApplication)
            {
                try { application.ExitApp(); } catch { }
            }
            else
            {
                application.CommandInProgress = previousCommandInProgress;
                application.Visible = previousVisible;
            }
        }
    }
}
'@

if (-not ('PolyCameraExplodedVideoRenderer' -as [type])) {
    Add-Type -TypeDefinition $source -ReferencedAssemblies @(
        'System.dll',
        'System.Core.dll',
        $sldworksInterop,
        $swconstInterop
    )
}

if ($SkipRender.IsPresent) {
    Assert-FrameManifest
    Write-Output "SolidWorks render reused: frames=$ExplosionFrames"
} else {
    if (Test-Path -LiteralPath $frameManifestPath) {
        [IO.File]::Delete($frameManifestPath)
    }
    $renderResult = [PolyCameraExplodedVideoRenderer]::Run(
        $assemblyPath,
        $frameDirectory,
        $ExplosionFrames
    )
    Write-FrameManifest
    Assert-FrameManifest
    Write-Output "SolidWorks render: $renderResult"
}

$ffmpeg = Get-Command -Name 'ffmpeg.exe' -ErrorAction SilentlyContinue
if ($null -eq $ffmpeg) {
    $wingetLink = Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Links\ffmpeg.exe'
    if (Test-Path -LiteralPath $wingetLink) {
        $ffmpegPath = $wingetLink
    } else {
        $packagePattern = Join-Path $env:LOCALAPPDATA `
            'Microsoft\WinGet\Packages\Gyan.FFmpeg_*\ffmpeg-*\bin\ffmpeg.exe'
        $packageMatches = @(Resolve-Path -Path $packagePattern -ErrorAction SilentlyContinue)
        if ($packageMatches.Count -eq 0) {
            throw 'ffmpeg.exe is required for H.264 composition. Install Gyan.FFmpeg with winget.'
        }
        $ffmpegPath = $packageMatches[0].Path
    }
} else {
    $ffmpegPath = $ffmpeg.Source
}

& python $composerPath `
    --frames $frameDirectory `
    --output $OutputPath `
    --poster $posterPath `
    --manifest $manifestPath `
    --frame-manifest $frameManifestPath `
    --assembly $assemblyPath `
    --state $State `
    --ffmpeg $ffmpegPath
if (-not $?) {
    throw 'Video composition failed.'
}

if (-not $KeepRawFrames.IsPresent) {
    Remove-Item -LiteralPath $frameDirectory -Recurse -Force
}

Write-Output "Video: $OutputPath"
Write-Output "Poster: $posterPath"
Write-Output "Manifest: $manifestPath"
