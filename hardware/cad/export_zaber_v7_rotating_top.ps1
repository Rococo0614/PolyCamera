param(
    [string]$SourcePath = "hardware\cad\vendor\Zaber\X-RST120AK-DE50.SLDPRT",
    [string]$OutputPath = "cache\v7_l0_matrix\zaber_rotating_top_local.stl",
    [switch]$KeepSolidWorksOpen
)

$ErrorActionPreference = 'Stop'

$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$sourceFullPath = if ([IO.Path]::IsPathRooted($SourcePath)) {
    [IO.Path]::GetFullPath($SourcePath)
} else {
    [IO.Path]::GetFullPath((Join-Path $repoRoot $SourcePath))
}
$outputFullPath = if ([IO.Path]::IsPathRooted($OutputPath)) {
    [IO.Path]::GetFullPath($OutputPath)
} else {
    [IO.Path]::GetFullPath((Join-Path $repoRoot $OutputPath))
}
$solidWorksDirectory = 'C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\api\redist'
$sldworksInterop = Join-Path $solidWorksDirectory 'SolidWorks.Interop.sldworks.dll'
$swconstInterop = Join-Path $solidWorksDirectory 'SolidWorks.Interop.swconst.dll'

foreach ($path in @($sourceFullPath, $sldworksInterop, $swconstInterop)) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Required Zaber partition input is missing: $path"
    }
}
if ([IO.Path]::GetExtension($sourceFullPath).ToLowerInvariant() -ne '.sldprt') {
    throw 'SourcePath must use the .SLDPRT extension.'
}
if ([IO.Path]::GetExtension($outputFullPath).ToLowerInvariant() -ne '.stl') {
    throw 'OutputPath must use the .stl extension.'
}
$outputDirectory = Split-Path -Parent $outputFullPath
if (-not (Test-Path -LiteralPath $outputDirectory)) {
    [void](New-Item -ItemType Directory -Path $outputDirectory)
}

$typeDefinition = @'
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using SolidWorks.Interop.sldworks;
using SolidWorks.Interop.swconst;

public static class PolyCameraZaberRotatingTopExport
{
    private static readonly HashSet<string> RotatingBodyNames = new HashSet<string>(
        Enumerable.Range(1, 19).Select(
            index => "X-RST120AK-DE50.step-1/RST120_top_RST120.step-1-solid" + index),
        StringComparer.Ordinal);

    private static HashSet<int> ExistingProcessIds()
    {
        HashSet<int> ids = new HashSet<int>();
        foreach (Process process in Process.GetProcessesByName("SLDWORKS")) ids.Add(process.Id);
        return ids;
    }

    public static string Run(string sourcePath, string outputPath, bool keepOpen)
    {
        HashSet<int> processesBefore = ExistingProcessIds();
        Type applicationType = Type.GetTypeFromProgID("SldWorks.Application");
        if (applicationType == null)
            throw new InvalidOperationException("SolidWorks COM registration was not found.");

        SldWorks application = (SldWorks)Activator.CreateInstance(applicationType);
        int processId = application.GetProcessID();
        bool ownsApplication = !processesBefore.Contains(processId);
        bool previousVisible = application.Visible;
        bool previousCommandInProgress = application.CommandInProgress;
        int stlBinaryPreference = (int)swUserPreferenceToggle_e.swSTLBinaryFormat;
        int stlInfoPreference = (int)swUserPreferenceToggle_e.swSTLShowInfoOnSave;
        int stlSingleFilePreference = (int)swUserPreferenceToggle_e.swSTLComponentsIntoOneFile;
        int stlPreserveOriginPreference = (int)swUserPreferenceToggle_e.swSTLDontTranslateToPositive;
        int stlUnitsPreference = (int)swUserPreferenceIntegerValue_e.swExportStlUnits;
        int stlQualityPreference = (int)swUserPreferenceIntegerValue_e.swSTLQuality;
        bool previousStlBinary = application.GetUserPreferenceToggle(stlBinaryPreference);
        bool previousStlInfo = application.GetUserPreferenceToggle(stlInfoPreference);
        bool previousStlSingleFile = application.GetUserPreferenceToggle(stlSingleFilePreference);
        bool previousStlPreserveOrigin = application.GetUserPreferenceToggle(stlPreserveOriginPreference);
        int previousStlUnits = application.GetUserPreferenceIntegerValue(stlUnitsPreference);
        int previousStlQuality = application.GetUserPreferenceIntegerValue(stlQualityPreference);
        ModelDoc2 model = null;
        string stagingPartPath = Path.ChangeExtension(outputPath, ".staging.SLDPRT");

        try
        {
            object[] existingDocuments = (object[])application.GetDocuments();
            if (existingDocuments != null && existingDocuments.Length > 0)
                throw new InvalidOperationException(
                    "SolidWorks has open documents; close them before the Zaber partition export.");

            application.Visible = true;
            application.CommandInProgress = true;
            application.SetUserPreferenceToggle(stlBinaryPreference, true);
            application.SetUserPreferenceToggle(stlInfoPreference, false);
            application.SetUserPreferenceToggle(stlSingleFilePreference, true);
            application.SetUserPreferenceToggle(stlPreserveOriginPreference, true);
            application.SetUserPreferenceIntegerValue(stlUnitsPreference, (int)swLengthUnit_e.swMM);
            application.SetUserPreferenceIntegerValue(stlQualityPreference, (int)swSTLQuality_e.swSTLQuality_Fine);

            int openErrors = 0;
            int openWarnings = 0;
            model = application.OpenDoc6(
                sourcePath,
                (int)swDocumentTypes_e.swDocPART,
                (int)swOpenDocOptions_e.swOpenDocOptions_Silent |
                    (int)swOpenDocOptions_e.swOpenDocOptions_ReadOnly,
                "",
                ref openErrors,
                ref openWarnings);
            if (model == null || openErrors != 0 || openWarnings != 0)
                throw new InvalidOperationException(
                    "SolidWorks could not open the Zaber part. Error=" + openErrors +
                    ", warning=" + openWarnings);

            PartDoc part = (PartDoc)model;
            object[] bodies = (object[])part.GetBodies2((int)swBodyType_e.swSolidBody, false);
            if (bodies == null || bodies.Length != 45)
                throw new InvalidOperationException(
                    "Expected 45 Zaber solids, got " + (bodies == null ? 0 : bodies.Length));

            model.ClearSelection2(true);
            List<string> selectedNames = new List<string>();
            List<string> allNames = new List<string>();
            foreach (object entry in bodies)
            {
                Body2 body = (Body2)entry;
                allNames.Add(body.Name);
                if (RotatingBodyNames.Contains(body.Name))
                {
                    if (!body.Select2(selectedNames.Count > 0, null))
                        throw new InvalidOperationException("Could not select Zaber body " + body.Name);
                    selectedNames.Add(body.Name);
                }
            }
            selectedNames.Sort(StringComparer.Ordinal);
            if (selectedNames.Count != RotatingBodyNames.Count ||
                !selectedNames.SequenceEqual(RotatingBodyNames.OrderBy(name => name, StringComparer.Ordinal)))
                throw new InvalidOperationException(
                    "Zaber rotating-top body allowlist mismatch. Found bodies: " +
                    String.Join(" | ", allNames.OrderBy(name => name, StringComparer.Ordinal)));

            if (File.Exists(stagingPartPath)) File.Delete(stagingPartPath);
            int subsetErrors = 0;
            int subsetWarnings = 0;
            bool subsetSaved = part.SaveToFile3(
                stagingPartPath,
                (int)swSaveAsOptions_e.swSaveAsOptions_Silent,
                (int)swCutListTransferOptions_e.swCutListTransferOptions_None,
                false,
                "",
                out subsetErrors,
                out subsetWarnings);
            model.ClearSelection2(true);
            if (!subsetSaved || subsetErrors != 0 || subsetWarnings != 0 || !File.Exists(stagingPartPath))
                throw new InvalidOperationException(
                    "Zaber rotating-top subset save failed. Saved=" + subsetSaved +
                    ", error=" + subsetErrors + ", warning=" + subsetWarnings);

            application.CloseDoc(model.GetTitle());
            model = null;
            int stagingErrors = 0;
            int stagingWarnings = 0;
            model = application.OpenDoc6(
                stagingPartPath,
                (int)swDocumentTypes_e.swDocPART,
                (int)swOpenDocOptions_e.swOpenDocOptions_Silent |
                    (int)swOpenDocOptions_e.swOpenDocOptions_ReadOnly,
                "",
                ref stagingErrors,
                ref stagingWarnings);
            if (model == null || stagingErrors != 0 || stagingWarnings != 128)
                throw new InvalidOperationException(
                    "Could not reopen the Zaber rotating-top subset. Error=" + stagingErrors +
                    ", warning=" + stagingWarnings + "; expected the derived-part rebuild warning 128");
            part = (PartDoc)model;
            object[] stagingBodies = (object[])part.GetBodies2((int)swBodyType_e.swSolidBody, false);
            if (stagingBodies == null || stagingBodies.Length != 19)
                throw new InvalidOperationException("Zaber rotating-top staging part must contain 19 solids.");

            model.ForceRebuild3(false);
            if (File.Exists(outputPath)) File.Delete(outputPath);
            int saveErrors = 0;
            int saveWarnings = 0;
            bool saved = model.Extension.SaveAs(
                outputPath,
                (int)swSaveAsVersion_e.swSaveAsCurrentVersion,
                (int)swSaveAsOptions_e.swSaveAsOptions_Silent,
                null,
                ref saveErrors,
                ref saveWarnings);
            if (!saved || saveErrors != 0 || saveWarnings != 0 || !File.Exists(outputPath))
                throw new InvalidOperationException(
                    "Zaber rotating-top STL export failed. Saved=" + saved +
                    ", error=" + saveErrors + ", warning=" + saveWarnings);

            return "source=" + sourcePath + System.Environment.NewLine +
                "output=" + outputPath + System.Environment.NewLine +
                "bytes=" + new FileInfo(outputPath).Length + System.Environment.NewLine +
                "source_solid_bodies=45" + System.Environment.NewLine +
                "rotating_solid_bodies=19" + System.Environment.NewLine +
                "open_warnings=" + openWarnings + System.Environment.NewLine +
                "subset_save_warnings=" + subsetWarnings + System.Environment.NewLine +
                "staging_open_warnings=" + stagingWarnings + System.Environment.NewLine +
                "save_warnings=" + saveWarnings;
        }
        finally
        {
            if (model != null) try { application.CloseDoc(model.GetTitle()); } catch { }
            try { if (File.Exists(stagingPartPath)) File.Delete(stagingPartPath); } catch { }
            try { application.CommandInProgress = previousCommandInProgress; } catch { }
            try { application.Visible = previousVisible; } catch { }
            try { application.SetUserPreferenceToggle(stlBinaryPreference, previousStlBinary); } catch { }
            try { application.SetUserPreferenceToggle(stlInfoPreference, previousStlInfo); } catch { }
            try { application.SetUserPreferenceToggle(stlSingleFilePreference, previousStlSingleFile); } catch { }
            try { application.SetUserPreferenceToggle(stlPreserveOriginPreference, previousStlPreserveOrigin); } catch { }
            try { application.SetUserPreferenceIntegerValue(stlUnitsPreference, previousStlUnits); } catch { }
            try { application.SetUserPreferenceIntegerValue(stlQualityPreference, previousStlQuality); } catch { }
            if (ownsApplication && !keepOpen)
            {
                try { application.ExitApp(); } catch { }
                try { Process.GetProcessById(processId).WaitForExit(15000); } catch { }
            }
        }
    }
}
'@

[void][Reflection.Assembly]::LoadFrom($sldworksInterop)
[void][Reflection.Assembly]::LoadFrom($swconstInterop)
Add-Type -TypeDefinition $typeDefinition -Language CSharp -ReferencedAssemblies @(
    'System.dll',
    'System.Core.dll',
    $sldworksInterop,
    $swconstInterop
)

[PolyCameraZaberRotatingTopExport]::Run(
    $sourceFullPath,
    $outputFullPath,
    $KeepSolidWorksOpen.IsPresent
)
