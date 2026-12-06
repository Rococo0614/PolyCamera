param(
    [string]$ConfigPath = (Join-Path $PSScriptRoot 'polycamera_concept_v4.json'),
    [switch]$KeepSolidWorksOpen
)

$ErrorActionPreference = 'Stop'

$cadDirectory = Split-Path -Parent $MyInvocation.MyCommand.Path
$drawingsDirectory = [IO.Path]::GetFullPath((Join-Path $cadDirectory '..\drawings'))
$configPath = [IO.Path]::GetFullPath($ConfigPath)
$config = Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json
$designId = [string]$config.design_id
if ($designId -notmatch '^[A-Za-z0-9_-]+$') {
    throw "The configuration has an invalid design_id: $designId"
}
$structureComponentName = 'STRUCTURE_' + $designId.Substring($designId.LastIndexOf('_') + 1).ToUpperInvariant()

function Resolve-CadPath([string]$relativePath) {
    return [IO.Path]::GetFullPath((Join-Path $cadDirectory $relativePath))
}

$structurePath = Join-Path $cadDirectory "$designId.SLDPRT"
$structureStlPath = Join-Path $cadDirectory "$designId.stl"
$generationReportPath = Join-Path $cadDirectory "${designId}_generation_report.json"
$generatorPath = Join-Path $cadDirectory 'generate_polycamera_concept_v1.py'
$importerPath = Join-Path $cadDirectory 'import_polycamera_concept_v1_to_solidworks.ps1'
$cameraPath = Resolve-CadPath $config.vendor_camera_part
$ringPath = Resolve-CadPath $config.vendor_ring_part
$spotHeadPath = Resolve-CadPath $config.vendor_spot_head_part
$controllerPath = Resolve-CadPath $config.vendor_spot_controller_part
$assemblyPath = Join-Path $cadDirectory "${designId}_assembly.SLDASM"
$stepPath = Join-Path $cadDirectory "${designId}_assembly.step"
$reportPath = Join-Path $cadDirectory "${designId}_assembly_report.json"
$drawingPath = Join-Path $drawingsDirectory "${designId}_assembly.SLDDRW"
$pdfPath = Join-Path $drawingsDirectory "${designId}_assembly.pdf"
$dxfPath = Join-Path $drawingsDirectory "${designId}_layout.dxf"
$isometricPath = Join-Path $drawingsDirectory "${designId}_assembly_isometric.png"
$frontPath = Join-Path $drawingsDirectory "${designId}_assembly_front.png"
$topPath = Join-Path $drawingsDirectory "${designId}_assembly_top.png"
$drawingStatusNote = [string]$config.drawing_status_note
$assemblyTemplate = 'C:\ProgramData\SOLIDWORKS\SOLIDWORKS 2026\templates\gb_assembly.asmdot'
$drawingTemplate = 'C:\ProgramData\SOLIDWORKS\SOLIDWORKS 2026\templates\gb_a3.drwdot'
$solidWorksDirectory = 'C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\api\redist'
$sldworksInterop = Join-Path $solidWorksDirectory 'SolidWorks.Interop.sldworks.dll'
$swconstInterop = Join-Path $solidWorksDirectory 'SolidWorks.Interop.swconst.dll'

$pendingReport = "{`n  `"design_id`": `"$designId`",`n  `"status`": `"assembly_not_completed`"`n}`n"
[IO.File]::WriteAllText($reportPath, $pendingReport, [Text.UTF8Encoding]::new($false))

foreach ($path in @(
    $structurePath,
    $structureStlPath,
    $generatorPath,
    $importerPath,
    $cameraPath,
    $ringPath,
    $spotHeadPath,
    $controllerPath,
    $assemblyTemplate,
    $drawingTemplate,
    $sldworksInterop,
    $swconstInterop
)) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Required file is missing: $path"
    }
}

if ((Get-Item -LiteralPath $structureStlPath).LastWriteTimeUtc -lt
    (Get-Item -LiteralPath $configPath).LastWriteTimeUtc) {
    throw "Structure STL is older than its configuration for $designId; regenerate and re-import it."
}
if ((Get-Item -LiteralPath $structureStlPath).LastWriteTimeUtc -lt
    (Get-Item -LiteralPath $generatorPath).LastWriteTimeUtc) {
    throw "Structure STL is older than the generator for $designId; regenerate and re-import it."
}
if ((Get-Item -LiteralPath $structurePath).LastWriteTimeUtc -lt
    (Get-Item -LiteralPath $structureStlPath).LastWriteTimeUtc) {
    throw "Structure SLDPRT is older than the STL for $designId; re-import it before assembly."
}
if ((Get-Item -LiteralPath $structurePath).LastWriteTimeUtc -lt
    (Get-Item -LiteralPath $importerPath).LastWriteTimeUtc) {
    throw "Structure SLDPRT is older than the importer for $designId; re-import it before assembly."
}
if ($config.generation_report_enabled) {
    if (-not (Test-Path -LiteralPath $generationReportPath)) {
        throw "Generation report is missing: $generationReportPath"
    }
    $generationReport = Get-Content -LiteralPath $generationReportPath -Raw | ConvertFrom-Json
    if ($generationReport.design_id -ne $designId -or $generationReport.status -ne 'complete') {
        throw "Generation report is not complete for $designId."
    }
    if ((Get-Item -LiteralPath $generationReportPath).LastWriteTimeUtc -lt
        (Get-Item -LiteralPath $structureStlPath).LastWriteTimeUtc -or
        (Get-Item -LiteralPath $generationReportPath).LastWriteTimeUtc -lt
        (Get-Item -LiteralPath $configPath).LastWriteTimeUtc -or
        (Get-Item -LiteralPath $generationReportPath).LastWriteTimeUtc -lt
        (Get-Item -LiteralPath $generatorPath).LastWriteTimeUtc) {
        throw "Generation report is stale for $designId; regenerate and re-import it."
    }
    if ((Get-Item -LiteralPath $structurePath).LastWriteTimeUtc -lt
        (Get-Item -LiteralPath $generationReportPath).LastWriteTimeUtc) {
        throw "Structure SLDPRT predates the generation report for $designId; re-import it before assembly."
    }
}

[double[]]$cameraDatum = @($config.vendor_camera_c_mount_front_local_mm | ForEach-Object { [double]$_ })
[double[]]$ringDatum = @($config.vendor_ring_front_center_local_mm | ForEach-Object { [double]$_ })
[double[]]$spotDatum = @($config.vendor_spot_luminous_center_local_mm | ForEach-Object { [double]$_ })
[double[]]$controllerDatum = @($config.vendor_spot_controller_center_local_mm | ForEach-Object { [double]$_ })
[double[]]$lightAzimuths = @($config.light_azimuth_angles_deg | ForEach-Object { [double]$_ })
[double[]]$controllerOutwardAzimuths = if ($null -ne $config.vendor_spot_controller_outward_azimuths_deg) {
    @($config.vendor_spot_controller_outward_azimuths_deg | ForEach-Object { [double]$_ })
} else {
    @(-90.0, -90.0, -90.0, -90.0)
}
[double]$lightRadius = if ($null -ne $config.light_effective_radius_mm) {
    [double]$config.light_effective_radius_mm
} else {
    [double]$config.optical_radius
}
[double]$cameraRadius = if ($null -ne $config.camera_effective_radius_mm) {
    [double]$config.camera_effective_radius_mm
} else {
    [double]$config.optical_radius
}
[double[]]$controllerCenters = @(
    $config.vendor_spot_controller_centers_world_mm | ForEach-Object {
        [double]$_[0]
        [double]$_[1]
        [double]$_[2]
    }
)

if ($lightAzimuths.Length -ne 4 -or $controllerCenters.Length -ne 12 -or $controllerOutwardAzimuths.Length -ne 4) {
    throw 'The OEM assembler requires four lamp azimuths, controller target centers, and controller outward azimuths.'
}

[void][Reflection.Assembly]::LoadFrom($sldworksInterop)
[void][Reflection.Assembly]::LoadFrom($swconstInterop)

$source = @'
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using SolidWorks.Interop.sldworks;
using SolidWorks.Interop.swconst;

public static class PolyCameraAssembly
{
    private sealed class ComponentRecord
    {
        public string Name;
        public string Path;
        public int BodyCount;
        public double[] Bounds;
        public double DatumErrorMm;
    }

    private sealed class InterferenceRecord
    {
        public string FirstComponent;
        public string SecondComponent;
        public double VolumeMm3;
        public bool IsPossible;
    }

    private static double[] Add(double[] first, double[] second)
    {
        return new double[] { first[0] + second[0], first[1] + second[1], first[2] + second[2] };
    }

    private static double[] Subtract(double[] first, double[] second)
    {
        return new double[] { first[0] - second[0], first[1] - second[1], first[2] - second[2] };
    }

    private static double[] Scale(double[] vector, double scale)
    {
        return new double[] { vector[0] * scale, vector[1] * scale, vector[2] * scale };
    }

    private static double[] Negate(double[] vector)
    {
        return Scale(vector, -1.0);
    }

    private static double[] Cross(double[] first, double[] second)
    {
        return new double[]
        {
            first[1] * second[2] - first[2] * second[1],
            first[2] * second[0] - first[0] * second[2],
            first[0] * second[1] - first[1] * second[0]
        };
    }

    private static double[] Normalize(double[] vector)
    {
        double length = Math.Sqrt(vector[0] * vector[0] + vector[1] * vector[1] + vector[2] * vector[2]);
        if (length <= 1.0e-12)
        {
            throw new InvalidOperationException("Cannot normalize a zero vector.");
        }
        return Scale(vector, 1.0 / length);
    }

    private static double[] Spherical(double radiusMm, double polarDeg, double azimuthDeg)
    {
        double polar = polarDeg * Math.PI / 180.0;
        double azimuth = azimuthDeg * Math.PI / 180.0;
        return new double[]
        {
            radiusMm * Math.Sin(polar) * Math.Cos(azimuth),
            radiusMm * Math.Sin(polar) * Math.Sin(azimuth),
            radiusMm * Math.Cos(polar)
        };
    }

    private static void ModuleAxes(double[] outward, double azimuthDeg, out double[] width, out double[] height)
    {
        double azimuth = azimuthDeg * Math.PI / 180.0;
        width = new double[] { -Math.Sin(azimuth), Math.Cos(azimuth), 0.0 };
        height = Normalize(Cross(outward, width));
    }

    private static MathTransform CreateDatumTransform(
        MathUtility mathUtility,
        double[] xAxis,
        double[] yAxis,
        double[] zAxis,
        double[] localDatumMm,
        double[] worldDatumMm)
    {
        double[] translationMm = Subtract(
            worldDatumMm,
            Add(Add(Scale(xAxis, localDatumMm[0]), Scale(yAxis, localDatumMm[1])), Scale(zAxis, localDatumMm[2])));
        double[] transformData = new double[]
        {
            xAxis[0], xAxis[1], xAxis[2],
            yAxis[0], yAxis[1], yAxis[2],
            zAxis[0], zAxis[1], zAxis[2],
            translationMm[0] / 1000.0,
            translationMm[1] / 1000.0,
            translationMm[2] / 1000.0,
            1.0,
            0.0,
            0.0,
            0.0
        };
        return (MathTransform)mathUtility.CreateTransform(transformData);
    }

    private static double VerifyDatum(
        MathUtility mathUtility,
        MathTransform transform,
        double[] localDatumMm,
        double[] expectedWorldDatumMm)
    {
        MathPoint localPoint = (MathPoint)mathUtility.CreatePoint(new double[]
        {
            localDatumMm[0] / 1000.0,
            localDatumMm[1] / 1000.0,
            localDatumMm[2] / 1000.0
        });
        MathPoint transformedPoint = (MathPoint)localPoint.MultiplyTransform(transform);
        double[] actualMetres = (double[])transformedPoint.ArrayData;
        double dx = actualMetres[0] * 1000.0 - expectedWorldDatumMm[0];
        double dy = actualMetres[1] * 1000.0 - expectedWorldDatumMm[1];
        double dz = actualMetres[2] * 1000.0 - expectedWorldDatumMm[2];
        return Math.Sqrt(dx * dx + dy * dy + dz * dz);
    }

    private static double[] GetTransformedBodyBounds(
        MathUtility mathUtility,
        object[] bodies,
        MathTransform transform)
    {
        if (bodies == null || bodies.Length == 0)
        {
            return null;
        }
        double[] result = new double[]
        {
            double.PositiveInfinity,
            double.PositiveInfinity,
            double.PositiveInfinity,
            double.NegativeInfinity,
            double.NegativeInfinity,
            double.NegativeInfinity
        };
        foreach (object item in bodies)
        {
            Body2 body = (Body2)item;
            double[] bounds = (double[])body.GetBodyBox();
            foreach (double x in new double[] { bounds[0], bounds[3] })
            {
                foreach (double y in new double[] { bounds[1], bounds[4] })
                {
                    foreach (double z in new double[] { bounds[2], bounds[5] })
                    {
                        MathPoint point = (MathPoint)mathUtility.CreatePoint(new double[] { x, y, z });
                        MathPoint transformedPoint = (MathPoint)point.MultiplyTransform(transform);
                        double[] transformed = (double[])transformedPoint.ArrayData;
                        for (int axis = 0; axis < 3; axis++)
                        {
                            result[axis] = Math.Min(result[axis], transformed[axis]);
                            result[axis + 3] = Math.Max(result[axis + 3], transformed[axis]);
                        }
                    }
                }
            }
        }
        return result;
    }

    private static Component2 AddFixedComponent(
        SldWorks application,
        ModelDoc2 model,
        AssemblyDoc assembly,
        MathUtility mathUtility,
        string componentPath,
        string componentName,
        MathTransform transform,
        double[] localDatumMm,
        double[] worldDatumMm,
        List<string> documentsOpenedByScript,
        List<ComponentRecord> records)
    {
        ModelDoc2 loadedDocument = (ModelDoc2)application.GetOpenDocumentByName(componentPath);
        if (loadedDocument == null)
        {
            int openErrors = 0;
            int openWarnings = 0;
            loadedDocument = application.OpenDoc6(
                componentPath,
                (int)swDocumentTypes_e.swDocPART,
                (int)swOpenDocOptions_e.swOpenDocOptions_Silent,
                "",
                ref openErrors,
                ref openWarnings);
            if (loadedDocument == null)
            {
                throw new InvalidOperationException(
                    "Could not load component " + componentPath + ". Errors=" + openErrors +
                    ", warnings=" + openWarnings);
            }
            documentsOpenedByScript.Add(componentPath);
        }
        Component2 component = assembly.AddComponent5(
            componentPath,
            (int)swAddComponentConfigOptions_e.swAddComponentConfigOptions_CurrentSelectedConfig,
            "",
            false,
            "",
            0.0,
            0.0,
            0.0);
        if (component == null)
        {
            throw new InvalidOperationException("Could not add component: " + componentPath);
        }
        component.Name2 = componentName;
        component.Transform2 = transform;
        MathTransform actualTransform = component.Transform2;
        if (actualTransform == null)
        {
            throw new InvalidOperationException("SolidWorks rejected the transform for component " + componentName + ".");
        }
        model.ClearSelection2(true);
        component.Select4(false, null, false);
        assembly.FixComponent();
        model.ClearSelection2(true);

        object bodyInfo;
        object[] bodies = (object[])component.GetBodies3((int)swBodyType_e.swSolidBody, out bodyInfo);
        records.Add(new ComponentRecord
        {
            Name = componentName,
            Path = Path.GetFileName(componentPath),
            BodyCount = bodies == null ? 0 : bodies.Length,
            Bounds = GetTransformedBodyBounds(mathUtility, bodies, actualTransform),
            DatumErrorMm = VerifyDatum(mathUtility, actualTransform, localDatumMm, worldDatumMm)
        });
        return component;
    }

    private static string JsonString(string value)
    {
        return "\"" + value.Replace("\\", "\\\\").Replace("\"", "\\\"") + "\"";
    }

    private static string Number(double value)
    {
        return value.ToString("0.######", CultureInfo.InvariantCulture);
    }

    private static void AppendBounds(StringBuilder report, double[] bounds)
    {
        if (bounds == null)
        {
            report.Append("null");
            return;
        }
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

    private static string DescribeOpenDocuments(SldWorks application)
    {
        object[] documents = (object[])application.GetDocuments();
        if (documents == null)
        {
            return "none";
        }
        StringBuilder description = new StringBuilder();
        foreach (object item in documents)
        {
            ModelDoc2 document = (ModelDoc2)item;
            if (description.Length > 0)
            {
                description.Append(" | ");
            }
            description.Append(document.GetTitle());
            description.Append(" [");
            description.Append(document.GetPathName());
            description.Append("]");
        }
        return description.ToString();
    }

    private static void DeleteOutput(SldWorks application, string path)
    {
        if (File.Exists(path))
        {
            try
            {
                File.Delete(path);
            }
            catch (IOException exception)
            {
                throw new IOException(
                    exception.Message + " Open SolidWorks documents: " + DescribeOpenDocuments(application),
                    exception);
            }
        }
    }

    private static bool SaveDocument(ModelDoc2 model, string path, out int errors, out int warnings)
    {
        errors = 0;
        warnings = 0;
        return model.Extension.SaveAs(
            path,
            (int)swSaveAsVersion_e.swSaveAsCurrentVersion,
            (int)swSaveAsOptions_e.swSaveAsOptions_Silent,
            null,
            ref errors,
            ref warnings);
    }

    private static void SaveView(ModelDoc2 model, string viewName, int viewId, string outputPath)
    {
        model.ShowNamedView2(viewName, viewId);
        model.ViewZoomtofit2();
        model.GraphicsRedraw2();
        int errors;
        int warnings;
        if (!SaveDocument(model, outputPath, out errors, out warnings))
        {
            throw new InvalidOperationException(
                "Could not save review image " + outputPath + ". Errors=" + errors + ", warnings=" + warnings);
        }
    }

    private static View CreateDrawingView(
        DrawingDoc drawing,
        string modelPath,
        string standardViewName,
        double x,
        double y)
    {
        foreach (string viewName in new string[] { "*" + standardViewName, standardViewName })
        {
            View view = drawing.CreateDrawViewFromModelView3(modelPath, viewName, x, y, 0.0);
            if (view != null)
            {
                return view;
            }
            view = drawing.CreateDrawViewFromModelView2(modelPath, viewName, x, y, 0.0);
            if (view != null)
            {
                return view;
            }
        }
        return null;
    }

    public static string Run(
        string designId,
        string structureComponentName,
        string structurePath,
        string cameraPath,
        string ringPath,
        string spotHeadPath,
        string controllerPath,
        string assemblyTemplate,
        string drawingTemplate,
        string assemblyPath,
        string stepPath,
        string drawingPath,
        string pdfPath,
        string dxfPath,
        string isometricPath,
        string frontPath,
        string topPath,
        string reportPath,
        string drawingStatusNote,
        double cameraRadiusMm,
        double lightRadiusMm,
        double cameraPolarDeg,
        double cameraAzimuthDeg,
        double cameraLensLengthMm,
        double ringAxialOffsetMm,
        double ringThicknessMm,
        double lightPolarDeg,
        double[] lightAzimuthsDeg,
        double[] cameraDatumMm,
        double[] ringDatumMm,
        double[] spotDatumMm,
        double[] controllerDatumMm,
        double[] controllerCentersMm,
        double[] controllerOutwardAzimuthsDeg,
        bool keepOpen)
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
        bool previousCommandInProgress = application.CommandInProgress;
        string legacyAssemblyPath = Path.Combine(
            Path.GetDirectoryName(assemblyPath),
            designId + ".SLDASM");

        ModelDoc2 assemblyModel = null;
        ModelDoc2 drawingModel = null;
        List<ComponentRecord> records = new List<ComponentRecord>();
        List<InterferenceRecord> interferenceRecords = new List<InterferenceRecord>();
        List<string> documentsOpenedByScript = new List<string>();
        int interferenceCount = -1;
        bool assemblySaved = false;
        int assemblySaveErrors = 0;
        int assemblySaveWarnings = 0;
        bool stepSaved = false;
        int stepSaveErrors = 0;
        int stepSaveWarnings = 0;
        bool drawingSaved = false;
        bool pdfSaved = false;
        bool dxfSaved = false;
        int drawingErrors = 0;
        int drawingWarnings = 0;
        int pdfErrors = 0;
        int pdfWarnings = 0;
        int dxfErrors = 0;
        int dxfWarnings = 0;

        try
        {
            application.Visible = true;
            application.CommandInProgress = true;
            File.WriteAllText(
                reportPath,
                "{\n  \"design_id\": " + JsonString(designId) +
                ",\n  \"status\": \"generation_in_progress\"\n}\n",
                new UTF8Encoding(false));
            DeleteOutput(application, legacyAssemblyPath);

            assemblyModel = (ModelDoc2)application.NewDocument(assemblyTemplate, 0, 0.0, 0.0);
            if (assemblyModel == null)
            {
                throw new InvalidOperationException("Could not create the SolidWorks assembly document.");
            }
            AssemblyDoc assembly = (AssemblyDoc)assemblyModel;
            MathUtility mathUtility = (MathUtility)application.GetMathUtility();
            double[] worldX = new double[] { 1.0, 0.0, 0.0 };
            double[] worldY = new double[] { 0.0, 1.0, 0.0 };
            double[] worldZ = new double[] { 0.0, 0.0, 1.0 };
            double[] origin = new double[] { 0.0, 0.0, 0.0 };
            MathTransform identity = CreateDatumTransform(mathUtility, worldX, worldY, worldZ, origin, origin);

            Component2 structure = AddFixedComponent(
                application,
                assemblyModel,
                assembly,
                mathUtility,
                structurePath,
                structureComponentName,
                identity,
                origin,
                origin,
                documentsOpenedByScript,
                records);

            double[] cameraPoint = Spherical(cameraRadiusMm, cameraPolarDeg, cameraAzimuthDeg);
            double[] cameraOutward = Normalize(cameraPoint);
            double[] cameraWidth;
            double[] cameraHeight;
            ModuleAxes(cameraOutward, cameraAzimuthDeg, out cameraWidth, out cameraHeight);
            double[] cameraTarget = Add(cameraPoint, Scale(cameraOutward, cameraLensLengthMm));
            double[] cameraXAxis = Negate(cameraWidth);
            double[] cameraYAxis = cameraHeight;
            double[] cameraZAxis = Negate(cameraOutward);
            MathTransform cameraTransform = CreateDatumTransform(
                mathUtility, cameraXAxis, cameraYAxis, cameraZAxis, cameraDatumMm, cameraTarget);
            AddFixedComponent(
                application,
                assemblyModel,
                assembly,
                mathUtility,
                cameraPath,
                "CAMERA_LUCID_PHX24",
                cameraTransform,
                cameraDatumMm,
                cameraTarget,
                documentsOpenedByScript,
                records);

            double[] ringTarget = Add(
                cameraPoint,
                Scale(cameraOutward, ringAxialOffsetMm - 0.5 * ringThicknessMm));
            double[] ringXAxis = Negate(cameraOutward);
            double[] ringYAxis = Negate(cameraHeight);
            double[] ringZAxis = Negate(cameraWidth);
            MathTransform ringTransform = CreateDatumTransform(
                mathUtility, ringXAxis, ringYAxis, ringZAxis, ringDatumMm, ringTarget);
            AddFixedComponent(
                application,
                assemblyModel,
                assembly,
                mathUtility,
                ringPath,
                "RING_CCS_LDR2_90SW2",
                ringTransform,
                ringDatumMm,
                ringTarget,
                documentsOpenedByScript,
                records);

            for (int index = 0; index < lightAzimuthsDeg.Length; index++)
            {
                double azimuth = lightAzimuthsDeg[index];
                double[] lightPoint = Spherical(lightRadiusMm, lightPolarDeg, azimuth);
                double[] lightOutward = Normalize(lightPoint);
                double[] lightWidth;
                double[] lightHeight;
                ModuleAxes(lightOutward, azimuth, out lightWidth, out lightHeight);
                double[] lightXAxis = Negate(lightWidth);
                double[] lightYAxis = lightHeight;
                double[] lightZAxis = Negate(lightOutward);
                MathTransform lightTransform = CreateDatumTransform(
                    mathUtility, lightXAxis, lightYAxis, lightZAxis, spotDatumMm, lightPoint);
                AddFixedComponent(
                    application,
                    assemblyModel,
                    assembly,
                    mathUtility,
                    spotHeadPath,
                    "LIGHT_TSPOT4_" + (index + 1),
                    lightTransform,
                    spotDatumMm,
                    lightPoint,
                    documentsOpenedByScript,
                    records);
            }

            for (int index = 0; index < 4; index++)
            {
                double controllerAzimuth = controllerOutwardAzimuthsDeg[index] * Math.PI / 180.0;
                double[] controllerZAxis = new double[]
                {
                    Math.Cos(controllerAzimuth),
                    Math.Sin(controllerAzimuth),
                    0.0
                };
                double[] controllerYAxis = worldZ;
                double[] controllerXAxis = Normalize(Cross(controllerYAxis, controllerZAxis));
                double[] controllerTarget = new double[]
                {
                    controllerCentersMm[index * 3],
                    controllerCentersMm[index * 3 + 1],
                    controllerCentersMm[index * 3 + 2]
                };
                MathTransform controllerTransform = CreateDatumTransform(
                    mathUtility,
                    controllerXAxis,
                    controllerYAxis,
                    controllerZAxis,
                    controllerDatumMm,
                    controllerTarget);
                AddFixedComponent(
                    application,
                    assemblyModel,
                    assembly,
                    mathUtility,
                    controllerPath,
                    "TSPOT4_CONTROLLER_" + (index + 1),
                    controllerTransform,
                    controllerDatumMm,
                    controllerTarget,
                    documentsOpenedByScript,
                    records);
            }

            int activationErrors = 0;
            application.ActivateDoc3(
                assemblyModel.GetTitle(),
                true,
                (int)swRebuildOnActivation_e.swRebuildActiveDoc,
                ref activationErrors);
            if (activationErrors != 0)
            {
                throw new InvalidOperationException("Could not reactivate the assembly. Error=" + activationErrors);
            }
            assembly.EditRebuild();
            assemblyModel.ForceRebuild3(false);
            InterferenceDetectionMgr interferenceManager = assembly.InterferenceDetectionManager;
            interferenceManager.TreatCoincidenceAsInterference = false;
            interferenceManager.IncludeMultibodyPartInterferences = false;
            interferenceManager.IgnoreHiddenBodies = true;
            object[] interferences = (object[])interferenceManager.GetInterferences();
            interferenceCount = interferenceManager.GetInterferenceCount();
            if (interferences != null)
            {
                foreach (object item in interferences)
                {
                    Interference interference = (Interference)item;
                    object[] components = (object[])interference.Components;
                    string firstName = components != null && components.Length > 0
                        ? ((Component2)components[0]).Name2
                        : "unknown";
                    string secondName = components != null && components.Length > 1
                        ? ((Component2)components[1]).Name2
                        : "unknown";
                    interferenceRecords.Add(new InterferenceRecord
                    {
                        FirstComponent = firstName,
                        SecondComponent = secondName,
                        VolumeMm3 = interference.Volume * 1.0e9,
                        IsPossible = interference.IsPossibleInterference
                    });
                }
            }
            interferenceManager.Done();
            if (interferenceCount != 0)
            {
                StringBuilder failureReport = new StringBuilder();
                failureReport.AppendLine("{");
                failureReport.AppendLine("  \"design_id\": " + JsonString(designId) + ",");
                failureReport.AppendLine("  \"status\": \"failed_interference_check\",");
                failureReport.AppendLine("  \"interference_count\": " + interferenceCount + ",");
                failureReport.AppendLine("  \"interferences\": [");
                for (int index = 0; index < interferenceRecords.Count; index++)
                {
                    InterferenceRecord interference = interferenceRecords[index];
                    failureReport.AppendLine("    {");
                    failureReport.AppendLine("      \"first_component\": " + JsonString(interference.FirstComponent) + ",");
                    failureReport.AppendLine("      \"second_component\": " + JsonString(interference.SecondComponent) + ",");
                    failureReport.AppendLine("      \"volume_mm3\": " + Number(interference.VolumeMm3) + ",");
                    failureReport.AppendLine("      \"is_possible_interference\": " +
                        (interference.IsPossible ? "true" : "false"));
                    failureReport.Append("    }");
                    failureReport.AppendLine(index + 1 < interferenceRecords.Count ? "," : "");
                }
                failureReport.AppendLine("  ],");
                failureReport.AppendLine("  \"assembly_saved\": false");
                failureReport.AppendLine("}");
                File.WriteAllText(reportPath, failureReport.ToString(), new UTF8Encoding(false));
                throw new InvalidOperationException(
                    "Detected " + interferenceCount + " OEM component interferences for " + designId + ".");
            }

            assemblySaved = SaveDocument(
                assemblyModel, assemblyPath, out assemblySaveErrors, out assemblySaveWarnings);
            if (!assemblySaved)
            {
                throw new InvalidOperationException("Could not save the assembly for " + designId + ".");
            }
            stepSaved = SaveDocument(assemblyModel, stepPath, out stepSaveErrors, out stepSaveWarnings);
            if (!stepSaved)
            {
                throw new InvalidOperationException(
                    "Could not save the STEP assembly for " + designId + ". Errors=" + stepSaveErrors +
                    ", warnings=" + stepSaveWarnings);
            }

            SaveView(
                assemblyModel,
                "*Isometric",
                (int)swStandardViews_e.swIsometricView,
                isometricPath);
            // Project convention uses Z as vertical: X-Z is front and X-Y is top.
            SaveView(assemblyModel, "*Top", (int)swStandardViews_e.swTopView, frontPath);
            SaveView(assemblyModel, "*Front", (int)swStandardViews_e.swFrontView, topPath);

            drawingModel = (ModelDoc2)application.NewDocument(drawingTemplate, 0, 0.0, 0.0);
            if (drawingModel == null)
            {
                throw new InvalidOperationException("Could not create the drawing document for " + designId + ".");
            }
            drawingModel.SetTitle2(designId + "_working_drawing");
            DrawingDoc drawing = (DrawingDoc)drawingModel;
            bool standardViewsCreated = drawing.Create3rdAngleViews2(assemblyPath);
            if (!standardViewsCreated)
            {
                View fallbackFrontView = CreateDrawingView(drawing, assemblyPath, "Front", 0.105, 0.185);
                if (fallbackFrontView == null)
                {
                    throw new InvalidOperationException("Could not create standard drawing views.");
                }
            }
            View sheetView = (View)drawing.GetFirstView();
            View modelView = sheetView == null ? null : (View)sheetView.GetNextView();
            while (modelView != null)
            {
                modelView.UseSheetScale = 0;
                modelView.ScaleDecimal = 0.22;
                modelView = (View)modelView.GetNextView();
            }
            View isometricView = CreateDrawingView(drawing, assemblyPath, "Isometric", 0.210, 0.070);
            if (isometricView != null)
            {
                isometricView.UseSheetScale = 0;
                isometricView.ScaleDecimal = 0.22;
            }
            if (!String.IsNullOrWhiteSpace(drawingStatusNote))
            {
                Note statusNote = (Note)drawingModel.InsertNote(drawingStatusNote);
                if (statusNote == null)
                {
                    throw new InvalidOperationException("Could not add the concept-status note to the drawing.");
                }
                Annotation statusAnnotation = (Annotation)statusNote.GetAnnotation();
                if (statusAnnotation != null)
                {
                    statusAnnotation.SetPosition2(0.210, 0.285, 0.0);
                }
            }
            drawingModel.ForceRebuild3(false);
            drawingSaved = SaveDocument(drawingModel, drawingPath, out drawingErrors, out drawingWarnings);
            if (!drawingSaved)
            {
                throw new InvalidOperationException(
                    "Could not save the drawing for " + designId + ". Errors=" + drawingErrors +
                    ", warnings=" + drawingWarnings);
            }
            pdfSaved = SaveDocument(drawingModel, pdfPath, out pdfErrors, out pdfWarnings);
            if (!pdfSaved)
            {
                throw new InvalidOperationException(
                    "Could not save the PDF for " + designId + ". Errors=" + pdfErrors +
                    ", warnings=" + pdfWarnings);
            }
            dxfSaved = SaveDocument(drawingModel, dxfPath, out dxfErrors, out dxfWarnings);
            if (!dxfSaved)
            {
                throw new InvalidOperationException(
                    "Could not save the DXF for " + designId + ". Errors=" + dxfErrors +
                    ", warnings=" + dxfWarnings);
            }

            StringBuilder report = new StringBuilder();
            report.AppendLine("{");
            report.AppendLine("  \"design_id\": " + JsonString(designId) + ",");
            report.AppendLine("  \"status\": \"complete\",");
            report.AppendLine("  \"units\": \"mm\",");
            report.AppendLine("  \"component_count\": " + records.Count + ",");
            report.AppendLine("  \"interference_count\": " + interferenceCount + ",");
            report.AppendLine("  \"components\": [");
            for (int index = 0; index < records.Count; index++)
            {
                ComponentRecord record = records[index];
                report.AppendLine("    {");
                report.AppendLine("      \"name\": " + JsonString(record.Name) + ",");
                report.AppendLine("      \"path\": " + JsonString(record.Path) + ",");
                report.AppendLine("      \"solid_body_count\": " + record.BodyCount + ",");
                report.Append("      \"bounds_mm\": ");
                AppendBounds(report, record.Bounds);
                report.AppendLine(",");
                report.AppendLine("      \"datum_alignment_error_mm\": " + Number(record.DatumErrorMm));
                report.Append("    }");
                report.AppendLine(index + 1 < records.Count ? "," : "");
            }
            report.AppendLine("  ],");
            report.AppendLine("  \"interferences\": [");
            for (int index = 0; index < interferenceRecords.Count; index++)
            {
                InterferenceRecord interference = interferenceRecords[index];
                report.AppendLine("    {");
                report.AppendLine("      \"first_component\": " + JsonString(interference.FirstComponent) + ",");
                report.AppendLine("      \"second_component\": " + JsonString(interference.SecondComponent) + ",");
                report.AppendLine("      \"volume_mm3\": " + Number(interference.VolumeMm3) + ",");
                report.AppendLine("      \"is_possible_interference\": " +
                    (interference.IsPossible ? "true" : "false"));
                report.Append("    }");
                report.AppendLine(index + 1 < interferenceRecords.Count ? "," : "");
            }
            report.AppendLine("  ],");
            report.AppendLine("  \"assembly_saved\": " + (assemblySaved ? "true" : "false") + ",");
            report.AppendLine("  \"assembly_save_errors\": " + assemblySaveErrors + ",");
            report.AppendLine("  \"assembly_save_warnings\": " + assemblySaveWarnings + ",");
            report.AppendLine("  \"step_saved\": " + (stepSaved ? "true" : "false") + ",");
            report.AppendLine("  \"step_save_errors\": " + stepSaveErrors + ",");
            report.AppendLine("  \"step_save_warnings\": " + stepSaveWarnings + ",");
            report.AppendLine("  \"drawing_saved\": " + (drawingSaved ? "true" : "false") + ",");
            report.AppendLine("  \"drawing_save_errors\": " + drawingErrors + ",");
            report.AppendLine("  \"drawing_save_warnings\": " + drawingWarnings + ",");
            report.AppendLine("  \"pdf_saved\": " + (pdfSaved ? "true" : "false") + ",");
            report.AppendLine("  \"pdf_save_errors\": " + pdfErrors + ",");
            report.AppendLine("  \"pdf_save_warnings\": " + pdfWarnings + ",");
            report.AppendLine("  \"dxf_saved\": " + (dxfSaved ? "true" : "false") + ",");
            report.AppendLine("  \"dxf_save_errors\": " + dxfErrors + ",");
            report.AppendLine("  \"dxf_save_warnings\": " + dxfWarnings);
            report.AppendLine("}");
            File.WriteAllText(reportPath, report.ToString(), new UTF8Encoding(false));
        }
        finally
        {
            application.CommandInProgress = previousCommandInProgress;
            if (!keepOpen)
            {
                if (drawingModel != null)
                {
                    application.CloseDoc(drawingModel.GetTitle());
                }
                if (assemblyModel != null)
                {
                    application.CloseDoc(assemblyModel.GetTitle());
                }
                for (int index = documentsOpenedByScript.Count - 1; index >= 0; index--)
                {
                    ModelDoc2 openedDocument = (ModelDoc2)application.GetOpenDocumentByName(
                        documentsOpenedByScript[index]);
                    if (openedDocument != null)
                    {
                        application.CloseDoc(openedDocument.GetTitle());
                    }
                }
                if (startedApplication)
                {
                    application.ExitApp();
                }
            }
        }

        return String.Format(
            CultureInfo.InvariantCulture,
            "components={0}; interferences={1}; assemblySaved={2}; stepSaved={3}; drawingSaved={4}; pdfSaved={5}; dxfSaved={6}; report={7}",
            records.Count,
            interferenceCount,
            assemblySaved,
            stepSaved,
            drawingSaved,
            pdfSaved,
            dxfSaved,
            reportPath);
    }
}
'@

if (-not ('PolyCameraAssembly' -as [type])) {
    Add-Type -TypeDefinition $source -ReferencedAssemblies @(
        'System.dll',
        'System.Core.dll',
        $sldworksInterop,
        $swconstInterop
    )
}

$result = [PolyCameraAssembly]::Run(
    $designId,
    $structureComponentName,
    $structurePath,
    $cameraPath,
    $ringPath,
    $spotHeadPath,
    $controllerPath,
    $assemblyTemplate,
    $drawingTemplate,
    $assemblyPath,
    $stepPath,
    $drawingPath,
    $pdfPath,
    $dxfPath,
    $isometricPath,
    $frontPath,
    $topPath,
    $reportPath,
    $drawingStatusNote,
    $cameraRadius,
    $lightRadius,
    [double]$config.camera_polar_angle_deg,
    [double]$config.camera_azimuth_deg,
    [double]$config.camera_lens_length,
    [double]$config.ring_light_axial_offset,
    [double]$config.ring_light_thickness,
    [double]$config.light_polar_angle_deg,
    $lightAzimuths,
    $cameraDatum,
    $ringDatum,
    $spotDatum,
    $controllerDatum,
    $controllerCenters,
    $controllerOutwardAzimuths,
    $KeepSolidWorksOpen.IsPresent
)
Write-Output $result
