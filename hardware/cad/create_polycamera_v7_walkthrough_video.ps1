param(
    [ValidateRange(31, 121)]
    [int]$MotionFrames = 49,
    [string]$OutputPath = '',
    [switch]$SkipRender,
    [switch]$KeepRawFrames
)

$ErrorActionPreference = 'Stop'

$rendererPath = $MyInvocation.MyCommand.Path
$cadDirectory = Split-Path -Parent $MyInvocation.MyCommand.Path
$repositoryRoot = [IO.Path]::GetFullPath((Join-Path $cadDirectory '..\..'))
$designId = 'polycamera_concept_v7_mode_a'
$assemblyPath = Join-Path $cadDirectory "${designId}_assembly.SLDASM"
$assemblyReportPath = Join-Path $cadDirectory "${designId}_assembly_report.json"
$composerPath = Join-Path $cadDirectory 'compose_polycamera_v7_walkthrough_video.py'
$renderRoot = Join-Path $repositoryRoot "outputs\cad_video\$designId"
$frameDirectory = Join-Path $renderRoot 'solidworks_frames'
$frameManifestPath = Join-Path $renderRoot 'solidworks_frame_manifest.json'
$videoDirectory = Join-Path $repositoryRoot 'hardware\videos'
if ([string]::IsNullOrWhiteSpace($OutputPath)) {
    $OutputPath = Join-Path $videoDirectory "${designId}_component_walkthrough.mp4"
} else {
    $OutputPath = [IO.Path]::GetFullPath($OutputPath)
}
$posterPath = [IO.Path]::ChangeExtension($OutputPath, '.poster.png')
$manifestPath = [IO.Path]::ChangeExtension($OutputPath, '.json')

$solidWorksDirectory = 'C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\api\redist'
$sldworksInterop = Join-Path $solidWorksDirectory 'SolidWorks.Interop.sldworks.dll'
$swconstInterop = Join-Path $solidWorksDirectory 'SolidWorks.Interop.swconst.dll'

foreach ($path in @($assemblyPath, $assemblyReportPath, $composerPath, $sldworksInterop, $swconstInterop)) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Required v7 video input is missing: $path"
    }
}
$assemblyReport = Get-Content -LiteralPath $assemblyReportPath -Raw | ConvertFrom-Json
if ($assemblyReport.status -ne 'complete' -or [int]$assemblyReport.component_count -ne 23 -or
    [int]$assemblyReport.unexpected_interference_count -ne 0) {
    throw 'The authoritative v7 assembly report is not ready for video rendering.'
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
        [int]$ExpectedMotionFrames
    )

    $paths = @()
    foreach ($name in @('overview_isometric.png', 'overview_front.png', 'overview_top.png')) {
        $path = Join-Path $Directory $name
        if (-not (Test-Path -LiteralPath $path)) {
            throw "Required SolidWorks frame is missing: $path"
        }
        $paths += $path
    }
    foreach ($prefix in @('camera', 'ring', 'spotlight', 'turntable')) {
        for ($index = 0; $index -lt $ExpectedMotionFrames; $index++) {
            $path = Join-Path $Directory ("{0}_{1:D4}.png" -f $prefix, $index)
            if (-not (Test-Path -LiteralPath $path)) {
                throw "Required SolidWorks frame is missing: $path"
            }
            $paths += $path
        }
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
    $paths = @(Get-ExpectedFramePaths -Directory $frameDirectory -ExpectedMotionFrames $MotionFrames)
    $report = [ordered]@{
        schema_version = 1
        generated_utc = [DateTime]::UtcNow.ToString('o')
        source_assembly = [IO.Path]::GetFileName($assemblyPath)
        source_assembly_sha256 = Get-Sha256Hex -Path $assemblyPath
        source_assembly_report = [IO.Path]::GetFileName($assemblyReportPath)
        source_assembly_report_sha256 = Get-Sha256Hex -Path $assemblyReportPath
        renderer = [IO.Path]::GetFileName($rendererPath)
        renderer_sha256 = Get-Sha256Hex -Path $rendererPath
        overview_frame_count = 3
        motion_frame_count_per_component = $MotionFrames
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
    $paths = @(Get-ExpectedFramePaths -Directory $frameDirectory -ExpectedMotionFrames $MotionFrames)
    if ([int]$report.schema_version -ne 1 -or
        [int]$report.motion_frame_count_per_component -ne $MotionFrames -or
        [int]$report.frame_count -ne $paths.Count -or
        $report.source_assembly_sha256 -ne (Get-Sha256Hex -Path $assemblyPath) -or
        $report.source_assembly_report_sha256 -ne (Get-Sha256Hex -Path $assemblyReportPath) -or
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
using System.Threading;
using SolidWorks.Interop.sldworks;
using SolidWorks.Interop.swconst;

public static class PolyCameraV7VideoRenderer
{
    private sealed class Motion
    {
        public Component2 Component;
        public double[] BaseTransform;
        public double[] TranslationMm;
        public double Start;
        public double End;
    }

    private static HashSet<int> ExistingProcessIds()
    {
        HashSet<int> ids = new HashSet<int>();
        foreach (Process process in Process.GetProcessesByName("SLDWORKS")) ids.Add(process.Id);
        return ids;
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

    private static double[] Clone(double[] values)
    {
        double[] result = new double[values.Length];
        Array.Copy(values, result, values.Length);
        return result;
    }

    private static string FileName(Component2 component)
    {
        return Path.GetFileName(component.GetPathName());
    }

    private static double[] WorldCenter(MathUtility utility, Component2 component)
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
            double[] box = (double[])((Body2)entry).GetBodyBox();
            foreach (double x in new double[] { box[0], box[3] })
            foreach (double y in new double[] { box[1], box[4] })
            foreach (double z in new double[] { box[2], box[5] })
            {
                MathPoint point = (MathPoint)utility.CreatePoint(new double[] { x, y, z });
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
            0.5 * (bounds[0] + bounds[3]),
            0.5 * (bounds[1] + bounds[4]),
            0.5 * (bounds[2] + bounds[5])
        };
    }

    private static Component2 FindOne(List<Component2> components, string fileName)
    {
        List<Component2> matches = components.FindAll(
            component => FileName(component).Equals(fileName, StringComparison.OrdinalIgnoreCase));
        if (matches.Count != 1)
            throw new InvalidOperationException("Expected one component for " + fileName + ", found " + matches.Count + ".");
        return matches[0];
    }

    private static List<Component2> FindAll(List<Component2> components, string fileName)
    {
        return components.FindAll(
            component => FileName(component).Equals(fileName, StringComparison.OrdinalIgnoreCase));
    }

    private static void MakeMovable(ModelDoc2 model, AssemblyDoc assembly, Component2 component)
    {
        model.ClearSelection2(true);
        component.Select4(false, null, false);
        assembly.UnfixComponent();
        model.ClearSelection2(true);
    }

    private static void SetComponentVisibility(ModelDoc2 model, Component2 component, bool visible)
    {
        model.ClearSelection2(true);
        component.Select4(false, null, false);
        if (visible) model.ShowComponent2(); else model.HideComponent2();
        model.ClearSelection2(true);
        model.GraphicsRedraw2();
    }

    private static void AssertModuleIsolation(List<Component2> components, List<Component2> moduleComponents)
    {
        foreach (Component2 component in components)
        {
            bool shouldBeVisible = moduleComponents.Contains(component);
            bool isHidden = component.IsHidden(false);
            if (shouldBeVisible == isHidden)
                throw new InvalidOperationException("Turntable isolate visibility is incorrect for " + component.Name2 + ".");
        }
    }

    private static Motion CreateMotion(Component2 component, double[] translationMm, double start, double end)
    {
        return new Motion
        {
            Component = component,
            BaseTransform = Clone((double[])component.Transform2.ArrayData),
            TranslationMm = translationMm,
            Start = start,
            End = end
        };
    }

    private static void SetProgress(MathUtility utility, List<Motion> motions, double progress)
    {
        foreach (Motion motion in motions)
        {
            double amount = LocalProgress(progress, motion.Start, motion.End);
            double[] data = Clone(motion.BaseTransform);
            data[9] += motion.TranslationMm[0] * amount / 1000.0;
            data[10] += motion.TranslationMm[1] * amount / 1000.0;
            data[11] += motion.TranslationMm[2] * amount / 1000.0;
            motion.Component.Transform2 = (MathTransform)utility.CreateTransform(data);
            if (motion.Component.Transform2 == null)
                throw new InvalidOperationException("SolidWorks rejected a video transform for " + motion.Component.Name2 + ".");
        }
    }

    private static void SaveImage(ModelDoc2 model, string path)
    {
        model.GraphicsRedraw2();
        Thread.Sleep(55);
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
            throw new InvalidOperationException("Could not save video frame " + path + ". Error=" + errors);
    }

    private static void ShowView(ModelDoc2 model, string name, swStandardViews_e view)
    {
        model.ShowNamedView2(name, (int)view);
        model.ViewZoomtofit2();
        model.GraphicsRedraw2();
        Thread.Sleep(180);
    }

    private static void ZoomToComponents(ModelDoc2 model, List<Component2> components, int zoomOutCount)
    {
        model.ClearSelection2(true);
        foreach (Component2 component in components) component.Select4(true, null, false);
        model.ViewZoomToSelection();
        model.ClearSelection2(true);
        for (int index = 0; index < zoomOutCount; index++) model.ViewZoomout();
        model.GraphicsRedraw2();
        Thread.Sleep(180);
    }

    private static void CaptureMotion(
        ModelDoc2 model,
        MathUtility utility,
        List<Motion> motions,
        string frameDirectory,
        string prefix,
        int frameCount)
    {
        for (int index = 0; index < frameCount; index++)
        {
            double progress = frameCount == 1 ? 1.0 : (double)index / (double)(frameCount - 1);
            SetProgress(utility, motions, progress);
            SaveImage(
                model,
                Path.Combine(frameDirectory, prefix + "_" + index.ToString("D4", CultureInfo.InvariantCulture) + ".png"));
        }
        SetProgress(utility, motions, 0.0);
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

        try
        {
            object[] existingDocuments = (object[])application.GetDocuments();
            if (existingDocuments != null && existingDocuments.Length > 0)
                throw new InvalidOperationException("SolidWorks has open documents; close them before rendering the v7 video.");

            application.Visible = true;
            application.CommandInProgress = true;
            application.FrameState = (int)swWindowState_e.swWindowMaximized;
            int errors = 0;
            int warnings = 0;
            model = application.OpenDoc6(
                assemblyPath,
                (int)swDocumentTypes_e.swDocASSEMBLY,
                (int)swOpenDocOptions_e.swOpenDocOptions_Silent |
                    (int)swOpenDocOptions_e.swOpenDocOptions_ReadOnly,
                "",
                ref errors,
                ref warnings);
            if (model == null || errors != 0)
                throw new InvalidOperationException("Could not open the v7 video assembly. Error=" + errors);

            AssemblyDoc assembly = (AssemblyDoc)model;
            assembly.ResolveAllLightWeightComponents(true);
            MathUtility utility = (MathUtility)application.GetMathUtility();
            object[] entries = (object[])assembly.GetComponents(true);
            if (entries == null || entries.Length != 23)
                throw new InvalidOperationException("Expected the authoritative 23-component v7 assembly.");
            List<Component2> components = new List<Component2>();
            foreach (object entry in entries) components.Add((Component2)entry);

            Component2 camera = FindOne(components, "LUCID_PHX24_C_RJ45_613-563-B.SLDPRT");
            Component2 ring = FindOne(components, "CCS_LDR2-90SW2.SLDPRT");
            Component2 accessories = FindOne(components, "polycamera_v7_mode_a_accessories.SLDPRT");
            List<Component2> spots = FindAll(components, "TPL_TSPOT4_head_bracket.SLDPRT");
            if (spots.Count != 4) throw new InvalidOperationException("Expected four TSPOT4 heads.");
            Component2 spotlight = spots[0];
            double minimumSpotY = WorldCenter(utility, spotlight)[1];
            foreach (Component2 candidate in spots)
            {
                double candidateY = WorldCenter(utility, candidate)[1];
                if (candidateY < minimumSpotY)
                {
                    spotlight = candidate;
                    minimumSpotY = candidateY;
                }
            }

            string[] moduleFiles = new string[]
            {
                "X-RST120AK-DE50.SLDPRT",
                "polycamera_v7_turntable_base_adapter.SLDPRT",
                "polycamera_v7_turntable_load_plate.SLDPRT",
                "polycamera_v7_turntable_locators.SLDPRT",
                "polycamera_v7_fasteners_turntable_base_m6.SLDPRT",
                "polycamera_v7_fasteners_load_plate_m6.SLDPRT",
                "polycamera_v7_fasteners_adapter_frame_m8.SLDPRT"
            };
            Dictionary<string, Component2> module = new Dictionary<string, Component2>(StringComparer.OrdinalIgnoreCase);
            foreach (string file in moduleFiles) module[file] = FindOne(components, file);

            ShowView(model, "*Isometric", swStandardViews_e.swIsometricView);
            SaveImage(model, Path.Combine(frameDirectory, "overview_isometric.png"));
            ShowView(model, "*Front", swStandardViews_e.swFrontView);
            SaveImage(model, Path.Combine(frameDirectory, "overview_front.png"));
            ShowView(model, "*Top", swStandardViews_e.swTopView);
            SaveImage(model, Path.Combine(frameDirectory, "overview_top.png"));

            SetComponentVisibility(model, accessories, false);
            MakeMovable(model, assembly, camera);
            ShowView(model, "*Isometric", swStandardViews_e.swIsometricView);
            ZoomToComponents(model, new List<Component2> { camera, ring }, 3);
            double[] cameraCenter = WorldCenter(utility, camera);
            double cameraRadius = Math.Sqrt(cameraCenter[0] * cameraCenter[0] + cameraCenter[1] * cameraCenter[1] + cameraCenter[2] * cameraCenter[2]);
            List<Motion> cameraMotion = new List<Motion>
            {
                CreateMotion(camera, new double[]
                {
                    cameraCenter[0] * 230.0 / cameraRadius,
                    cameraCenter[1] * 230.0 / cameraRadius,
                    cameraCenter[2] * 230.0 / cameraRadius
                }, 0.0, 1.0)
            };
            CaptureMotion(model, utility, cameraMotion, frameDirectory, "camera", frameCount);

            MakeMovable(model, assembly, ring);
            ShowView(model, "*Isometric", swStandardViews_e.swIsometricView);
            ZoomToComponents(model, new List<Component2> { camera, ring }, 3);
            List<Motion> ringMotion = new List<Motion>
            {
                CreateMotion(ring, new double[] { -110.0, 110.0, 20.0 }, 0.0, 1.0)
            };
            CaptureMotion(model, utility, ringMotion, frameDirectory, "ring", frameCount);

            MakeMovable(model, assembly, spotlight);
            ShowView(model, "*Isometric", swStandardViews_e.swIsometricView);
            ZoomToComponents(model, new List<Component2> { spotlight }, 6);
            double[] spotCenter = WorldCenter(utility, spotlight);
            double spotHorizontal = Math.Sqrt(spotCenter[0] * spotCenter[0] + spotCenter[1] * spotCenter[1]);
            List<Motion> spotMotion = new List<Motion>
            {
                CreateMotion(spotlight, new double[]
                {
                    spotCenter[0] * 230.0 / spotHorizontal,
                    spotCenter[1] * 230.0 / spotHorizontal,
                    35.0
                }, 0.0, 1.0)
            };
            CaptureMotion(model, utility, spotMotion, frameDirectory, "spotlight", frameCount);
            SetComponentVisibility(model, accessories, true);

            List<Component2> moduleComponents = new List<Component2>();
            foreach (string file in moduleFiles) moduleComponents.Add(module[file]);
            foreach (Component2 component in moduleComponents) MakeMovable(model, assembly, component);
            ShowView(model, "*Isometric", swStandardViews_e.swIsometricView);
            foreach (Component2 component in components)
                if (!moduleComponents.Contains(component)) SetComponentVisibility(model, component, false);
            AssertModuleIsolation(components, moduleComponents);
            ZoomToComponents(model, moduleComponents, 2);
            List<Motion> turntableMotion = new List<Motion>
            {
                CreateMotion(module["polycamera_v7_turntable_locators.SLDPRT"], new double[] { 0.0, 0.0, 190.0 }, 0.00, 0.38),
                CreateMotion(module["polycamera_v7_fasteners_load_plate_m6.SLDPRT"], new double[] { 0.0, 0.0, 155.0 }, 0.05, 0.43),
                CreateMotion(module["polycamera_v7_turntable_load_plate.SLDPRT"], new double[] { 0.0, 0.0, 110.0 }, 0.12, 0.55),
                CreateMotion(module["polycamera_v7_fasteners_turntable_base_m6.SLDPRT"], new double[] { 150.0, 0.0, -25.0 }, 0.32, 0.74),
                CreateMotion(module["polycamera_v7_turntable_base_adapter.SLDPRT"], new double[] { 0.0, 0.0, -95.0 }, 0.42, 0.86),
                CreateMotion(module["polycamera_v7_fasteners_adapter_frame_m8.SLDPRT"], new double[] { -155.0, 0.0, -115.0 }, 0.52, 1.00)
            };
            CaptureMotion(model, utility, turntableMotion, frameDirectory, "turntable", frameCount);

            return "process_id=" + processId + "; owned=" + ownsApplication +
                "; overview_frames=3; motion_sets=4; frames_per_set=" + frameCount;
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

if (-not ('PolyCameraV7VideoRenderer' -as [type])) {
    Add-Type -TypeDefinition $source -ReferencedAssemblies @(
        'System.dll',
        'System.Core.dll',
        $sldworksInterop,
        $swconstInterop
    )
}

if ($SkipRender.IsPresent) {
    Assert-FrameManifest
    Write-Output 'SolidWorks v7 render reused.'
} else {
    if (Test-Path -LiteralPath $frameManifestPath) {
        [IO.File]::Delete($frameManifestPath)
    }
    $renderResult = [PolyCameraV7VideoRenderer]::Run($assemblyPath, $frameDirectory, $MotionFrames)
    Write-FrameManifest
    Assert-FrameManifest
    Write-Output "SolidWorks v7 render: $renderResult"
}

$ffmpeg = Get-Command -Name 'ffmpeg.exe' -ErrorAction SilentlyContinue
if ($null -eq $ffmpeg) {
    $wingetLink = Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Links\ffmpeg.exe'
    if (Test-Path -LiteralPath $wingetLink) {
        $ffmpegPath = $wingetLink
    } else {
        $packagePattern = Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Packages\Gyan.FFmpeg_*\ffmpeg-*\bin\ffmpeg.exe'
        $packageMatches = @(Resolve-Path -Path $packagePattern -ErrorAction SilentlyContinue)
        if ($packageMatches.Count -eq 0) {
            throw 'ffmpeg.exe is required for H.264 composition.'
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
    --assembly-report $assemblyReportPath `
    --ffmpeg $ffmpegPath
if (-not $?) {
    throw 'V7 video composition failed.'
}

if (-not $KeepRawFrames.IsPresent) {
    Remove-Item -LiteralPath $frameDirectory -Recurse -Force
}

Write-Output "Video: $OutputPath"
Write-Output "Poster: $posterPath"
Write-Output "Manifest: $manifestPath"
