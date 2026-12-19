param(
    [string]$SourcePath = "hardware\cad\polycamera_concept_v7_mode_a_assembly.step",
    [string]$OutputPath = "cache\polycamera_v7_tt00_context.stl",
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
        throw "Required GLB export input is missing: $path"
    }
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
using SolidWorks.Interop.sldworks;
using SolidWorks.Interop.swconst;

public static class PolyCameraV7SpeosContextExport
{
    private static HashSet<int> ExistingProcessIds()
    {
        HashSet<int> ids = new HashSet<int>();
        foreach (Process process in Process.GetProcessesByName("SLDWORKS"))
            ids.Add(process.Id);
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
        int interconnectPreference = (int)swUserPreferenceToggle_e.swMultiCAD_Enable3DInterconnect;
        int multibodyPreference = (int)swUserPreferenceToggle_e.swImportMultBodyAsPartData;
        int mappingPreference = (int)swUserPreferenceIntegerValue_e.swImportNeutralAssemblyStructureMapping;
        int stlBinaryPreference = (int)swUserPreferenceToggle_e.swSTLBinaryFormat;
        int stlInfoPreference = (int)swUserPreferenceToggle_e.swSTLShowInfoOnSave;
        int stlSingleFilePreference = (int)swUserPreferenceToggle_e.swSTLComponentsIntoOneFile;
        int stlPreserveOriginPreference = (int)swUserPreferenceToggle_e.swSTLDontTranslateToPositive;
        int stlUnitsPreference = (int)swUserPreferenceIntegerValue_e.swExportStlUnits;
        int stlQualityPreference = (int)swUserPreferenceIntegerValue_e.swSTLQuality;
        bool previousInterconnect = application.GetUserPreferenceToggle(interconnectPreference);
        bool previousMultibody = application.GetUserPreferenceToggle(multibodyPreference);
        int previousMapping = application.GetUserPreferenceIntegerValue(mappingPreference);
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
                    "SolidWorks has open documents; close them before the Speos-context export.");

            application.Visible = true;
            application.CommandInProgress = true;
            application.SetUserPreferenceToggle(interconnectPreference, false);
            application.SetUserPreferenceToggle(multibodyPreference, true);
            application.SetUserPreferenceIntegerValue(
                mappingPreference,
                (int)swImportNeutralAssemblyStructureMapping_e.swImportNeutralAssemblyStructureMapping_MultibodyPart);
            application.SetUserPreferenceToggle(stlBinaryPreference, true);
            application.SetUserPreferenceToggle(stlInfoPreference, false);
            application.SetUserPreferenceToggle(stlSingleFilePreference, true);
            application.SetUserPreferenceToggle(stlPreserveOriginPreference, true);
            application.SetUserPreferenceIntegerValue(stlUnitsPreference, (int)swLengthUnit_e.swMM);
            application.SetUserPreferenceIntegerValue(stlQualityPreference, (int)swSTLQuality_e.swSTLQuality_Fine);
            int loadErrors = 0;
            object importData = application.GetImportFileData(sourcePath);
            model = application.LoadFile4(sourcePath, "", importData, ref loadErrors);
            if (model == null || loadErrors != 0)
                throw new InvalidOperationException(
                    "SolidWorks could not import the authoritative v7 STEP. Error=" + loadErrors);
            if (model.GetType() != (int)swDocumentTypes_e.swDocPART)
                throw new InvalidOperationException(
                    "Authoritative v7 STEP did not import as a multibody part.");

            PartDoc part = (PartDoc)model;
            object[] solidBodies = (object[])part.GetBodies2((int)swBodyType_e.swSolidBody, false);
            object[] visibleSolidBodies = (object[])part.GetBodies2((int)swBodyType_e.swSolidBody, true);
            int solidBodyCount = solidBodies == null ? 0 : solidBodies.Length;
            int visibleSolidBodyCount = visibleSolidBodies == null ? 0 : visibleSolidBodies.Length;
            if (solidBodyCount != 354 || visibleSolidBodyCount != 354)
                throw new InvalidOperationException(
                    "Expected 354 visible solid bodies before GLB export. Total=" + solidBodyCount +
                    ", visible=" + visibleSolidBodyCount);

            if (File.Exists(stagingPartPath)) File.Delete(stagingPartPath);
            int nativeSaveErrors = 0;
            int nativeSaveWarnings = 0;
            bool nativeSaved = model.Extension.SaveAs(
                stagingPartPath,
                (int)swSaveAsVersion_e.swSaveAsCurrentVersion,
                (int)swSaveAsOptions_e.swSaveAsOptions_Silent,
                null,
                ref nativeSaveErrors,
                ref nativeSaveWarnings);
            if (!nativeSaved || nativeSaveErrors != 0 || nativeSaveWarnings != 0 || !File.Exists(stagingPartPath))
                throw new InvalidOperationException(
                    "SolidWorks native staging save failed. Saved=" + nativeSaved +
                    ", error=" + nativeSaveErrors + ", warning=" + nativeSaveWarnings);

            application.CloseDoc(model.GetTitle());
            model = null;
            int nativeOpenErrors = 0;
            int nativeOpenWarnings = 0;
            model = application.OpenDoc6(
                stagingPartPath,
                (int)swDocumentTypes_e.swDocPART,
                (int)swOpenDocOptions_e.swOpenDocOptions_Silent |
                    (int)swOpenDocOptions_e.swOpenDocOptions_ReadOnly,
                "",
                ref nativeOpenErrors,
                ref nativeOpenWarnings);
            if (model == null || nativeOpenErrors != 0 || nativeOpenWarnings != 0)
                throw new InvalidOperationException(
                    "SolidWorks could not reopen the native staging part. Error=" + nativeOpenErrors +
                    ", warning=" + nativeOpenWarnings);
            part = (PartDoc)model;
            solidBodies = (object[])part.GetBodies2((int)swBodyType_e.swSolidBody, false);
            visibleSolidBodies = (object[])part.GetBodies2((int)swBodyType_e.swSolidBody, true);
            solidBodyCount = solidBodies == null ? 0 : solidBodies.Length;
            visibleSolidBodyCount = visibleSolidBodies == null ? 0 : visibleSolidBodies.Length;
            if (solidBodyCount != 354 || visibleSolidBodyCount != 354)
                throw new InvalidOperationException(
                    "Native staging part lost solid bodies. Total=" + solidBodyCount +
                    ", visible=" + visibleSolidBodyCount);

            model.ForceRebuild3(false);
            model.ShowNamedView2("*Isometric", (int)swStandardViews_e.swIsometricView);
            model.ViewZoomtofit2();
            model.GraphicsRedraw2();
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
            if (!saved || saveErrors != 0 || !File.Exists(outputPath))
                throw new InvalidOperationException(
                    "SolidWorks GLB export failed. Saved=" + saved +
                    ", error=" + saveErrors + ", warning=" + saveWarnings);

            return "source=" + sourcePath + System.Environment.NewLine +
                "output=" + outputPath + System.Environment.NewLine +
                "bytes=" + new FileInfo(outputPath).Length + System.Environment.NewLine +
                "load_errors=" + loadErrors + System.Environment.NewLine +
                "document_type=" + model.GetType() + System.Environment.NewLine +
                "solid_bodies=" + solidBodyCount + System.Environment.NewLine +
                "visible_solid_bodies=" + visibleSolidBodyCount + System.Environment.NewLine +
                "native_save_warnings=" + nativeSaveWarnings + System.Environment.NewLine +
                "native_open_warnings=" + nativeOpenWarnings + System.Environment.NewLine +
                "save_warnings=" + saveWarnings;
        }
        finally
        {
            if (model != null)
            {
                try { application.CloseDoc(model.GetTitle()); } catch { }
            }
            try { if (File.Exists(stagingPartPath)) File.Delete(stagingPartPath); } catch { }
            try { application.CommandInProgress = previousCommandInProgress; } catch { }
            try { application.Visible = previousVisible; } catch { }
            try { application.SetUserPreferenceToggle(interconnectPreference, previousInterconnect); } catch { }
            try { application.SetUserPreferenceToggle(multibodyPreference, previousMultibody); } catch { }
            try { application.SetUserPreferenceIntegerValue(mappingPreference, previousMapping); } catch { }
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

[PolyCameraV7SpeosContextExport]::Run(
    $sourceFullPath,
    $outputFullPath,
    $KeepSolidWorksOpen.IsPresent
)
