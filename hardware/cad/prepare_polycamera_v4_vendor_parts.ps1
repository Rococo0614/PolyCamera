param(
    [switch]$KeepSolidWorksOpen
)

$ErrorActionPreference = 'Stop'

$cadDirectory = Split-Path -Parent $MyInvocation.MyCommand.Path
$factoryDirectory = [IO.Path]::GetFullPath((Join-Path $cadDirectory '..\drawings\FactoryData\Extracted'))
$vendorDirectory = Join-Path $cadDirectory 'vendor'
$reportPath = Join-Path $cadDirectory 'polycamera_concept_v4_vendor_report.json'
$solidWorksDirectory = 'C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\api\redist'
$sldworksInterop = Join-Path $solidWorksDirectory 'SolidWorks.Interop.sldworks.dll'
$swconstInterop = Join-Path $solidWorksDirectory 'SolidWorks.Interop.swconst.dll'

$sourcePaths = @(
    (Join-Path $factoryDirectory 'Camera\PHX24_C_RJ45\PHX24_C_RJ45_CUBE_613-563-B.STEP'),
    (Join-Path $factoryDirectory 'RingLight\LDR2-90SW2.stp'),
    (Join-Path $factoryDirectory 'SpotLight\TSPOT4.STEP')
)
$partPaths = @(
    (Join-Path $vendorDirectory 'LUCID_PHX24_C_RJ45_613-563-B.SLDPRT'),
    (Join-Path $vendorDirectory 'CCS_LDR2-90SW2.SLDPRT'),
    (Join-Path $vendorDirectory 'TPL_TSPOT4_full.SLDPRT')
)

foreach ($path in @($sourcePaths + @($sldworksInterop, $swconstInterop))) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Required file is missing: $path"
    }
}

if (-not (Test-Path -LiteralPath $vendorDirectory)) {
    New-Item -ItemType Directory -Path $vendorDirectory | Out-Null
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

public static class PolyCameraV4VendorPreparation
{
    private static string JsonString(string value)
    {
        if (value == null)
        {
            return "null";
        }

        StringBuilder escaped = new StringBuilder("\"");
        foreach (char character in value)
        {
            switch (character)
            {
                case '\\': escaped.Append("\\\\"); break;
                case '"': escaped.Append("\\\""); break;
                case '\n': escaped.Append("\\n"); break;
                case '\r': escaped.Append("\\r"); break;
                case '\t': escaped.Append("\\t"); break;
                default:
                    if (character < 32)
                    {
                        escaped.AppendFormat(CultureInfo.InvariantCulture, "\\u{0:x4}", (int)character);
                    }
                    else
                    {
                        escaped.Append(character);
                    }
                    break;
            }
        }
        return escaped.Append('"').ToString();
    }

    private static string Number(double value)
    {
        return value.ToString("0.######", CultureInfo.InvariantCulture);
    }

    private static void AppendBounds(StringBuilder report, double[] bounds)
    {
        report.Append('[');
        for (int index = 0; index < bounds.Length; index++)
        {
            if (index > 0)
            {
                report.Append(", ");
            }
            report.Append(Number(bounds[index] * 1000.0));
        }
        report.Append(']');
    }

    private static int SaveBodySubset(
        SldWorks application,
        ModelDoc2 model,
        PartDoc part,
        object[] bodies,
        string outputPath,
        bool selectHead,
        out bool saved,
        out int saveErrors,
        out int saveWarnings)
    {
        model.ClearSelection2(true);
        int selectedCount = 0;
        foreach (object item in bodies)
        {
            Body2 body = (Body2)item;
            double[] bounds = (double[])body.GetBodyBox();
            bool selected = selectHead
                ? bounds[1] >= -1.0e-6
                : bounds[4] <= -0.100;
            if (selected && body.Select2(selectedCount > 0, null))
            {
                selectedCount++;
            }
        }

        saveErrors = 0;
        saveWarnings = 0;
        saved = false;
        if (selectedCount > 0)
        {
            ModelDoc2 existingDocument = (ModelDoc2)application.GetOpenDocumentByName(outputPath);
            if (existingDocument != null)
            {
                application.CloseDoc(existingDocument.GetTitle());
            }
            if (File.Exists(outputPath))
            {
                File.Delete(outputPath);
            }
            saved = part.SaveToFile3(
                outputPath,
                (int)swSaveAsOptions_e.swSaveAsOptions_Silent,
                (int)swCutListTransferOptions_e.swCutListTransferOptions_None,
                false,
                "",
                out saveErrors,
                out saveWarnings);
            ModelDoc2 derivedDocument = (ModelDoc2)application.GetOpenDocumentByName(outputPath);
            if (derivedDocument != null)
            {
                application.CloseDoc(derivedDocument.GetTitle());
            }
        }
        model.ClearSelection2(true);
        return selectedCount;
    }

    public static string Run(string[] sourcePaths, string[] partPaths, string reportPath, bool keepOpen)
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

        if (startedApplication)
        {
            application.Visible = keepOpen;
        }
        application.CommandInProgress = true;

        int interconnectPreference = (int)swUserPreferenceToggle_e.swMultiCAD_Enable3DInterconnect;
        int multibodyPreference = (int)swUserPreferenceToggle_e.swImportMultBodyAsPartData;
        int mappingPreference = (int)swUserPreferenceIntegerValue_e.swImportNeutralAssemblyStructureMapping;
        bool previousInterconnect = application.GetUserPreferenceToggle(interconnectPreference);
        bool previousMultibody = application.GetUserPreferenceToggle(multibodyPreference);
        int previousMapping = application.GetUserPreferenceIntegerValue(mappingPreference);
        application.SetUserPreferenceToggle(interconnectPreference, false);
        application.SetUserPreferenceToggle(multibodyPreference, true);
        application.SetUserPreferenceIntegerValue(
            mappingPreference,
            (int)swImportNeutralAssemblyStructureMapping_e.swImportNeutralAssemblyStructureMapping_MultibodyPart);

        StringBuilder report = new StringBuilder();
        report.AppendLine("{");
        report.AppendLine("  \"units\": \"mm\",");
        report.AppendLine("  \"parts\": [");

        try
        {
            for (int partIndex = 0; partIndex < sourcePaths.Length; partIndex++)
            {
                string sourcePath = Path.GetFullPath(sourcePaths[partIndex]);
                string partPath = Path.GetFullPath(partPaths[partIndex]);
                int loadErrors = 0;
                object importData = application.GetImportFileData(sourcePath);
                ModelDoc2 model = application.LoadFile4(sourcePath, "", importData, ref loadErrors);
                if (model == null)
                {
                    int openWarnings = 0;
                    loadErrors = 0;
                    model = application.OpenDoc6(
                        sourcePath,
                        (int)swDocumentTypes_e.swDocPART,
                        (int)swOpenDocOptions_e.swOpenDocOptions_Silent,
                        "",
                        ref loadErrors,
                        ref openWarnings);
                }
                if (model == null)
                {
                    DocumentSpecification specification =
                        (DocumentSpecification)application.GetOpenDocSpec(sourcePath);
                    specification.DocumentType = (int)swDocumentTypes_e.swDocPART;
                    specification.Silent = true;
                    specification.AutoRepair = true;
                    specification.CriticalDataRepair = true;
                    model = application.OpenDoc7(specification);
                    loadErrors = specification.Error;
                }
                if (model == null)
                {
                    throw new InvalidOperationException(
                        "SolidWorks could not import " + sourcePath + ". Error code: " + loadErrors);
                }

                if (model.GetType() != (int)swDocumentTypes_e.swDocPART)
                {
                    string unexpectedTitle = model.GetTitle();
                    application.CloseDoc(unexpectedTitle);
                    throw new InvalidOperationException(
                        "Expected a part document for " + sourcePath + ", but SolidWorks opened document type " +
                        model.GetType() + ".");
                }

                PartDoc part = (PartDoc)model;
                object[] bodies = (object[])part.GetBodies2((int)swBodyType_e.swSolidBody, false);
                if (bodies == null)
                {
                    bodies = new object[0];
                }

                double[] aggregateBounds = new double[]
                {
                    double.PositiveInfinity,
                    double.PositiveInfinity,
                    double.PositiveInfinity,
                    double.NegativeInfinity,
                    double.NegativeInfinity,
                    double.NegativeInfinity
                };

                if (partIndex > 0)
                {
                    report.AppendLine(",");
                }
                report.AppendLine("    {");
                report.AppendLine("      \"source\": " + JsonString(Path.GetFileName(sourcePath)) + ",");
                report.AppendLine("      \"native_part\": " + JsonString(Path.GetFileName(partPath)) + ",");
                report.AppendLine("      \"load_errors\": " + loadErrors + ",");
                report.AppendLine("      \"solid_body_count\": " + bodies.Length + ",");
                report.AppendLine("      \"bodies\": [");

                for (int bodyIndex = 0; bodyIndex < bodies.Length; bodyIndex++)
                {
                    Body2 body = (Body2)bodies[bodyIndex];
                    string bodyName = body.Name;
                    if (String.IsNullOrWhiteSpace(bodyName))
                    {
                        bodyName = String.Format(CultureInfo.InvariantCulture, "body_{0:000}", bodyIndex + 1);
                        body.Name = bodyName;
                    }
                    double[] bounds = (double[])body.GetBodyBox();
                    for (int axis = 0; axis < 3; axis++)
                    {
                        aggregateBounds[axis] = Math.Min(aggregateBounds[axis], bounds[axis]);
                        aggregateBounds[axis + 3] = Math.Max(aggregateBounds[axis + 3], bounds[axis + 3]);
                    }

                    if (bodyIndex > 0)
                    {
                        report.AppendLine(",");
                    }
                    report.Append("        { \"index\": ").Append(bodyIndex + 1);
                    report.Append(", \"name\": ").Append(JsonString(bodyName));
                    report.Append(", \"bounds_mm\": ");
                    AppendBounds(report, bounds);
                    report.Append(" }");
                }
                report.AppendLine();
                report.AppendLine("      ],");
                report.Append("      \"bounds_mm\": ");
                if (bodies.Length > 0)
                {
                    AppendBounds(report, aggregateBounds);
                }
                else
                {
                    report.Append("null");
                }
                report.AppendLine(",");

                int saveErrors = 0;
                int saveWarnings = 0;
                bool saved = model.Extension.SaveAs(
                    partPath,
                    (int)swSaveAsVersion_e.swSaveAsCurrentVersion,
                    (int)swSaveAsOptions_e.swSaveAsOptions_Silent,
                    null,
                    ref saveErrors,
                    ref saveWarnings);
                string headPartPath = null;
                string controllerPartPath = null;
                int headBodyCount = 0;
                int controllerBodyCount = 0;
                bool headSaved = false;
                bool controllerSaved = false;
                int headSaveErrors = 0;
                int headSaveWarnings = 0;
                int controllerSaveErrors = 0;
                int controllerSaveWarnings = 0;
                if (partIndex == 2)
                {
                    headPartPath = Path.Combine(
                        Path.GetDirectoryName(partPath),
                        "TPL_TSPOT4_head_bracket.SLDPRT");
                    controllerPartPath = Path.Combine(
                        Path.GetDirectoryName(partPath),
                        "TPL_TSPOT4_controller.SLDPRT");
                    headBodyCount = SaveBodySubset(
                        application,
                        model,
                        part,
                        bodies,
                        headPartPath,
                        true,
                        out headSaved,
                        out headSaveErrors,
                        out headSaveWarnings);
                    controllerBodyCount = SaveBodySubset(
                        application,
                        model,
                        part,
                        bodies,
                        controllerPartPath,
                        false,
                        out controllerSaved,
                        out controllerSaveErrors,
                        out controllerSaveWarnings);
                }
                report.AppendLine("      \"saved\": " + (saved ? "true" : "false") + ",");
                report.AppendLine("      \"save_errors\": " + saveErrors + ",");
                if (partIndex == 2)
                {
                    report.AppendLine("      \"save_warnings\": " + saveWarnings + ",");
                    report.AppendLine("      \"derived_parts\": [");
                    report.AppendLine("        {");
                    report.AppendLine("          \"role\": \"head_and_bracket\",");
                    report.AppendLine("          \"native_part\": " + JsonString(Path.GetFileName(headPartPath)) + ",");
                    report.AppendLine("          \"solid_body_count\": " + headBodyCount + ",");
                    report.AppendLine("          \"saved\": " + (headSaved ? "true" : "false") + ",");
                    report.AppendLine("          \"save_errors\": " + headSaveErrors + ",");
                    report.AppendLine("          \"save_warnings\": " + headSaveWarnings);
                    report.AppendLine("        },");
                    report.AppendLine("        {");
                    report.AppendLine("          \"role\": \"controller\",");
                    report.AppendLine("          \"native_part\": " + JsonString(Path.GetFileName(controllerPartPath)) + ",");
                    report.AppendLine("          \"solid_body_count\": " + controllerBodyCount + ",");
                    report.AppendLine("          \"saved\": " + (controllerSaved ? "true" : "false") + ",");
                    report.AppendLine("          \"save_errors\": " + controllerSaveErrors + ",");
                    report.AppendLine("          \"save_warnings\": " + controllerSaveWarnings);
                    report.AppendLine("        }");
                    report.AppendLine("      ]");
                }
                else
                {
                    report.AppendLine("      \"save_warnings\": " + saveWarnings);
                }
                report.Append("    }");

                string title = model.GetTitle();
                application.CloseDoc(title);
            }

            report.AppendLine();
            report.AppendLine("  ]");
            report.AppendLine("}");
            File.WriteAllText(reportPath, report.ToString(), new UTF8Encoding(false));
        }
        finally
        {
            application.SetUserPreferenceToggle(interconnectPreference, previousInterconnect);
            application.SetUserPreferenceToggle(multibodyPreference, previousMultibody);
            application.SetUserPreferenceIntegerValue(mappingPreference, previousMapping);
            application.CommandInProgress = false;
            if (startedApplication && !keepOpen)
            {
                application.ExitApp();
            }
        }

        return reportPath;
    }
}
'@

if (-not ('PolyCameraV4VendorPreparation' -as [type])) {
    Add-Type -TypeDefinition $source -ReferencedAssemblies @(
        'System.dll',
        $sldworksInterop,
        $swconstInterop
    )
}

$result = [PolyCameraV4VendorPreparation]::Run(
    [string[]]$sourcePaths,
    [string[]]$partPaths,
    $reportPath,
    $KeepSolidWorksOpen.IsPresent
)
Write-Output "Vendor preparation report: $result"
