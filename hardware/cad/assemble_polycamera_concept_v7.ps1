param(
    [switch]$KeepSolidWorksOpen
)

$ErrorActionPreference = 'Stop'

$cadDirectory = Split-Path -Parent $MyInvocation.MyCommand.Path
$drawingsDirectory = [IO.Path]::GetFullPath((Join-Path $cadDirectory '..\drawings'))
$designId = 'polycamera_concept_v7_mode_a'
$sourceAssemblyPath = Join-Path $cadDirectory 'polycamera_concept_v6_mode_a_assembly.SLDASM'
$assemblyPath = Join-Path $cadDirectory "${designId}_assembly.SLDASM"
$stepPath = Join-Path $cadDirectory "${designId}_assembly.step"
$reportPath = Join-Path $cadDirectory "${designId}_assembly_report.json"
$isometricPath = Join-Path $drawingsDirectory "${designId}_assembly_isometric.png"
$frontPath = Join-Path $drawingsDirectory "${designId}_assembly_front.png"
$topPath = Join-Path $drawingsDirectory "${designId}_assembly_top.png"
$generationReportPath = Join-Path $cadDirectory "${designId}_generation_report.json"
$manifestPath = Join-Path $cadDirectory 'polycamera_concept_v7_manifest.json'
$componentImporterPath = Join-Path $cadDirectory 'import_polycamera_concept_v7_to_solidworks.ps1'
$genericImporterPath = Join-Path $cadDirectory 'import_polycamera_concept_v1_to_solidworks.ps1'
$vendorImporterPath = Join-Path $cadDirectory 'import_zaber_xrst120_to_solidworks.ps1'
$vendorStepPath = Join-Path $cadDirectory 'vendor\Zaber\X-RST120AK-DE50.step'
$solidWorksDirectory = 'C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\api\redist'
$sldworksInterop = Join-Path $solidWorksDirectory 'SolidWorks.Interop.sldworks.dll'
$swconstInterop = Join-Path $solidWorksDirectory 'SolidWorks.Interop.swconst.dll'

$componentDefinitions = @(
    @{ Name = 'FRAME_BASE_V7'; File = 'polycamera_v7_frame_base.SLDPRT' },
    @{ Name = 'FRAME_OPTICAL_DOME_V7'; File = 'polycamera_v7_frame_optical_dome.SLDPRT' },
    @{ Name = 'CAMERA_RECEIVERS_V7'; File = 'polycamera_v7_camera_receivers.SLDPRT' },
    @{ Name = 'LIGHT_GIMBALS_V7'; File = 'polycamera_v7_light_gimbals.SLDPRT' },
    @{ Name = 'CONTROLLER_PANELS_V7'; File = 'polycamera_v7_controller_panels.SLDPRT' },
    @{ Name = 'STATE_ACCESSORIES_MODE_A_V7'; File = 'polycamera_v7_mode_a_accessories.SLDPRT' },
    @{ Name = 'TURNTABLE_BASE_ADAPTER_V7'; File = 'polycamera_v7_turntable_base_adapter.SLDPRT' },
    @{ Name = 'TURNTABLE_LOAD_PLATE_V7'; File = 'polycamera_v7_turntable_load_plate.SLDPRT' },
    @{ Name = 'TURNTABLE_LOCATORS_V7'; File = 'polycamera_v7_turntable_locators.SLDPRT' },
    @{ Name = 'FASTENERS_TURNTABLE_BASE_M6_V7'; File = 'polycamera_v7_fasteners_turntable_base_m6.SLDPRT' },
    @{ Name = 'FASTENERS_LOAD_PLATE_M6_V7'; File = 'polycamera_v7_fasteners_load_plate_m6.SLDPRT' },
    @{ Name = 'FASTENERS_ADAPTER_FRAME_M8_V7'; File = 'polycamera_v7_fasteners_adapter_frame_m8.SLDPRT' },
    @{ Name = 'TURNTABLE_ZABER_XRST120AK_DE50'; File = 'vendor\Zaber\X-RST120AK-DE50.SLDPRT'; VendorTransform = $true }
)

foreach ($path in @(
    $sourceAssemblyPath,
    $generationReportPath,
    $manifestPath,
    $componentImporterPath,
    $genericImporterPath,
    $vendorImporterPath,
    $vendorStepPath,
    $sldworksInterop,
    $swconstInterop
)) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Required v7 assembly input is missing: $path"
    }
}
foreach ($definition in $componentDefinitions) {
    $definition.Path = [IO.Path]::GetFullPath((Join-Path $cadDirectory $definition.File))
    if (-not (Test-Path -LiteralPath $definition.Path)) {
        throw "Required v7 component is missing: $($definition.Path)"
    }
}
if (-not (Test-Path -LiteralPath $drawingsDirectory)) {
    [void](New-Item -ItemType Directory -Path $drawingsDirectory)
}

$generationReport = Get-Content -LiteralPath $generationReportPath -Raw | ConvertFrom-Json
$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
if ($generationReport.status -ne 'complete' -or $generationReport.design_id -ne $designId) {
    throw 'The v7 generation report is not complete.'
}
foreach ($check in $generationReport.checks.PSObject.Properties) {
    if (-not [bool]$check.Value) {
        throw "The v7 generation check '$($check.Name)' failed."
    }
}
$expectedSourceHash = [string]$manifest.v6_frozen_baseline.files_sha256.'polycamera_concept_v6_mode_a_assembly.SLDASM'
$actualSourceHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $sourceAssemblyPath).Hash.ToLowerInvariant()
if ($actualSourceHash -ne $expectedSourceHash) {
    throw 'The frozen v6 source assembly hash has changed.'
}
if (@($manifest.retained_oem_files_sha256.PSObject.Properties).Count -ne 4) {
    throw 'The v7 manifest must freeze four retained OEM part files.'
}
foreach ($entry in $manifest.retained_oem_files_sha256.PSObject.Properties) {
    $oemPath = [IO.Path]::GetFullPath((Join-Path $cadDirectory $entry.Name))
    if (-not (Test-Path -LiteralPath $oemPath)) {
        throw "A retained OEM part is missing: $oemPath"
    }
    $oemHash = (Get-FileHash -LiteralPath $oemPath -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($oemHash -ne ([string]$entry.Value).ToLowerInvariant()) {
        throw "A retained OEM part hash changed: $oemPath"
    }
}
foreach ($definition in $componentDefinitions) {
    $influences = if ($definition.VendorTransform) {
        @($vendorStepPath, $vendorImporterPath)
    } else {
        @($generationReportPath, $componentImporterPath, $genericImporterPath)
    }
    foreach ($source in $influences) {
        if ((Get-Item -LiteralPath $definition.Path).LastWriteTimeUtc -lt (Get-Item -LiteralPath $source).LastWriteTimeUtc) {
            throw "The v7 component is stale relative to ${source}: $($definition.Path)"
        }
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
using System.Security.Cryptography;
using System.Text;
using SolidWorks.Interop.sldworks;
using SolidWorks.Interop.swconst;

public static class PolyCameraV7Assembler
{
    private sealed class ComponentRecord
    {
        public string Name;
        public string Path;
        public int BodyCount;
        public double[] BoundsMm;
    }

    private sealed class InterferenceRecord
    {
        public string First;
        public string Second;
        public double VolumeMm3;
        public bool Expected;
    }

    private static HashSet<int> ExistingProcessIds()
    {
        HashSet<int> ids = new HashSet<int>();
        foreach (Process process in Process.GetProcessesByName("SLDWORKS")) ids.Add(process.Id);
        return ids;
    }

    private static string Sha256(string path)
    {
        using (SHA256 digest = SHA256.Create())
        using (FileStream stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite))
        {
            byte[] hash = digest.ComputeHash(stream);
            StringBuilder text = new StringBuilder();
            foreach (byte value in hash) text.Append(value.ToString("x2", CultureInfo.InvariantCulture));
            return text.ToString();
        }
    }

    private static string JsonString(string value)
    {
        if (value == null) return "null";
        return "\"" + value.Replace("\\", "\\\\").Replace("\"", "\\\"") + "\"";
    }

    private static string Number(double value)
    {
        return value.ToString("0.######", CultureInfo.InvariantCulture);
    }

    private static MathTransform Transform(MathUtility utility, double[] data)
    {
        return (MathTransform)utility.CreateTransform(data);
    }

    private static double[] IdentityData()
    {
        return new double[]
        {
            1.0, 0.0, 0.0,
            0.0, 1.0, 0.0,
            0.0, 0.0, 1.0,
            0.0, 0.0, 0.0,
            1.0, 0.0, 0.0, 0.0
        };
    }

    private static double[] VendorData()
    {
        return new double[]
        {
            -1.0, 0.0, 0.0,
             0.0, 0.0, 1.0,
             0.0, 1.0, 0.0,
             0.0, 0.0, -0.102,
             1.0, 0.0, 0.0, 0.0
        };
    }

    private static double[] GetBoundsMm(MathUtility utility, Component2 component, out int bodyCount)
    {
        object bodyInfo;
        object[] bodies = (object[])component.GetBodies3((int)swBodyType_e.swSolidBody, out bodyInfo);
        bodyCount = bodies == null ? 0 : bodies.Length;
        if (bodyCount == 0) return null;
        MathTransform transform = component.Transform2;
        double[] result = new double[]
        {
            double.PositiveInfinity, double.PositiveInfinity, double.PositiveInfinity,
            double.NegativeInfinity, double.NegativeInfinity, double.NegativeInfinity
        };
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
                    result[axis] = Math.Min(result[axis], world[axis] * 1000.0);
                    result[axis + 3] = Math.Max(result[axis + 3], world[axis] * 1000.0);
                }
            }
        }
        return result;
    }

    private static Component2 AddFixedComponent(
        SldWorks application,
        ModelDoc2 model,
        AssemblyDoc assembly,
        MathUtility utility,
        string path,
        string name,
        double[] transformData,
        List<string> openedParts)
    {
        ModelDoc2 part = (ModelDoc2)application.GetOpenDocumentByName(path);
        if (part == null)
        {
            int errors = 0;
            int warnings = 0;
            part = application.OpenDoc6(
                path,
                (int)swDocumentTypes_e.swDocPART,
                (int)swOpenDocOptions_e.swOpenDocOptions_Silent,
                "",
                ref errors,
                ref warnings);
            if (part == null || errors != 0)
                throw new InvalidOperationException("Could not load component " + path + ". Error=" + errors);
            openedParts.Add(path);
        }
        int activateErrors = 0;
        ModelDoc2 activeAssembly = (ModelDoc2)application.ActivateDoc3(
            model.GetTitle(),
            false,
            (int)swRebuildOnActivation_e.swDontRebuildActiveDoc,
            ref activateErrors);
        if (activeAssembly == null || activateErrors != 0)
            throw new InvalidOperationException("Could not reactivate the v7 assembly before adding " + name + ".");
        Component2 component = assembly.AddComponent5(
            path,
            (int)swAddComponentConfigOptions_e.swAddComponentConfigOptions_CurrentSelectedConfig,
            "",
            false,
            "",
            0.0,
            0.0,
            0.0);
        if (component == null) throw new InvalidOperationException("Could not add component " + path);
        component.Name2 = name;
        component.Transform2 = Transform(utility, transformData);
        if (component.Transform2 == null) throw new InvalidOperationException("Transform rejected for " + name);
        model.ClearSelection2(true);
        component.Select4(false, null, false);
        assembly.FixComponent();
        model.ClearSelection2(true);
        return component;
    }

    private static bool IsExpectedInterference(string first, string second)
    {
        if (first.StartsWith("FASTENERS_", StringComparison.OrdinalIgnoreCase) ||
            second.StartsWith("FASTENERS_", StringComparison.OrdinalIgnoreCase) ||
            first.StartsWith("polycamera_v7_fasteners_", StringComparison.OrdinalIgnoreCase) ||
            second.StartsWith("polycamera_v7_fasteners_", StringComparison.OrdinalIgnoreCase)) return true;
        string[] conceptPrefixes = new string[]
        {
            "FRAME_", "CAMERA_RECEIVERS_", "LIGHT_GIMBALS_", "CONTROLLER_PANELS_",
            "STATE_ACCESSORIES_", "TURNTABLE_"
        };
        bool firstConcept = false;
        bool secondConcept = false;
        foreach (string prefix in conceptPrefixes)
        {
            firstConcept |= first.StartsWith(prefix, StringComparison.OrdinalIgnoreCase);
            secondConcept |= second.StartsWith(prefix, StringComparison.OrdinalIgnoreCase);
        }
        firstConcept |= first.StartsWith("polycamera_v7_", StringComparison.OrdinalIgnoreCase) ||
            first.StartsWith("X-RST120AK-DE50", StringComparison.OrdinalIgnoreCase);
        secondConcept |= second.StartsWith("polycamera_v7_", StringComparison.OrdinalIgnoreCase) ||
            second.StartsWith("X-RST120AK-DE50", StringComparison.OrdinalIgnoreCase);
        if (firstConcept && secondConcept) return true;
        if (firstConcept && (second.StartsWith("CAMERA_", StringComparison.OrdinalIgnoreCase) ||
            second.StartsWith("RING_", StringComparison.OrdinalIgnoreCase) ||
            second.StartsWith("LIGHT_", StringComparison.OrdinalIgnoreCase))) return true;
        if (secondConcept && (first.StartsWith("CAMERA_", StringComparison.OrdinalIgnoreCase) ||
            first.StartsWith("RING_", StringComparison.OrdinalIgnoreCase) ||
            first.StartsWith("LIGHT_", StringComparison.OrdinalIgnoreCase))) return true;
        return false;
    }

    private static bool Save(ModelDoc2 model, string path, out int errors, out int warnings)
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

    private static void SaveView(ModelDoc2 model, string name, int id, string path)
    {
        model.ShowNamedView2(name, id);
        model.ViewZoomtofit2();
        model.GraphicsRedraw2();
        int errors;
        int warnings;
        if (!Save(model, path, out errors, out warnings) || errors != 0)
            throw new InvalidOperationException("Could not save review image " + path + ". Error=" + errors);
    }

    private static void AppendArray(StringBuilder output, double[] values)
    {
        if (values == null)
        {
            output.Append("null");
            return;
        }
        output.Append('[');
        for (int index = 0; index < values.Length; index++)
        {
            if (index > 0) output.Append(", ");
            output.Append(Number(values[index]));
        }
        output.Append(']');
    }

    public static string Run(
        string sourceAssemblyPath,
        string expectedSourceHash,
        string assemblyPath,
        string stepPath,
        string reportPath,
        string isometricPath,
        string frontPath,
        string topPath,
        string[] componentPaths,
        string[] componentNames,
        bool[] vendorTransforms,
        bool keepOpen)
    {
        string sourceHashBefore = Sha256(sourceAssemblyPath);
        if (!String.Equals(sourceHashBefore, expectedSourceHash, StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("The frozen v6 assembly hash does not match the manifest.");

        HashSet<int> processesBefore = ExistingProcessIds();
        Type applicationType = Type.GetTypeFromProgID("SldWorks.Application");
        if (applicationType == null) throw new InvalidOperationException("SolidWorks COM registration was not found.");
        SldWorks application = (SldWorks)Activator.CreateInstance(applicationType);
        int processId = application.GetProcessID();
        bool ownsApplication = !processesBefore.Contains(processId);
        bool previousCommandInProgress = application.CommandInProgress;
        bool previousVisible = application.Visible;
        int updateNamePreference = (int)swUserPreferenceToggle_e.swExtRefUpdateCompNames;
        bool previousUpdateNamePreference = application.GetUserPreferenceToggle(updateNamePreference);
        ModelDoc2 model = null;
        List<string> openedParts = new List<string>();
        bool completed = false;

        try
        {
            object[] existingDocuments = (object[])application.GetDocuments();
            if (existingDocuments != null && existingDocuments.Length > 0)
            {
                foreach (object entry in existingDocuments)
                {
                    ModelDoc2 document = (ModelDoc2)entry;
                    string path = document.GetPathName();
                    bool managed = String.Equals(path, sourceAssemblyPath, StringComparison.OrdinalIgnoreCase) ||
                        String.Equals(path, assemblyPath, StringComparison.OrdinalIgnoreCase);
                    foreach (string componentPath in componentPaths)
                        managed |= String.Equals(path, componentPath, StringComparison.OrdinalIgnoreCase);
                    if (managed) application.CloseDoc(document.GetTitle());
                }
                object[] remainingDocuments = (object[])application.GetDocuments();
                if (remainingDocuments != null && remainingDocuments.Length > 0)
                    throw new InvalidOperationException("SolidWorks has unrelated open documents; close them before the v7 assembly build.");
            }

            try
            {
                foreach (string path in new string[] { assemblyPath, stepPath, reportPath, isometricPath, frontPath, topPath })
                    if (File.Exists(path)) File.Delete(path);
            }
            catch (IOException)
            {
                if (ownsApplication) throw;
                application.ExitApp();
                try { Process.GetProcessById(processId).WaitForExit(15000); } catch { }
                application = (SldWorks)Activator.CreateInstance(applicationType);
                processId = application.GetProcessID();
                ownsApplication = true;
                previousCommandInProgress = false;
                previousVisible = false;
                foreach (string path in new string[] { assemblyPath, stepPath, reportPath, isometricPath, frontPath, topPath })
                    if (File.Exists(path)) File.Delete(path);
            }

            application.Visible = true;
            application.CommandInProgress = true;
            application.SetUserPreferenceToggle(updateNamePreference, false);
            application.FrameState = (int)swWindowState_e.swWindowMaximized;
            int openErrors = 0;
            int openWarnings = 0;
            model = application.OpenDoc6(
                sourceAssemblyPath,
                (int)swDocumentTypes_e.swDocASSEMBLY,
                (int)swOpenDocOptions_e.swOpenDocOptions_Silent,
                "",
                ref openErrors,
                ref openWarnings);
            if (model == null || openErrors != 0)
                throw new InvalidOperationException("Could not open the frozen v6 assembly. Error=" + openErrors);

            int initialSaveErrors;
            int initialSaveWarnings;
            if (!Save(model, assemblyPath, out initialSaveErrors, out initialSaveWarnings) || initialSaveErrors != 0)
                throw new InvalidOperationException("Could not create the isolated v7 assembly. Error=" + initialSaveErrors);

            AssemblyDoc assembly = (AssemblyDoc)model;
            assembly.ResolveAllLightWeightComponents(true);
            object[] initialComponents = (object[])assembly.GetComponents(true);
            if (initialComponents == null || initialComponents.Length != 12)
                throw new InvalidOperationException("Expected the frozen 12-component v6 source assembly.");

            model.ClearSelection2(true);
            int deleteCount = 0;
            foreach (object entry in initialComponents)
            {
                Component2 component = (Component2)entry;
                string fileName = Path.GetFileName(component.GetPathName());
                if (fileName.Equals("polycamera_concept_v6_mode_a.SLDPRT", StringComparison.OrdinalIgnoreCase) ||
                    fileName.Equals("polycamera_concept_v6_mode_a_accessories.SLDPRT", StringComparison.OrdinalIgnoreCase))
                {
                    component.Select4(true, null, false);
                    deleteCount++;
                }
            }
            if (deleteCount != 2) throw new InvalidOperationException("Could not identify both v6 concept components.");
            if (!model.Extension.DeleteSelection2((int)swDeleteSelectionOptions_e.swDelete_Children))
                throw new InvalidOperationException("Could not remove the v6 concept components from the v7 copy.");
            model.ClearSelection2(true);

            object[] retainedComponents = (object[])assembly.GetComponents(true);
            if (retainedComponents == null || retainedComponents.Length != 10)
                throw new InvalidOperationException("The v7 copy must retain exactly ten v6 OEM components.");

            MathUtility utility = (MathUtility)application.GetMathUtility();
            Component2 stageComponent = null;
            for (int index = 0; index < componentPaths.Length; index++)
            {
                Component2 added = AddFixedComponent(
                    application,
                    model,
                    assembly,
                    utility,
                    componentPaths[index],
                    componentNames[index],
                    vendorTransforms[index] ? VendorData() : IdentityData(),
                    openedParts);
                if (vendorTransforms[index]) stageComponent = added;
            }
            int reactivateErrors = 0;
            if (application.ActivateDoc3(
                model.GetTitle(),
                false,
                (int)swRebuildOnActivation_e.swDontRebuildActiveDoc,
                ref reactivateErrors) == null || reactivateErrors != 0)
                throw new InvalidOperationException("Could not reactivate the v7 assembly after adding components.");
            model.ForceRebuild3(false);

            object[] finalComponents = (object[])assembly.GetComponents(true);
            if (finalComponents == null || finalComponents.Length != 23)
                throw new InvalidOperationException("Expected 23 top-level v7 components, found " +
                    (finalComponents == null ? 0 : finalComponents.Length) + ".");

            List<ComponentRecord> componentRecords = new List<ComponentRecord>();
            HashSet<string> names = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (object entry in finalComponents)
            {
                Component2 component = (Component2)entry;
                if (!names.Add(component.Name2)) throw new InvalidOperationException("Duplicate component name " + component.Name2);
                int bodyCount;
                double[] bounds = GetBoundsMm(utility, component, out bodyCount);
                if (bodyCount == 0 || bounds == null) throw new InvalidOperationException("No solid bodies in " + component.Name2);
                componentRecords.Add(new ComponentRecord
                {
                    Name = component.Name2,
                    Path = Path.GetFileName(component.GetPathName()),
                    BodyCount = bodyCount,
                    BoundsMm = bounds
                });
            }
            if (stageComponent == null) throw new InvalidOperationException("The official Zaber stage component is missing.");

            MathPoint stageTopLocal = (MathPoint)utility.CreatePoint(new double[] { 0.0, 0.05, 0.0 });
            double[] stageTopWorld = (double[])((MathPoint)stageTopLocal.MultiplyTransform(stageComponent.Transform2)).ArrayData;
            double stageAlignmentErrorMm = Math.Sqrt(
                Math.Pow(stageTopWorld[0] * 1000.0, 2.0) +
                Math.Pow(stageTopWorld[1] * 1000.0, 2.0) +
                Math.Pow(stageTopWorld[2] * 1000.0 + 52.0, 2.0));
            if (stageAlignmentErrorMm > 0.001)
                throw new InvalidOperationException("The Zaber table-top datum is misaligned by " + stageAlignmentErrorMm + " mm.");

            List<InterferenceRecord> interferenceRecords = new List<InterferenceRecord>();
            InterferenceDetectionMgr manager = assembly.InterferenceDetectionManager;
            manager.TreatCoincidenceAsInterference = false;
            manager.IncludeMultibodyPartInterferences = false;
            manager.IgnoreHiddenBodies = true;
            object[] interferences = (object[])manager.GetInterferences();
            if (interferences != null)
            {
                foreach (object entry in interferences)
                {
                    Interference interference = (Interference)entry;
                    object[] components = (object[])interference.Components;
                    if (components == null || components.Length < 2) continue;
                    string first = ((Component2)components[0]).Name2;
                    string second = ((Component2)components[1]).Name2;
                    interferenceRecords.Add(new InterferenceRecord
                    {
                        First = first,
                        Second = second,
                        VolumeMm3 = interference.Volume * 1.0e9,
                        Expected = IsExpectedInterference(first, second)
                    });
                }
            }
            manager.Done();
            int unexpectedCount = 0;
            foreach (InterferenceRecord record in interferenceRecords) if (!record.Expected) unexpectedCount++;

            int assemblyErrors;
            int assemblyWarnings;
            if (!Save(model, assemblyPath, out assemblyErrors, out assemblyWarnings) || assemblyErrors != 0)
                throw new InvalidOperationException("Could not save the v7 assembly. Error=" + assemblyErrors);
            int stepErrors;
            int stepWarnings;
            if (!Save(model, stepPath, out stepErrors, out stepWarnings) || stepErrors != 0)
                throw new InvalidOperationException("Could not export the v7 assembly STEP. Error=" + stepErrors);

            int viewActivateErrors = 0;
            if (application.ActivateDoc3(
                model.GetTitle(),
                false,
                (int)swRebuildOnActivation_e.swDontRebuildActiveDoc,
                ref viewActivateErrors) == null || viewActivateErrors != 0)
                throw new InvalidOperationException("Could not activate the v7 assembly for review images.");
            SaveView(model, "*Isometric", (int)swStandardViews_e.swIsometricView, isometricPath);
            SaveView(model, "*Front", (int)swStandardViews_e.swFrontView, frontPath);
            SaveView(model, "*Top", (int)swStandardViews_e.swTopView, topPath);

            string sourceHashAfter = Sha256(sourceAssemblyPath);
            if (!String.Equals(sourceHashBefore, sourceHashAfter, StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException("The frozen v6 source assembly changed during the v7 build.");

            StringBuilder report = new StringBuilder();
            report.AppendLine("{");
            report.AppendLine("  \"design_id\": \"polycamera_concept_v7_mode_a\",");
            report.AppendLine("  \"design_family\": \"polycamera_concept_v7\",");
            report.AppendLine("  \"status\": " + JsonString(unexpectedCount == 0 ? "complete" : "failed_unexpected_interference") + ",");
            report.AppendLine("  \"units\": \"mm\",");
            report.AppendLine("  \"source_v6_sha256_before\": " + JsonString(sourceHashBefore) + ",");
            report.AppendLine("  \"source_v6_sha256_after\": " + JsonString(sourceHashAfter) + ",");
            report.AppendLine("  \"assembly_sha256\": " + JsonString(Sha256(assemblyPath)) + ",");
            report.AppendLine("  \"step_sha256\": " + JsonString(Sha256(stepPath)) + ",");
            report.AppendLine("  \"component_count\": 23,");
            report.AppendLine("  \"retained_v6_oem_component_count\": 10,");
            report.AppendLine("  \"added_v7_component_count\": 13,");
            report.AppendLine("  \"stage_table_top_alignment_error_mm\": " + Number(stageAlignmentErrorMm) + ",");
            report.AppendLine("  \"interference_count\": " + interferenceRecords.Count + ",");
            report.AppendLine("  \"unexpected_interference_count\": " + unexpectedCount + ",");
            report.AppendLine("  \"components\": [");
            for (int index = 0; index < componentRecords.Count; index++)
            {
                ComponentRecord record = componentRecords[index];
                report.AppendLine("    {");
                report.AppendLine("      \"name\": " + JsonString(record.Name) + ",");
                report.AppendLine("      \"path\": " + JsonString(record.Path) + ",");
                report.AppendLine("      \"solid_body_count\": " + record.BodyCount + ",");
                report.Append("      \"bounds_mm\": ");
                AppendArray(report, record.BoundsMm);
                report.AppendLine();
                report.Append("    }");
                report.AppendLine(index + 1 < componentRecords.Count ? "," : "");
            }
            report.AppendLine("  ],");
            report.AppendLine("  \"interferences\": [");
            for (int index = 0; index < interferenceRecords.Count; index++)
            {
                InterferenceRecord record = interferenceRecords[index];
                report.AppendLine("    {");
                report.AppendLine("      \"first_component\": " + JsonString(record.First) + ",");
                report.AppendLine("      \"second_component\": " + JsonString(record.Second) + ",");
                report.AppendLine("      \"volume_mm3\": " + Number(record.VolumeMm3) + ",");
                report.AppendLine("      \"classification\": " + JsonString(record.Expected ? "expected_concept_interface" : "unexpected"));
                report.Append("    }");
                report.AppendLine(index + 1 < interferenceRecords.Count ? "," : "");
            }
            report.AppendLine("  ],");
            report.AppendLine("  \"assembly_saved\": true,");
            report.AppendLine("  \"step_saved\": true,");
            report.AppendLine("  \"review_images_saved\": true,");
            report.AppendLine("  \"manufacturing_status\": \"concept_not_for_fabrication\"");
            report.AppendLine("}");
            File.WriteAllText(reportPath, report.ToString(), new UTF8Encoding(false));
            if (unexpectedCount != 0)
                throw new InvalidOperationException("Detected " + unexpectedCount + " unexpected component interferences.");

            completed = true;
            return "process_id=" + processId + "; owned=" + ownsApplication +
                "; components=23; interferences=" + interferenceRecords.Count +
                "; unexpected=0; stage_alignment_mm=" + Number(stageAlignmentErrorMm);
        }
        finally
        {
            try { application.SetUserPreferenceToggle(updateNamePreference, previousUpdateNamePreference); } catch { }
            if (model != null && (!keepOpen || !completed))
            {
                try { application.CloseDoc(model.GetTitle()); } catch { }
            }
            foreach (string path in openedParts)
            {
                try
                {
                    ModelDoc2 document = (ModelDoc2)application.GetOpenDocumentByName(path);
                    if (document != null) application.CloseDoc(document.GetTitle());
                }
                catch { }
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

if (-not ('PolyCameraV7Assembler' -as [type])) {
    Add-Type -TypeDefinition $source -ReferencedAssemblies @(
        'System.dll',
        'System.Core.dll',
        'System.Security.dll',
        $sldworksInterop,
        $swconstInterop
    )
}

[string[]]$componentPaths = @($componentDefinitions | ForEach-Object { [string]$_.Path })
[string[]]$componentNames = @($componentDefinitions | ForEach-Object { [string]$_.Name })
[bool[]]$vendorTransforms = @($componentDefinitions | ForEach-Object { [bool]$_.VendorTransform })

[PolyCameraV7Assembler]::Run(
    $sourceAssemblyPath,
    $expectedSourceHash,
    $assemblyPath,
    $stepPath,
    $reportPath,
    $isometricPath,
    $frontPath,
    $topPath,
    $componentPaths,
    $componentNames,
    $vendorTransforms,
    $KeepSolidWorksOpen.IsPresent
)
