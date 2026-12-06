param(
    [ValidatePattern('^[A-Za-z0-9_-]+$')]
    [string]$DesignId = 'polycamera_concept_v4',
    [int]$ExpectedSolidBodyCount = 203,
    [double[]]$ExpectedBoundsMm = @(),
    [double]$BoundsToleranceMm = 0.25
)

$ErrorActionPreference = 'Stop'

$cadDirectory = Split-Path -Parent $MyInvocation.MyCommand.Path
$stepPath = Join-Path $cadDirectory "${DesignId}_assembly.step"
$reportPath = Join-Path $cadDirectory "${DesignId}_step_verification.json"
$configPath = Join-Path $cadDirectory "$DesignId.json"
$structurePath = Join-Path $cadDirectory "$DesignId.SLDPRT"
$assemblyPath = Join-Path $cadDirectory "${DesignId}_assembly.SLDASM"
$assemblyReportPath = Join-Path $cadDirectory "${DesignId}_assembly_report.json"
$generationReportPath = Join-Path $cadDirectory "${DesignId}_generation_report.json"
$generatorPath = Join-Path $cadDirectory 'generate_polycamera_concept_v1.py'
$importerPath = Join-Path $cadDirectory 'import_polycamera_concept_v1_to_solidworks.ps1'
$assemblerPath = Join-Path $cadDirectory 'assemble_polycamera_concept.ps1'
$solidWorksDirectory = 'C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\api\redist'
$sldworksInterop = Join-Path $solidWorksDirectory 'SolidWorks.Interop.sldworks.dll'
$swconstInterop = Join-Path $solidWorksDirectory 'SolidWorks.Interop.swconst.dll'

$pendingReport = "{`n  `"source`": `"${DesignId}_assembly.step`",`n  `"status`": `"verification_not_completed`",`n  `"passed`": false`n}`n"
[IO.File]::WriteAllText($reportPath, $pendingReport, [Text.UTF8Encoding]::new($false))

foreach ($path in @(
    $stepPath,
    $configPath,
    $structurePath,
    $assemblyPath,
    $assemblyReportPath,
    $generatorPath,
    $importerPath,
    $assemblerPath,
    $sldworksInterop,
    $swconstInterop
)) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Required file is missing: $path"
    }
}

$config = Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json
$assemblyReport = Get-Content -LiteralPath $assemblyReportPath -Raw | ConvertFrom-Json
if ($assemblyReport.design_id -ne $DesignId -or
    $assemblyReport.status -ne 'complete' -or
    [int]$assemblyReport.interference_count -ne 0 -or
    -not $assemblyReport.assembly_saved -or
    -not $assemblyReport.step_saved) {
    throw "Assembly report is not complete and successful for $DesignId."
}

$assemblyInputs = @(
    $configPath,
    $structurePath,
    $generatorPath,
    $importerPath,
    $assemblerPath,
    ([IO.Path]::GetFullPath((Join-Path $cadDirectory ([string]$config.vendor_camera_part)))),
    ([IO.Path]::GetFullPath((Join-Path $cadDirectory ([string]$config.vendor_ring_part)))),
    ([IO.Path]::GetFullPath((Join-Path $cadDirectory ([string]$config.vendor_spot_head_part)))),
    ([IO.Path]::GetFullPath((Join-Path $cadDirectory ([string]$config.vendor_spot_controller_part))))
)
if ($config.generation_report_enabled) {
    if (-not (Test-Path -LiteralPath $generationReportPath)) {
        throw "Generation report is missing: $generationReportPath"
    }
    $generationReport = Get-Content -LiteralPath $generationReportPath -Raw | ConvertFrom-Json
    if ($generationReport.design_id -ne $DesignId -or $generationReport.status -ne 'complete') {
        throw "Generation report is not complete for $DesignId."
    }
    $assemblyInputs += $generationReportPath
}

foreach ($path in $assemblyInputs) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Assembly input is missing: $path"
    }
    if ((Get-Item -LiteralPath $stepPath).LastWriteTimeUtc -lt
        (Get-Item -LiteralPath $path).LastWriteTimeUtc) {
        throw "Assembly STEP is older than an input for ${DesignId}: $path"
    }
}
if ((Get-Item -LiteralPath $stepPath).LastWriteTimeUtc -lt
    (Get-Item -LiteralPath $assemblyPath).LastWriteTimeUtc) {
    throw "Assembly STEP is older than the SLDASM for $DesignId."
}
if ((Get-Item -LiteralPath $assemblyReportPath).LastWriteTimeUtc -lt
    (Get-Item -LiteralPath $stepPath).LastWriteTimeUtc) {
    throw "Assembly report is older than the STEP for $DesignId."
}

[void][Reflection.Assembly]::LoadFrom($sldworksInterop)
[void][Reflection.Assembly]::LoadFrom($swconstInterop)

$source = @'
using System;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using SolidWorks.Interop.sldworks;
using SolidWorks.Interop.swconst;

public static class PolyCameraStepVerification
{
    private static string Number(double value)
    {
        return value.ToString("0.######", CultureInfo.InvariantCulture);
    }

    public static string Run(
        string designId,
        string stepPath,
        string reportPath,
        int expectedBodyCount,
        double[] expectedBoundsMm,
        double boundsToleranceMm)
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

        int interconnectPreference = (int)swUserPreferenceToggle_e.swMultiCAD_Enable3DInterconnect;
        int multibodyPreference = (int)swUserPreferenceToggle_e.swImportMultBodyAsPartData;
        int mappingPreference = (int)swUserPreferenceIntegerValue_e.swImportNeutralAssemblyStructureMapping;
        bool previousInterconnect = application.GetUserPreferenceToggle(interconnectPreference);
        bool previousMultibody = application.GetUserPreferenceToggle(multibodyPreference);
        int previousMapping = application.GetUserPreferenceIntegerValue(mappingPreference);
        bool previousCommandInProgress = application.CommandInProgress;

        ModelDoc2 model = null;
        int loadErrors = 0;
        int bodyCount = 0;
        double[] bounds = new double[]
        {
            double.PositiveInfinity,
            double.PositiveInfinity,
            double.PositiveInfinity,
            double.NegativeInfinity,
            double.NegativeInfinity,
            double.NegativeInfinity
        };

        try
        {
            ModelDoc2 existingModel = (ModelDoc2)application.GetOpenDocumentByName(stepPath);
            if (existingModel != null)
            {
                throw new InvalidOperationException(
                    "The STEP under test is already open in SolidWorks; close it before verification: " + stepPath);
            }
            application.SetUserPreferenceToggle(interconnectPreference, false);
            application.SetUserPreferenceToggle(multibodyPreference, true);
            application.SetUserPreferenceIntegerValue(
                mappingPreference,
                (int)swImportNeutralAssemblyStructureMapping_e.swImportNeutralAssemblyStructureMapping_MultibodyPart);
            application.CommandInProgress = true;

            object importData = application.GetImportFileData(stepPath);
            model = application.LoadFile4(stepPath, "", importData, ref loadErrors);
            if (model == null)
            {
                throw new InvalidOperationException(
                    "SolidWorks could not re-import the assembly STEP for " + designId + ". Error code: " + loadErrors);
            }
            if (model.GetType() != (int)swDocumentTypes_e.swDocPART)
            {
                throw new InvalidOperationException(
                    "The verification import did not produce a multibody part. Document type: " + model.GetType());
            }

            PartDoc part = (PartDoc)model;
            object[] bodies = (object[])part.GetBodies2((int)swBodyType_e.swSolidBody, false);
            bodyCount = bodies == null ? 0 : bodies.Length;
            if (bodies != null)
            {
                foreach (object item in bodies)
                {
                    Body2 body = (Body2)item;
                    double[] bodyBounds = (double[])body.GetBodyBox();
                    for (int axis = 0; axis < 3; axis++)
                    {
                        bounds[axis] = Math.Min(bounds[axis], bodyBounds[axis]);
                        bounds[axis + 3] = Math.Max(bounds[axis + 3], bodyBounds[axis + 3]);
                    }
                }
            }

            bool boundsExpected = expectedBoundsMm != null && expectedBoundsMm.Length == 6;
            double maximumBoundsErrorMm = 0.0;
            if (boundsExpected)
            {
                for (int index = 0; index < bounds.Length; index++)
                {
                    maximumBoundsErrorMm = Math.Max(
                        maximumBoundsErrorMm,
                        Math.Abs(bounds[index] * 1000.0 - expectedBoundsMm[index]));
                }
            }
            bool passed = loadErrors == 0 && bodyCount == expectedBodyCount &&
                (!boundsExpected || maximumBoundsErrorMm <= boundsToleranceMm);
            StringBuilder report = new StringBuilder();
            report.AppendLine("{");
            report.AppendLine("  \"source\": \"" + designId + "_assembly.step\",");
            report.AppendLine("  \"status\": \"complete\",");
            report.AppendLine("  \"units\": \"mm\",");
            report.AppendLine("  \"load_errors\": " + loadErrors + ",");
            report.AppendLine("  \"solid_body_count\": " + bodyCount + ",");
            report.AppendLine("  \"expected_solid_body_count\": " + expectedBodyCount + ",");
            report.Append("  \"bounds_mm\": [");
            for (int index = 0; index < bounds.Length; index++)
            {
                if (index > 0)
                {
                    report.Append(", ");
                }
                report.Append(Number(bounds[index] * 1000.0));
            }
            report.AppendLine("],");
            report.Append("  \"expected_bounds_mm\": ");
            if (boundsExpected)
            {
                report.Append('[');
                for (int index = 0; index < expectedBoundsMm.Length; index++)
                {
                    if (index > 0)
                    {
                        report.Append(", ");
                    }
                    report.Append(Number(expectedBoundsMm[index]));
                }
                report.AppendLine("],");
            }
            else
            {
                report.AppendLine("null,");
            }
            report.AppendLine("  \"maximum_bounds_error_mm\": " + Number(maximumBoundsErrorMm) + ",");
            report.AppendLine("  \"bounds_tolerance_mm\": " + Number(boundsToleranceMm) + ",");
            report.AppendLine("  \"passed\": " + (passed ? "true" : "false"));
            report.AppendLine("}");
            File.WriteAllText(reportPath, report.ToString(), new UTF8Encoding(false));

            if (!passed)
            {
                throw new InvalidOperationException(
                    "STEP verification failed for " + designId + ": loadErrors=" + loadErrors +
                    ", expectedBodies=" + expectedBodyCount + ", actualBodies=" + bodyCount +
                    ", maximumBoundsErrorMm=" + Number(maximumBoundsErrorMm) + ".");
            }
        }
        finally
        {
            try
            {
                application.SetUserPreferenceToggle(interconnectPreference, previousInterconnect);
                application.SetUserPreferenceToggle(multibodyPreference, previousMultibody);
                application.SetUserPreferenceIntegerValue(mappingPreference, previousMapping);
                application.CommandInProgress = previousCommandInProgress;
            }
            finally
            {
                try
                {
                    if (model != null)
                    {
                        application.CloseDoc(model.GetTitle());
                    }
                }
                finally
                {
                    if (startedApplication)
                    {
                        application.ExitApp();
                    }
                }
            }
        }

        return String.Format(
            CultureInfo.InvariantCulture,
            "loadErrors={0}; solidBodies={1}; passed=True; report={2}",
            loadErrors,
            bodyCount,
            reportPath);
    }
}
'@

if (-not ('PolyCameraStepVerification' -as [type])) {
    Add-Type -TypeDefinition $source -ReferencedAssemblies @(
        'System.dll',
        $sldworksInterop,
        $swconstInterop
    )
}

[PolyCameraStepVerification]::Run(
    $DesignId,
    $stepPath,
    $reportPath,
    $ExpectedSolidBodyCount,
    $ExpectedBoundsMm,
    $BoundsToleranceMm
)
