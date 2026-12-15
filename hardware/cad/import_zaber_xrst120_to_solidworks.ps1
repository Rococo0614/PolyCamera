param(
    [switch]$KeepSolidWorksOpen
)

$ErrorActionPreference = 'Stop'

$cadDirectory = Split-Path -Parent $MyInvocation.MyCommand.Path
$manifestPath = Join-Path $cadDirectory 'polycamera_concept_v7_manifest.json'
$stepPath = Join-Path $cadDirectory 'vendor\Zaber\X-RST120AK-DE50.step'
$partPath = Join-Path $cadDirectory 'vendor\Zaber\X-RST120AK-DE50.SLDPRT'
$solidWorksDirectory = 'C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\api\redist'
$sldworksInterop = Join-Path $solidWorksDirectory 'SolidWorks.Interop.sldworks.dll'
$swconstInterop = Join-Path $solidWorksDirectory 'SolidWorks.Interop.swconst.dll'

foreach ($path in @($manifestPath, $sldworksInterop, $swconstInterop)) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Required Zaber import input is missing: $path"
    }
}

$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
$expectedStepPath = [IO.Path]::GetFullPath((Join-Path $cadDirectory ([string]$manifest.vendor_stage.source_step)))
if ($expectedStepPath -ne [IO.Path]::GetFullPath($stepPath)) {
    throw 'The v7 manifest points to an unexpected Zaber STEP path.'
}
$expectedStepHash = ([string]$manifest.vendor_stage.source_step_sha256).ToLowerInvariant()
if (-not (Test-Path -LiteralPath $stepPath)) {
    $vendorDirectory = Split-Path -Parent $stepPath
    if (-not (Test-Path -LiteralPath $vendorDirectory)) {
        [void](New-Item -ItemType Directory -Path $vendorDirectory)
    }
    $downloadPath = "$stepPath.download"
    try {
        Invoke-WebRequest `
            -UseBasicParsing `
            -Uri ([string]$manifest.vendor_stage.source_step_url) `
            -OutFile $downloadPath
        $downloadHash = (Get-FileHash -LiteralPath $downloadPath -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($downloadHash -ne $expectedStepHash) {
            throw "Downloaded Zaber STEP hash mismatch: $downloadHash"
        }
        [IO.File]::Move($downloadPath, $stepPath)
    } finally {
        if (Test-Path -LiteralPath $downloadPath) {
            [IO.File]::Delete($downloadPath)
        }
    }
}
$actualStepHash = (Get-FileHash -LiteralPath $stepPath -Algorithm SHA256).Hash.ToLowerInvariant()
if ($actualStepHash -ne $expectedStepHash) {
    throw "Official Zaber STEP hash mismatch: $actualStepHash"
}

[void][Reflection.Assembly]::LoadFrom($sldworksInterop)
[void][Reflection.Assembly]::LoadFrom($swconstInterop)

$source = @'
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using SolidWorks.Interop.sldworks;
using SolidWorks.Interop.swconst;

public static class ZaberXrst120Importer
{
    private static HashSet<int> ExistingProcessIds()
    {
        HashSet<int> ids = new HashSet<int>();
        foreach (Process process in Process.GetProcessesByName("SLDWORKS"))
        {
            ids.Add(process.Id);
        }
        return ids;
    }

    public static string Run(string stepPath, string partPath, bool keepOpen)
    {
        HashSet<int> processesBefore = ExistingProcessIds();
        Type applicationType = Type.GetTypeFromProgID("SldWorks.Application");
        if (applicationType == null)
        {
            throw new InvalidOperationException("SolidWorks COM registration was not found.");
        }
        SldWorks application = (SldWorks)Activator.CreateInstance(applicationType);
        int processId = application.GetProcessID();
        bool ownsApplication = !processesBefore.Contains(processId);
        bool previousCommandInProgress = application.CommandInProgress;
        bool previousVisible = application.Visible;
        int saveAssemblyPreference = (int)swUserPreferenceIntegerValue_e.swSaveAssemblyAsPartOptions;
        int previousSaveAssemblyPreference = application.GetUserPreferenceIntegerValue(saveAssemblyPreference);
        ModelDoc2 model = null;
        bool completed = false;

        try
        {
            object[] existingDocuments = (object[])application.GetDocuments();
            if (!ownsApplication && existingDocuments != null && existingDocuments.Length > 0)
            {
                throw new InvalidOperationException(
                    "SolidWorks automation resolved to an existing session with open documents. Close them before importing vendor CAD.");
            }

            application.Visible = keepOpen;
            application.CommandInProgress = true;
            application.SetUserPreferenceIntegerValue(
                saveAssemblyPreference,
                (int)swSaveAsmAsPartOptions_e.swSaveAsmAsPart_AllComponents);
            int loadErrors = 0;
            object importData = application.GetImportFileData(stepPath);
            model = application.LoadFile4(stepPath, "", importData, ref loadErrors);
            if (model == null || loadErrors != 0)
            {
                throw new InvalidOperationException("SolidWorks could not import the Zaber STEP. Error=" + loadErrors);
            }

            int saveErrors = 0;
            int saveWarnings = 0;
            bool saved = model.Extension.SaveAs(
                partPath,
                (int)swSaveAsVersion_e.swSaveAsCurrentVersion,
                (int)swSaveAsOptions_e.swSaveAsOptions_Silent,
                null,
                ref saveErrors,
                ref saveWarnings);
            if (!saved || saveErrors != 0 || !File.Exists(partPath))
            {
                throw new InvalidOperationException(
                    "SolidWorks could not save the imported Zaber part. Error=" + saveErrors + ", warnings=" + saveWarnings);
            }

            string sourceTitle = model.GetTitle();
            application.CloseDoc(sourceTitle);
            model = null;

            int verifyErrors = 0;
            int verifyWarnings = 0;
            model = application.OpenDoc6(
                partPath,
                (int)swDocumentTypes_e.swDocPART,
                (int)swOpenDocOptions_e.swOpenDocOptions_Silent,
                "",
                ref verifyErrors,
                ref verifyWarnings);
            if (model == null || verifyErrors != 0)
            {
                throw new InvalidOperationException(
                    "SolidWorks could not reopen the converted Zaber part. Error=" + verifyErrors);
            }
            PartDoc part = (PartDoc)model;
            object[] bodies = (object[])part.GetBodies2((int)swBodyType_e.swSolidBody, false);
            if (bodies == null || bodies.Length == 0)
            {
                throw new InvalidOperationException("The converted Zaber part contains no solid bodies.");
            }
            double[] bounds = new double[]
            {
                double.PositiveInfinity, double.PositiveInfinity, double.PositiveInfinity,
                double.NegativeInfinity, double.NegativeInfinity, double.NegativeInfinity
            };
            foreach (object entry in bodies)
            {
                double[] box = (double[])((Body2)entry).GetBodyBox();
                for (int axis = 0; axis < 3; axis++)
                {
                    bounds[axis] = Math.Min(bounds[axis], box[axis]);
                    bounds[axis + 3] = Math.Max(bounds[axis + 3], box[axis + 3]);
                }
            }

            completed = true;
            return String.Format(
                System.Globalization.CultureInfo.InvariantCulture,
                "process_id={0}; owned={1}; bodies={2}; bounds_mm=[{3:F3},{4:F3},{5:F3},{6:F3},{7:F3},{8:F3}]; save_warnings={9}",
                processId,
                ownsApplication,
                bodies.Length,
                bounds[0] * 1000.0,
                bounds[1] * 1000.0,
                bounds[2] * 1000.0,
                bounds[3] * 1000.0,
                bounds[4] * 1000.0,
                bounds[5] * 1000.0,
                saveWarnings);
        }
        finally
        {
            application.SetUserPreferenceIntegerValue(saveAssemblyPreference, previousSaveAssemblyPreference);
            if (model != null && (!keepOpen || !completed))
            {
                try { application.CloseDoc(model.GetTitle()); } catch { }
            }
            if (ownsApplication && (!keepOpen || !completed))
            {
                try { application.ExitApp(); } catch { }
            }
            else if (!ownsApplication)
            {
                application.CommandInProgress = previousCommandInProgress;
                application.Visible = previousVisible;
            }
        }
    }
}
'@

if (-not ('ZaberXrst120Importer' -as [type])) {
    Add-Type -TypeDefinition $source -ReferencedAssemblies @(
        'System.dll',
        'System.Core.dll',
        $sldworksInterop,
        $swconstInterop
    )
}

[ZaberXrst120Importer]::Run($stepPath, $partPath, $KeepSolidWorksOpen.IsPresent)
