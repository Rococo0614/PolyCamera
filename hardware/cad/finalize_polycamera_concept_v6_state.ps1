param(
    [ValidatePattern('^polycamera_concept_v6_mode_[ab]$')]
    [string]$DesignId,
    [switch]$KeepSolidWorksOpen
)

$ErrorActionPreference = 'Stop'

$cadDirectory = Split-Path -Parent $MyInvocation.MyCommand.Path
$drawingsDirectory = [IO.Path]::GetFullPath((Join-Path $cadDirectory '..\drawings'))
$configPath = Join-Path $cadDirectory "$DesignId.json"
$generationReportPath = Join-Path $cadDirectory "${DesignId}_generation_report.json"
$assemblyPath = Join-Path $cadDirectory "${DesignId}_assembly.SLDASM"
$stepPath = Join-Path $cadDirectory "${DesignId}_assembly.step"
$reportPath = Join-Path $cadDirectory "${DesignId}_assembly_report.json"
$accessoryPath = Join-Path $cadDirectory "${DesignId}_accessories.SLDPRT"
$drawingPath = Join-Path $drawingsDirectory "${DesignId}_assembly.SLDDRW"
$pdfPath = Join-Path $drawingsDirectory "${DesignId}_assembly.pdf"
$dxfPath = Join-Path $drawingsDirectory "${DesignId}_layout.dxf"
$isometricPath = Join-Path $drawingsDirectory "${DesignId}_assembly_isometric.png"
$frontPath = Join-Path $drawingsDirectory "${DesignId}_assembly_front.png"
$topPath = Join-Path $drawingsDirectory "${DesignId}_assembly_top.png"
$solidWorksDirectory = 'C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\api\redist'
$sldworksInterop = Join-Path $solidWorksDirectory 'SolidWorks.Interop.sldworks.dll'
$swconstInterop = Join-Path $solidWorksDirectory 'SolidWorks.Interop.swconst.dll'

foreach ($path in @(
    $configPath,
    $generationReportPath,
    $assemblyPath,
    $accessoryPath,
    $drawingPath,
    $sldworksInterop,
    $swconstInterop
)) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Required v6 finalization input is missing: $path"
    }
}

$config = Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json
$generationReport = Get-Content -LiteralPath $generationReportPath -Raw | ConvertFrom-Json
if ($config.design_id -ne $DesignId -or $generationReport.design_id -ne $DesignId -or
    $generationReport.status -ne 'complete') {
    throw "The v6 state is not ready for final assembly: $DesignId"
}
if ($generationReport.physical_camera_quantity -ne 1) {
    throw 'The state must declare one physical camera.'
}
$cameraPath = [IO.Path]::GetFullPath((Join-Path $cadDirectory ([string]$config.vendor_camera_part)))
$ringPath = [IO.Path]::GetFullPath((Join-Path $cadDirectory ([string]$config.vendor_ring_part)))
$spotPath = [IO.Path]::GetFullPath((Join-Path $cadDirectory ([string]$config.vendor_spot_head_part)))
$controllerPath = [IO.Path]::GetFullPath((Join-Path $cadDirectory ([string]$config.vendor_spot_controller_part)))
foreach ($path in @($cameraPath, $ringPath, $spotPath, $controllerPath)) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Required v6 OEM component is missing: $path"
    }
}

[double[]]$cameraDatum = @($config.vendor_camera_c_mount_front_local_mm | ForEach-Object { [double]$_ })
[double[]]$ringDatum = @($config.vendor_ring_front_center_local_mm | ForEach-Object { [double]$_ })
[double[]]$spotDatum = @($config.vendor_spot_luminous_center_local_mm | ForEach-Object { [double]$_ })
[double[]]$controllerDatum = @($config.vendor_spot_controller_center_local_mm | ForEach-Object { [double]$_ })
[double[]]$lightAzimuths = @($config.light_azimuth_angles_deg | ForEach-Object { [double]$_ })
[double[]]$controllerCenters = @(
    $config.vendor_spot_controller_centers_world_mm | ForEach-Object {
        [double]$_[0]
        [double]$_[1]
        [double]$_[2]
    }
)
$activeStation = @($config.camera_stations | Where-Object { $_.station_id -eq $config.active_station_id })
if ($activeStation.Count -ne 1) {
    throw "Expected one active station in $DesignId."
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

public static class PolyCameraV6StateFinalizer
{
    private sealed class ComponentRecord
    {
        public string Name;
        public string Path;
        public int BodyCount;
        public double[] Bounds;
        public double? DatumErrorMm;
        public double? AxisErrorDeg;
    }

    private sealed class InterferenceRecord
    {
        public string FirstComponent;
        public string SecondComponent;
        public double VolumeMm3;
        public bool IsPossible;
    }

    private static double[] Add(double[] a, double[] b)
    {
        return new double[] { a[0] + b[0], a[1] + b[1], a[2] + b[2] };
    }

    private static double[] Subtract(double[] a, double[] b)
    {
        return new double[] { a[0] - b[0], a[1] - b[1], a[2] - b[2] };
    }

    private static double[] Scale(double[] vector, double scale)
    {
        return new double[] { vector[0] * scale, vector[1] * scale, vector[2] * scale };
    }

    private static double[] Negate(double[] vector)
    {
        return Scale(vector, -1.0);
    }

    private static double[] Cross(double[] a, double[] b)
    {
        return new double[]
        {
            a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0]
        };
    }

    private static double Dot(double[] a, double[] b)
    {
        return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
    }

    private static double[] Normalize(double[] vector)
    {
        double length = Math.Sqrt(Dot(vector, vector));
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
        double[] actual = (double[])transformedPoint.ArrayData;
        double dx = actual[0] * 1000.0 - expectedWorldDatumMm[0];
        double dy = actual[1] * 1000.0 - expectedWorldDatumMm[1];
        double dz = actual[2] * 1000.0 - expectedWorldDatumMm[2];
        return Math.Sqrt(dx * dx + dy * dy + dz * dz);
    }

    private static double VerifyAxis(
        MathUtility mathUtility,
        MathTransform transform,
        double[] localAxis,
        double[] expectedWorldAxis)
    {
        MathVector localVector = (MathVector)mathUtility.CreateVector(localAxis);
        MathVector transformedVector = (MathVector)localVector.MultiplyTransform(transform);
        double[] actual = Normalize((double[])transformedVector.ArrayData);
        double dot = Dot(actual, Normalize(expectedWorldAxis));
        dot = Math.Max(-1.0, Math.Min(1.0, dot));
        return Math.Acos(dot) * 180.0 / Math.PI;
    }

    private static double[] GetBounds(MathUtility mathUtility, Component2 component)
    {
        object bodyInfo;
        object[] bodies = (object[])component.GetBodies3((int)swBodyType_e.swSolidBody, out bodyInfo);
        if (bodies == null || bodies.Length == 0)
        {
            return null;
        }
        double[] result = new double[]
        {
            double.PositiveInfinity, double.PositiveInfinity, double.PositiveInfinity,
            double.NegativeInfinity, double.NegativeInfinity, double.NegativeInfinity
        };
        MathTransform transform = component.Transform2;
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

    private static bool SamePath(string first, string second)
    {
        if (String.IsNullOrEmpty(first) || String.IsNullOrEmpty(second))
        {
            return false;
        }
        return String.Equals(
            Path.GetFullPath(first),
            Path.GetFullPath(second),
            StringComparison.OrdinalIgnoreCase);
    }

    private static List<Component2> FindComponentsByPath(AssemblyDoc assembly, string expectedPath)
    {
        List<Component2> matches = new List<Component2>();
        object[] components = (object[])assembly.GetComponents(true);
        if (components != null)
        {
            foreach (object item in components)
            {
                Component2 component = (Component2)item;
                if (SamePath(component.GetPathName(), expectedPath))
                {
                    matches.Add(component);
                }
            }
        }
        matches.Sort(delegate(Component2 left, Component2 right)
        {
            return StringComparer.OrdinalIgnoreCase.Compare(left.Name2, right.Name2);
        });
        return matches;
    }

    private static Component2 FindSingleComponent(
        AssemblyDoc assembly,
        string expectedPath,
        string desiredName)
    {
        List<Component2> matches = FindComponentsByPath(assembly, expectedPath);
        if (matches.Count != 1)
        {
            throw new InvalidOperationException(
                "Expected one component from " + expectedPath + ", found " + matches.Count + ".");
        }
        matches[0].Name2 = desiredName;
        return matches[0];
    }

    private static void SetFixedTransform(
        ModelDoc2 model,
        AssemblyDoc assembly,
        Component2 component,
        MathTransform transform)
    {
        model.ClearSelection2(true);
        component.Select4(false, null, false);
        assembly.UnfixComponent();
        model.ClearSelection2(true);
        component.Transform2 = transform;
        if (component.Transform2 == null)
        {
            throw new InvalidOperationException("SolidWorks rejected the transform for " + component.Name2);
        }
        component.Select4(false, null, false);
        assembly.FixComponent();
        model.ClearSelection2(true);
    }

    private static Component2 AddIdentityComponent(
        SldWorks application,
        ModelDoc2 model,
        AssemblyDoc assembly,
        MathUtility mathUtility,
        string path,
        string name,
        List<string> openedDocuments)
    {
        ModelDoc2 source = (ModelDoc2)application.GetOpenDocumentByName(path);
        if (source == null)
        {
            int errors = 0;
            int warnings = 0;
            source = application.OpenDoc6(
                path,
                (int)swDocumentTypes_e.swDocPART,
                (int)swOpenDocOptions_e.swOpenDocOptions_Silent,
                "",
                ref errors,
                ref warnings);
            if (source == null || errors != 0)
            {
                throw new InvalidOperationException("Could not load v6 state accessories. Error=" + errors);
            }
            openedDocuments.Add(path);
        }
        Component2 component = assembly.AddComponent5(
            path,
            (int)swAddComponentConfigOptions_e.swAddComponentConfigOptions_CurrentSelectedConfig,
            "",
            false,
            "",
            0.0,
            0.0,
            0.0);
        if (component == null)
        {
            throw new InvalidOperationException("Could not add v6 state accessories.");
        }
        component.Name2 = name;
        double[] origin = new double[] { 0.0, 0.0, 0.0 };
        component.Transform2 = CreateDatumTransform(mathUtility, new double[] { 1.0, 0.0, 0.0 },
            new double[] { 0.0, 1.0, 0.0 }, new double[] { 0.0, 0.0, 1.0 }, origin, origin);
        model.ClearSelection2(true);
        component.Select4(false, null, false);
        assembly.FixComponent();
        model.ClearSelection2(true);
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

    private static void AppendArray(StringBuilder output, double[] values, double scale)
    {
        output.Append('[');
        for (int index = 0; index < values.Length; index++)
        {
            if (index > 0) output.Append(", ");
            output.Append(Number(values[index] * scale));
        }
        output.Append(']');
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

    private static void SaveView(ModelDoc2 model, string viewName, int viewId, string path)
    {
        model.ShowNamedView2(viewName, viewId);
        model.ViewZoomtofit2();
        model.GraphicsRedraw2();
        int errors;
        int warnings;
        if (!SaveDocument(model, path, out errors, out warnings) || errors != 0)
        {
            throw new InvalidOperationException("Could not save review image " + path + ". Error=" + errors);
        }
    }

    public static string Run(
        string designId,
        string modeId,
        string stationId,
        string physicalCameraId,
        string assemblyPath,
        string accessoryPath,
        string cameraPath,
        string ringPath,
        string spotPath,
        string controllerPath,
        string stepPath,
        string drawingPath,
        string pdfPath,
        string dxfPath,
        string isometricPath,
        string frontPath,
        string topPath,
        string reportPath,
        double interfaceRadiusMm,
        double stationPolarDeg,
        double stationAzimuthDeg,
        bool lookOutward,
        double cMountBodyOffsetMm,
        double lensLengthMm,
        double ringFrontOffsetMm,
        double lightRadiusMm,
        double lightPolarDeg,
        double[] lightAzimuthsDeg,
        double remoteTargetDistanceMm,
        double[] cameraDatumMm,
        double[] ringDatumMm,
        double[] spotDatumMm,
        double[] controllerDatumMm,
        double[] controllerCentersMm,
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
        ModelDoc2 assemblyModel = null;
        ModelDoc2 drawingModel = null;
        List<string> openedDocuments = new List<string>();
        try
        {
            application.Visible = true;
            application.CommandInProgress = true;
            int openErrors = 0;
            int openWarnings = 0;
            assemblyModel = application.OpenDoc6(
                assemblyPath,
                (int)swDocumentTypes_e.swDocASSEMBLY,
                (int)swOpenDocOptions_e.swOpenDocOptions_Silent,
                "",
                ref openErrors,
                ref openWarnings);
            if (assemblyModel == null || openErrors != 0)
            {
                throw new InvalidOperationException("Could not open v6 bootstrap assembly. Error=" + openErrors);
            }
            AssemblyDoc assembly = (AssemblyDoc)assemblyModel;
            MathUtility mathUtility = (MathUtility)application.GetMathUtility();

            double[] interfaceCenter = Spherical(interfaceRadiusMm, stationPolarDeg, stationAzimuthDeg);
            double[] outward = Normalize(interfaceCenter);
            double[] width;
            double[] radialHeight;
            ModuleAxes(outward, stationAzimuthDeg, out width, out radialHeight);
            double[] view = lookOutward ? outward : Negate(outward);
            double[] bodySide = Negate(view);
            double[] cameraXAxis = Negate(width);
            double[] cameraYAxis = Normalize(Cross(view, cameraXAxis));
            double[] cMountTarget = Add(interfaceCenter, Scale(bodySide, cMountBodyOffsetMm));
            MathTransform cameraTransform = CreateDatumTransform(
                mathUtility, cameraXAxis, cameraYAxis, view, cameraDatumMm, cMountTarget);
            Component2 camera = FindSingleComponent(assembly, cameraPath, "CAMERA_LUCID_PHX24");
            SetFixedTransform(assemblyModel, assembly, camera, cameraTransform);

            double[] lensFront = Add(cMountTarget, Scale(view, lensLengthMm));
            double[] ringTarget = Add(lensFront, Scale(view, ringFrontOffsetMm));
            double[] ringXAxis = view;
            double[] ringYAxis = Negate(cameraYAxis);
            double[] ringZAxis = cameraXAxis;
            MathTransform ringTransform = CreateDatumTransform(
                mathUtility, ringXAxis, ringYAxis, ringZAxis, ringDatumMm, ringTarget);
            Component2 ring = FindSingleComponent(assembly, ringPath, "RING_CCS_LDR2_90SW2");
            SetFixedTransform(assemblyModel, assembly, ring, ringTransform);

            double[][] lightPoints = new double[lightAzimuthsDeg.Length][];
            double[][] lightAims = new double[lightAzimuthsDeg.Length][];
            List<Component2> lights = FindComponentsByPath(assembly, spotPath);
            if (lights.Count != lightAzimuthsDeg.Length)
            {
                throw new InvalidOperationException(
                    "Expected " + lightAzimuthsDeg.Length + " spot heads, found " + lights.Count + ".");
            }
            for (int index = 0; index < lightAzimuthsDeg.Length; index++)
            {
                double azimuth = lightAzimuthsDeg[index];
                double[] point = Spherical(lightRadiusMm, lightPolarDeg, azimuth);
                double[] lightOutward = Normalize(point);
                double[] lightWidth;
                double[] ignoredHeight;
                ModuleAxes(lightOutward, azimuth, out lightWidth, out ignoredHeight);
                double[] aim = modeId == "mode_a_nearfield"
                    ? Negate(lightOutward)
                    : Normalize(Subtract(new double[] { 0.0, 0.0, remoteTargetDistanceMm }, point));
                double[] lightXAxis = Negate(lightWidth);
                double[] lightYAxis = Normalize(Cross(aim, lightXAxis));
                MathTransform lightTransform = CreateDatumTransform(
                    mathUtility, lightXAxis, lightYAxis, aim, spotDatumMm, point);
                Component2 light = lights[index];
                light.Name2 = "LIGHT_TSPOT4_" + (index + 1);
                SetFixedTransform(assemblyModel, assembly, light, lightTransform);
                lightPoints[index] = point;
                lightAims[index] = aim;
            }

            List<Component2> controllers = FindComponentsByPath(assembly, controllerPath);
            if (controllers.Count != 4)
            {
                throw new InvalidOperationException("Expected four spot controllers, found " + controllers.Count + ".");
            }
            for (int index = 0; index < controllers.Count; index++)
            {
                controllers[index].Name2 = "TSPOT4_CONTROLLER_" + (index + 1);
            }

            AddIdentityComponent(
                application,
                assemblyModel,
                assembly,
                mathUtility,
                accessoryPath,
                "STATE_ACCESSORIES_" + modeId.ToUpperInvariant(),
                openedDocuments);

            int activationErrors = 0;
            application.ActivateDoc3(
                assemblyModel.GetTitle(),
                true,
                (int)swRebuildOnActivation_e.swRebuildActiveDoc,
                ref activationErrors);
            if (activationErrors != 0)
            {
                throw new InvalidOperationException(
                    "Could not reactivate the v6 assembly after adding accessories. Error=" + activationErrors);
            }
            assembly.EditRebuild();
            assemblyModel.ForceRebuild3(false);

            InterferenceDetectionMgr manager = assembly.InterferenceDetectionManager;
            manager.TreatCoincidenceAsInterference = false;
            manager.IncludeMultibodyPartInterferences = false;
            manager.IgnoreHiddenBodies = false;
            object[] interferenceObjects = (object[])manager.GetInterferences();
            int interferenceCount = manager.GetInterferenceCount();
            List<InterferenceRecord> interferenceRecords = new List<InterferenceRecord>();
            if (interferenceObjects != null)
            {
                foreach (object item in interferenceObjects)
                {
                    Interference interference = (Interference)item;
                    object[] components = (object[])interference.Components;
                    interferenceRecords.Add(new InterferenceRecord
                    {
                        FirstComponent = components != null && components.Length > 0
                            ? ((Component2)components[0]).Name2 : "unknown",
                        SecondComponent = components != null && components.Length > 1
                            ? ((Component2)components[1]).Name2 : "unknown",
                        VolumeMm3 = interference.Volume * 1.0e9,
                        IsPossible = interference.IsPossibleInterference
                    });
                }
            }
            manager.Done();

            if (interferenceCount != 0)
            {
                StringBuilder failed = new StringBuilder();
                failed.AppendLine("{");
                failed.AppendLine("  \"design_id\": " + JsonString(designId) + ",");
                failed.AppendLine("  \"mode_id\": " + JsonString(modeId) + ",");
                failed.AppendLine("  \"status\": \"failed_interference_check\",");
                failed.AppendLine("  \"interference_count\": " + interferenceCount + ",");
                failed.AppendLine("  \"interferences\": [");
                for (int index = 0; index < interferenceRecords.Count; index++)
                {
                    InterferenceRecord record = interferenceRecords[index];
                    failed.Append("    { \"first_component\": " + JsonString(record.FirstComponent));
                    failed.Append(", \"second_component\": " + JsonString(record.SecondComponent));
                    failed.Append(", \"volume_mm3\": " + Number(record.VolumeMm3));
                    failed.Append(", \"is_possible_interference\": " + (record.IsPossible ? "true" : "false") + " }");
                    failed.AppendLine(index + 1 < interferenceRecords.Count ? "," : "");
                }
                failed.AppendLine("  ]");
                failed.AppendLine("}");
                File.WriteAllText(reportPath, failed.ToString(), new UTF8Encoding(false));
                throw new InvalidOperationException("Detected " + interferenceCount + " interferences in " + designId + ".");
            }

            int assemblyErrors;
            int assemblyWarnings;
            bool assemblySaved = SaveDocument(assemblyModel, assemblyPath, out assemblyErrors, out assemblyWarnings);
            int stepErrors;
            int stepWarnings;
            bool stepSaved = SaveDocument(assemblyModel, stepPath, out stepErrors, out stepWarnings);
            if (!assemblySaved || assemblyErrors != 0 || !stepSaved || stepErrors != 0)
            {
                throw new InvalidOperationException("Could not save finalized v6 assembly/STEP.");
            }
            SaveView(assemblyModel, "*Isometric", (int)swStandardViews_e.swIsometricView, isometricPath);
            SaveView(assemblyModel, "*Top", (int)swStandardViews_e.swTopView, frontPath);
            SaveView(assemblyModel, "*Front", (int)swStandardViews_e.swFrontView, topPath);

            int drawingOpenErrors = 0;
            int drawingOpenWarnings = 0;
            drawingModel = application.OpenDoc6(
                drawingPath,
                (int)swDocumentTypes_e.swDocDRAWING,
                (int)swOpenDocOptions_e.swOpenDocOptions_Silent,
                "",
                ref drawingOpenErrors,
                ref drawingOpenWarnings);
            if (drawingModel == null || drawingOpenErrors != 0)
            {
                throw new InvalidOperationException("Could not open the v6 drawing for refresh.");
            }
            drawingModel.ForceRebuild3(false);
            int drawingErrors;
            int drawingWarnings;
            bool drawingSaved = SaveDocument(drawingModel, drawingPath, out drawingErrors, out drawingWarnings);
            int pdfErrors;
            int pdfWarnings;
            bool pdfSaved = SaveDocument(drawingModel, pdfPath, out pdfErrors, out pdfWarnings);
            int dxfErrors;
            int dxfWarnings;
            bool dxfSaved = SaveDocument(drawingModel, dxfPath, out dxfErrors, out dxfWarnings);
            if (!drawingSaved || drawingErrors != 0 || !pdfSaved || pdfErrors != 0 || !dxfSaved || dxfErrors != 0)
            {
                throw new InvalidOperationException("Could not refresh finalized v6 drawing outputs.");
            }

            object[] finalComponents = (object[])assembly.GetComponents(true);
            List<ComponentRecord> componentRecords = new List<ComponentRecord>();
            int cameraOccurrences = 0;
            int accessoryOccurrences = 0;
            bool[] lightIndicesSeen = new bool[lightPoints.Length];
            bool[] controllerIndicesSeen = new bool[4];
            foreach (object item in finalComponents)
            {
                Component2 component = (Component2)item;
                string name = component.Name2;
                string componentPath = component.GetPathName();
                double? datumError = null;
                double? axisError = null;
                if (SamePath(componentPath, cameraPath))
                {
                    cameraOccurrences++;
                    name = "CAMERA_LUCID_PHX24";
                    datumError = VerifyDatum(mathUtility, component.Transform2, cameraDatumMm, cMountTarget);
                    axisError = VerifyAxis(mathUtility, component.Transform2, new double[] { 0.0, 0.0, 1.0 }, view);
                }
                else if (SamePath(componentPath, ringPath))
                {
                    name = "RING_CCS_LDR2_90SW2";
                    datumError = VerifyDatum(mathUtility, component.Transform2, ringDatumMm, ringTarget);
                    axisError = VerifyAxis(mathUtility, component.Transform2, new double[] { 1.0, 0.0, 0.0 }, view);
                }
                else if (SamePath(componentPath, spotPath))
                {
                    int lightIndex = 0;
                    double bestError = double.PositiveInfinity;
                    for (int index = 0; index < lightPoints.Length; index++)
                    {
                        double candidateError = VerifyDatum(
                            mathUtility, component.Transform2, spotDatumMm, lightPoints[index]);
                        if (candidateError < bestError)
                        {
                            bestError = candidateError;
                            lightIndex = index;
                        }
                    }
                    if (lightIndicesSeen[lightIndex])
                    {
                        throw new InvalidOperationException("Multiple spot heads map to target " + (lightIndex + 1) + ".");
                    }
                    lightIndicesSeen[lightIndex] = true;
                    name = "LIGHT_TSPOT4_" + (lightIndex + 1);
                    datumError = bestError;
                    axisError = VerifyAxis(mathUtility, component.Transform2, new double[] { 0.0, 0.0, 1.0 }, lightAims[lightIndex]);
                }
                else if (SamePath(componentPath, controllerPath))
                {
                    int controllerIndex = 0;
                    double bestError = double.PositiveInfinity;
                    for (int index = 0; index < 4; index++)
                    {
                        double[] candidateTarget = new double[]
                        {
                            controllerCentersMm[index * 3],
                            controllerCentersMm[index * 3 + 1],
                            controllerCentersMm[index * 3 + 2]
                        };
                        double candidateError = VerifyDatum(
                            mathUtility, component.Transform2, controllerDatumMm, candidateTarget);
                        if (candidateError < bestError)
                        {
                            bestError = candidateError;
                            controllerIndex = index;
                        }
                    }
                    if (controllerIndicesSeen[controllerIndex])
                    {
                        throw new InvalidOperationException(
                            "Multiple spot controllers map to target " + (controllerIndex + 1) + ".");
                    }
                    controllerIndicesSeen[controllerIndex] = true;
                    name = "TSPOT4_CONTROLLER_" + (controllerIndex + 1);
                    datumError = bestError;
                }
                else if (SamePath(componentPath, accessoryPath))
                {
                    accessoryOccurrences++;
                    name = "STATE_ACCESSORIES_" + modeId.ToUpperInvariant();
                    datumError = VerifyDatum(
                        mathUtility,
                        component.Transform2,
                        new double[] { 0.0, 0.0, 0.0 },
                        new double[] { 0.0, 0.0, 0.0 });
                }

                object bodyInfo;
                object[] bodies = (object[])component.GetBodies3((int)swBodyType_e.swSolidBody, out bodyInfo);
                componentRecords.Add(new ComponentRecord
                {
                    Name = name,
                    Path = Path.GetFileName(componentPath),
                    BodyCount = bodies == null ? 0 : bodies.Length,
                    Bounds = GetBounds(mathUtility, component),
                    DatumErrorMm = datumError,
                    AxisErrorDeg = axisError
                });
            }
            if (componentRecords.Count != 12 || cameraOccurrences != 1 || accessoryOccurrences != 1 ||
                Array.Exists(lightIndicesSeen, delegate(bool seen) { return !seen; }) ||
                Array.Exists(controllerIndicesSeen, delegate(bool seen) { return !seen; }))
            {
                throw new InvalidOperationException(
                    "Final v6 inventory mismatch: components=" + componentRecords.Count +
                    ", cameras=" + cameraOccurrences + ", accessories=" + accessoryOccurrences);
            }

            StringBuilder report = new StringBuilder();
            report.AppendLine("{");
            report.AppendLine("  \"design_id\": " + JsonString(designId) + ",");
            report.AppendLine("  \"design_family\": \"polycamera_concept_v6\",");
            report.AppendLine("  \"mode_id\": " + JsonString(modeId) + ",");
            report.AppendLine("  \"station_id\": " + JsonString(stationId) + ",");
            report.AppendLine("  \"physical_camera_id\": " + JsonString(physicalCameraId) + ",");
            report.AppendLine("  \"physical_camera_quantity\": 1,");
            report.AppendLine("  \"status\": \"complete\",");
            report.AppendLine("  \"units\": \"mm\",");
            report.AppendLine("  \"component_count\": " + componentRecords.Count + ",");
            report.AppendLine("  \"interference_count\": 0,");
            report.Append("  \"camera_interface_center_mm\": "); AppendArray(report, interfaceCenter, 1.0); report.AppendLine(",");
            report.Append("  \"camera_c_mount_target_mm\": "); AppendArray(report, cMountTarget, 1.0); report.AppendLine(",");
            report.Append("  \"camera_view_axis_world\": "); AppendArray(report, view, 1.0); report.AppendLine(",");
            report.Append("  \"lens_front_mm\": "); AppendArray(report, lensFront, 1.0); report.AppendLine(",");
            report.Append("  \"ring_front_target_mm\": "); AppendArray(report, ringTarget, 1.0); report.AppendLine(",");
            report.AppendLine("  \"components\": [");
            for (int index = 0; index < componentRecords.Count; index++)
            {
                ComponentRecord record = componentRecords[index];
                report.AppendLine("    {");
                report.AppendLine("      \"name\": " + JsonString(record.Name) + ",");
                report.AppendLine("      \"path\": " + JsonString(record.Path) + ",");
                report.AppendLine("      \"solid_body_count\": " + record.BodyCount + ",");
                report.Append("      \"bounds_mm\": ");
                if (record.Bounds == null) report.Append("null"); else AppendArray(report, record.Bounds, 1000.0);
                report.AppendLine(",");
                report.AppendLine("      \"datum_alignment_error_mm\": " +
                    (record.DatumErrorMm.HasValue ? Number(record.DatumErrorMm.Value) : "null") + ",");
                report.AppendLine("      \"optical_axis_error_deg\": " +
                    (record.AxisErrorDeg.HasValue ? Number(record.AxisErrorDeg.Value) : "null"));
                report.Append("    }");
                report.AppendLine(index + 1 < componentRecords.Count ? "," : "");
            }
            report.AppendLine("  ],");
            report.AppendLine("  \"assembly_saved\": true,");
            report.AppendLine("  \"assembly_save_errors\": " + assemblyErrors + ",");
            report.AppendLine("  \"assembly_save_warnings\": " + assemblyWarnings + ",");
            report.AppendLine("  \"step_saved\": true,");
            report.AppendLine("  \"step_save_errors\": " + stepErrors + ",");
            report.AppendLine("  \"step_save_warnings\": " + stepWarnings + ",");
            report.AppendLine("  \"drawing_saved\": true,");
            report.AppendLine("  \"pdf_saved\": true,");
            report.AppendLine("  \"dxf_saved\": true");
            report.AppendLine("}");
            File.WriteAllText(reportPath, report.ToString(), new UTF8Encoding(false));
            return "components=" + componentRecords.Count + "; interferences=0; mode=" + modeId + "; report=" + reportPath;
        }
        finally
        {
            application.CommandInProgress = previousCommandInProgress;
            if (!keepOpen)
            {
                if (drawingModel != null) application.CloseDoc(drawingModel.GetTitle());
                if (assemblyModel != null) application.CloseDoc(assemblyModel.GetTitle());
                for (int index = openedDocuments.Count - 1; index >= 0; index--)
                {
                    ModelDoc2 opened = (ModelDoc2)application.GetOpenDocumentByName(openedDocuments[index]);
                    if (opened != null) application.CloseDoc(opened.GetTitle());
                }
                if (startedApplication) application.ExitApp();
            }
        }
    }
}
'@

if (-not ('PolyCameraV6StateFinalizer' -as [type])) {
    Add-Type -TypeDefinition $source -ReferencedAssemblies @(
        'System.dll',
        'System.Core.dll',
        $sldworksInterop,
        $swconstInterop
    )
}

$result = [PolyCameraV6StateFinalizer]::Run(
    $DesignId,
    [string]$config.active_mode,
    [string]$config.active_station_id,
    [string]$config.physical_camera_id,
    $assemblyPath,
    $accessoryPath,
    $cameraPath,
    $ringPath,
    $spotPath,
    $controllerPath,
    $stepPath,
    $drawingPath,
    $pdfPath,
    $dxfPath,
    $isometricPath,
    $frontPath,
    $topPath,
    $reportPath,
    [double]$config.camera_interface_radius_mm,
    [double]$activeStation[0].polar_angle_deg,
    [double]$activeStation[0].azimuth_deg,
    ([string]$activeStation[0].look_direction -eq 'outward'),
    [double]$config.active_camera_c_mount_body_offset_mm,
    [double]$config.active_lens_envelope_length_mm,
    [double]$config.ring_front_offset_from_lens_mm,
    [double]$config.light_effective_radius_mm,
    [double]$config.light_polar_angle_deg,
    $lightAzimuths,
    [double]$config.remote_nominal_target_distance_mm,
    $cameraDatum,
    $ringDatum,
    $spotDatum,
    $controllerDatum,
    $controllerCenters,
    $KeepSolidWorksOpen.IsPresent
)
Write-Output $result
