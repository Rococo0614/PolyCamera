param(
    [ValidatePattern('^[A-Za-z0-9_-]+$')]
    [string]$DesignId = 'polycamera_concept_v1',
    [switch]$KeepSolidWorksOpen
)

$ErrorActionPreference = 'Stop'

$cadDirectory = Split-Path -Parent $MyInvocation.MyCommand.Path
$stlPath = Join-Path $cadDirectory "$DesignId.stl"
$partPath = Join-Path $cadDirectory "$DesignId.SLDPRT"
$stepPath = Join-Path $cadDirectory "$DesignId.step"
$configPath = Join-Path $cadDirectory "$DesignId.json"
$generationReportPath = Join-Path $cadDirectory "${DesignId}_generation_report.json"
$generatorPath = Join-Path $cadDirectory 'generate_polycamera_concept_v1.py'
$solidWorksDirectory = 'C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\api\redist'
$sldworksInterop = Join-Path $solidWorksDirectory 'SolidWorks.Interop.sldworks.dll'
$swconstInterop = Join-Path $solidWorksDirectory 'SolidWorks.Interop.swconst.dll'

foreach ($path in @($stlPath, $generatorPath, $sldworksInterop, $swconstInterop)) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Required file is missing: $path"
    }
}

if (Test-Path -LiteralPath $configPath) {
    $config = Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json
    if ((Get-Item -LiteralPath $stlPath).LastWriteTimeUtc -lt
        (Get-Item -LiteralPath $configPath).LastWriteTimeUtc) {
        throw "STL is older than its configuration for $DesignId; regenerate before importing."
    }
    if ((Get-Item -LiteralPath $stlPath).LastWriteTimeUtc -lt
        (Get-Item -LiteralPath $generatorPath).LastWriteTimeUtc) {
        throw "STL is older than the generator for $DesignId; regenerate before importing."
    }
    if ($config.generation_report_enabled) {
        if (-not (Test-Path -LiteralPath $generationReportPath)) {
            throw "Generation report is missing: $generationReportPath"
        }
        $generationReport = Get-Content -LiteralPath $generationReportPath -Raw | ConvertFrom-Json
        if ($generationReport.design_id -ne $DesignId -or $generationReport.status -ne 'complete') {
            throw "Generation report is not complete for $DesignId."
        }
        if ((Get-Item -LiteralPath $generationReportPath).LastWriteTimeUtc -lt
            (Get-Item -LiteralPath $stlPath).LastWriteTimeUtc) {
            throw "Generation report is older than the STL for $DesignId; regenerate before importing."
        }
        if ((Get-Item -LiteralPath $generationReportPath).LastWriteTimeUtc -lt
            (Get-Item -LiteralPath $configPath).LastWriteTimeUtc) {
            throw "Generation report is older than its configuration for $DesignId; regenerate before importing."
        }
        if ((Get-Item -LiteralPath $generationReportPath).LastWriteTimeUtc -lt
            (Get-Item -LiteralPath $generatorPath).LastWriteTimeUtc) {
            throw "Generation report is older than the generator for $DesignId; regenerate before importing."
        }
    }
}

[void][Reflection.Assembly]::LoadFrom($sldworksInterop)
[void][Reflection.Assembly]::LoadFrom($swconstInterop)

$source = @'
using System;
using System.Runtime.InteropServices;
using SolidWorks.Interop.sldworks;
using SolidWorks.Interop.swconst;

public static class PolyCameraSolidWorksImport
{
    public static string Run(string stlPath, string partPath, string stepPath, bool keepOpen)
    {
        SldWorks application;
        bool startedApplication = false;
        try
        {
            application = (SldWorks)Marshal.GetActiveObject("SldWorks.Application");
        }
        catch
        {
            Type applicationType = Type.GetTypeFromProgID("SldWorks.Application");
            application = (SldWorks)Activator.CreateInstance(applicationType);
            startedApplication = true;
        }

        int unitsPreference = (int)swUserPreferenceIntegerValue_e.swImportStlVrmlUnits;
        int modelTypePreference = (int)swUserPreferenceIntegerValue_e.swImportStlVrmlModelType;
        int meshPreference = (int)swUserPreferenceToggle_e.swVrmlStlImportAsPSMesh;
        int previousUnits = 0;
        int previousModelType = 0;
        bool previousMesh = false;
        bool preferencesCaptured = false;
        ModelDoc2 model = null;
        bool completed = false;

        try
        {
            previousUnits = application.GetUserPreferenceIntegerValue(unitsPreference);
            previousModelType = application.GetUserPreferenceIntegerValue(modelTypePreference);
            previousMesh = application.GetUserPreferenceToggle(meshPreference);
            preferencesCaptured = true;

            ModelDoc2 existingModel = (ModelDoc2)application.GetOpenDocumentByName(stlPath);
            if (existingModel != null)
            {
                throw new InvalidOperationException(
                    "The source STL is already open in SolidWorks; close it before running the importer: " + stlPath);
            }

            if (startedApplication)
            {
                application.Visible = keepOpen;
            }
            application.SetUserPreferenceIntegerValue(unitsPreference, (int)swLengthUnit_e.swMM);
            application.SetUserPreferenceIntegerValue(
                modelTypePreference,
                (int)swImportStlVrmlModelType_e.swImportStlVrmlModelType_Solid);
            application.SetUserPreferenceToggle(meshPreference, false);

            int loadErrors = 0;
            object importData = application.GetImportFileData(stlPath);
            model = application.LoadFile4(stlPath, "", importData, ref loadErrors);
            if (model == null || loadErrors != 0)
            {
                throw new InvalidOperationException(
                    "SolidWorks could not import the concept STL as a solid. Error code: " + loadErrors);
            }

            model.ShowNamedView2("*Isometric", (int)swStandardViews_e.swIsometricView);
            model.ViewZoomtofit2();
            model.GraphicsRedraw2();

            PartDoc part = (PartDoc)model;
            object[] bodies = (object[])part.GetBodies2((int)swBodyType_e.swSolidBody, false);
            int solidBodyCount = bodies == null ? 0 : bodies.Length;
            if (solidBodyCount == 0)
            {
                throw new InvalidOperationException("The STL import did not produce any solid bodies.");
            }

            double minX = double.PositiveInfinity;
            double minY = double.PositiveInfinity;
            double minZ = double.PositiveInfinity;
            double maxX = double.NegativeInfinity;
            double maxY = double.NegativeInfinity;
            double maxZ = double.NegativeInfinity;
            foreach (object item in bodies)
            {
                Body2 body = (Body2)item;
                double[] bounds = (double[])body.GetBodyBox();
                minX = Math.Min(minX, bounds[0]);
                minY = Math.Min(minY, bounds[1]);
                minZ = Math.Min(minZ, bounds[2]);
                maxX = Math.Max(maxX, bounds[3]);
                maxY = Math.Max(maxY, bounds[4]);
                maxZ = Math.Max(maxZ, bounds[5]);
            }
            string bodyBoundsMm = string.Format(
                "[{0:F1},{1:F1},{2:F1}]..[{3:F1},{4:F1},{5:F1}]",
                minX * 1000.0,
                minY * 1000.0,
                minZ * 1000.0,
                maxX * 1000.0,
                maxY * 1000.0,
                maxZ * 1000.0);

            int partErrors = 0;
            int partWarnings = 0;
            bool partSaved = model.Extension.SaveAs(
                partPath,
                (int)swSaveAsVersion_e.swSaveAsCurrentVersion,
                (int)swSaveAsOptions_e.swSaveAsOptions_Silent,
                null,
                ref partErrors,
                ref partWarnings);
            if (!partSaved || partErrors != 0)
            {
                throw new InvalidOperationException(
                    "SolidWorks could not save the imported part. Error code: " + partErrors);
            }

            int stepErrors = 0;
            int stepWarnings = 0;
            bool stepSaved = model.Extension.SaveAs(
                stepPath,
                (int)swSaveAsVersion_e.swSaveAsCurrentVersion,
                (int)swSaveAsOptions_e.swSaveAsOptions_Silent,
                null,
                ref stepErrors,
                ref stepWarnings);
            if (!stepSaved || stepErrors != 0)
            {
                throw new InvalidOperationException(
                    "SolidWorks could not save the imported STEP. Error code: " + stepErrors);
            }

            completed = true;
            return string.Format(
                "mode=solid; loadErrors={0}; solidBodies={1}; boundsMm={2}; partSaved={3}; partErrors={4}; partWarnings={5}; stepSaved={6}; stepErrors={7}; stepWarnings={8}",
                loadErrors,
                solidBodyCount,
                bodyBoundsMm,
                partSaved,
                partErrors,
                partWarnings,
                stepSaved,
                stepErrors,
                stepWarnings);
        }
        finally
        {
            if (preferencesCaptured)
            {
                application.SetUserPreferenceIntegerValue(unitsPreference, previousUnits);
                application.SetUserPreferenceIntegerValue(modelTypePreference, previousModelType);
                application.SetUserPreferenceToggle(meshPreference, previousMesh);
            }
            if (model != null && (!keepOpen || !completed))
            {
                application.CloseDoc(model.GetTitle());
            }
            if (startedApplication && (!keepOpen || !completed))
            {
                application.ExitApp();
            }
        }
    }
}
'@

if (-not ('PolyCameraSolidWorksImport' -as [type])) {
    Add-Type -TypeDefinition $source -ReferencedAssemblies @('System.dll', $sldworksInterop, $swconstInterop)
}

[PolyCameraSolidWorksImport]::Run($stlPath, $partPath, $stepPath, $KeepSolidWorksOpen.IsPresent)
