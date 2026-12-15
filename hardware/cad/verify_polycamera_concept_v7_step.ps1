param(
    [int]$ExpectedSolidBodyCount = 354,
    [double[]]$ExpectedBoundsMm = @(-358.25, -358.25, -188.0, 358.25, 358.25, 378.0),
    [double]$BoundsToleranceMm = 0.25
)

$ErrorActionPreference = 'Stop'

function Get-Sha256 {
    param([string]$Path)

    $stream = [IO.File]::Open(
        $Path,
        [IO.FileMode]::Open,
        [IO.FileAccess]::Read,
        [IO.FileShare]::ReadWrite)
    try {
        $digest = [Security.Cryptography.SHA256]::Create()
        try {
            return (($digest.ComputeHash($stream) | ForEach-Object { $_.ToString('x2') }) -join '')
        } finally {
            $digest.Dispose()
        }
    } finally {
        $stream.Dispose()
    }
}

function Assert-VectorClose {
    param(
        [string]$Name,
        [object[]]$Actual,
        [object[]]$Expected,
        [double]$Tolerance
    )

    if ($Actual.Count -ne $Expected.Count) {
        throw "$Name has the wrong number of values."
    }
    for ($index = 0; $index -lt $Actual.Count; $index++) {
        if ([Math]::Abs([double]$Actual[$index] - [double]$Expected[$index]) -gt $Tolerance) {
            throw "$Name differs at index $index."
        }
    }
}

function Write-VerificationReport {
    param(
        [string]$Path,
        [object]$Report
    )

    $json = $Report | ConvertTo-Json -Depth 8
    [IO.File]::WriteAllText($Path, "$json`n", [Text.UTF8Encoding]::new($false))
}

$cadDirectory = Split-Path -Parent $MyInvocation.MyCommand.Path
$designId = 'polycamera_concept_v7_mode_a'
$stepPath = Join-Path $cadDirectory "${designId}_assembly.step"
$assemblyPath = Join-Path $cadDirectory "${designId}_assembly.SLDASM"
$reportPath = Join-Path $cadDirectory "${designId}_step_verification.json"
$assemblyReportPath = Join-Path $cadDirectory "${designId}_assembly_report.json"
$generationReportPath = Join-Path $cadDirectory "${designId}_generation_report.json"
$configPath = Join-Path $cadDirectory "$designId.json"
$manifestPath = Join-Path $cadDirectory 'polycamera_concept_v7_manifest.json'
$generatorPath = Join-Path $cadDirectory 'generate_polycamera_concept_v7.py'
$legacyGeneratorPath = Join-Path $cadDirectory 'generate_polycamera_concept_v1.py'
$v6GeneratorPath = Join-Path $cadDirectory 'generate_polycamera_concept_v6.py'
$importerPath = Join-Path $cadDirectory 'import_polycamera_concept_v7_to_solidworks.ps1'
$genericImporterPath = Join-Path $cadDirectory 'import_polycamera_concept_v1_to_solidworks.ps1'
$vendorImporterPath = Join-Path $cadDirectory 'import_zaber_xrst120_to_solidworks.ps1'
$assemblerPath = Join-Path $cadDirectory 'assemble_polycamera_concept_v7.ps1'
$solidWorksDirectory = 'C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\api\redist'
$sldworksInterop = Join-Path $solidWorksDirectory 'SolidWorks.Interop.sldworks.dll'
$swconstInterop = Join-Path $solidWorksDirectory 'SolidWorks.Interop.swconst.dll'

Write-VerificationReport -Path $reportPath -Report ([ordered]@{
    source = "${designId}_assembly.step"
    status = 'verification_not_completed'
    passed = $false
})

foreach ($path in @(
    $stepPath,
    $assemblyPath,
    $assemblyReportPath,
    $generationReportPath,
    $configPath,
    $manifestPath,
    $generatorPath,
    $legacyGeneratorPath,
    $v6GeneratorPath,
    $importerPath,
    $genericImporterPath,
    $vendorImporterPath,
    $assemblerPath,
    $sldworksInterop,
    $swconstInterop
)) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Required v7 verification input is missing: $path"
    }
}

$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
$config = Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json
$generationReport = Get-Content -LiteralPath $generationReportPath -Raw | ConvertFrom-Json
$assemblyReport = Get-Content -LiteralPath $assemblyReportPath -Raw | ConvertFrom-Json

if ($manifest.design_family -ne 'polycamera_concept_v7' -or
    $manifest.authoritative_state -ne $designId -or
    $manifest.scope_change.decision -ne 'formal_motorized_turntable' -or
    $manifest.scope_change.selected_stage -ne 'Zaber X-RST120AK-DE50' -or
    $manifest.scope_change.mode_b_status -ne 'unchanged_v6_reference_only' -or
    @($manifest.custom_component_ids).Count -ne 12 -or
    @($manifest.component_files.PSObject.Properties).Count -ne 13 -or
    @($manifest.retained_oem_files_sha256.PSObject.Properties).Count -ne 4) {
    throw 'The v7 manifest is not valid for modular STEP verification.'
}
if ($config.design_id -ne $designId -or
    $config.design_family -ne 'polycamera_concept_v7' -or
    $config.turntable_model -ne 'X-RST120AK-DE50' -or
    [double]$config.required_absolute_station_error_deg -ne 0.05 -or
    [double]$config.index_increment_deg -ne 45.0 -or
    [int]$config.index_station_count -ne 8) {
    throw 'The v7 configuration is inconsistent with the selected indexing baseline.'
}
$baseConfigPath = [IO.Path]::GetFullPath((Join-Path $cadDirectory ([string]$config.base_config)))
if (-not (Test-Path -LiteralPath $baseConfigPath)) {
    throw "The v7 base configuration is missing: $baseConfigPath"
}
$baseConfig = Get-Content -LiteralPath $baseConfigPath -Raw | ConvertFrom-Json
$configuredOemPaths = @(
    [string]$baseConfig.vendor_camera_part,
    [string]$baseConfig.vendor_ring_part,
    [string]$baseConfig.vendor_spot_head_part,
    [string]$baseConfig.vendor_spot_controller_part
)
foreach ($relativePath in $configuredOemPaths) {
    if ($null -eq $manifest.retained_oem_files_sha256.PSObject.Properties[$relativePath]) {
        throw "The v7 manifest does not freeze the inherited OEM part: $relativePath"
    }
}
if ($generationReport.design_id -ne $designId -or $generationReport.status -ne 'complete') {
    throw 'The v7 generation report is not complete.'
}
foreach ($check in $generationReport.checks.PSObject.Properties) {
    if (-not [bool]$check.Value) {
        throw "The v7 generation check '$($check.Name)' failed."
    }
}
$generationSourcePaths = @(
    $configPath,
    $baseConfigPath,
    $manifestPath,
    $generatorPath,
    $legacyGeneratorPath,
    $v6GeneratorPath
)
foreach ($path in $generationSourcePaths) {
    $name = Split-Path -Leaf $path
    $recordedHash = [string]$generationReport.source_dependencies_sha256.$name
    if ([string]::IsNullOrWhiteSpace($recordedHash) -or (Get-Sha256 -Path $path) -ne $recordedHash) {
        throw "The v7 generation dependency hash changed: $path"
    }
}
if ($assemblyReport.design_id -ne $designId -or
    $assemblyReport.design_family -ne 'polycamera_concept_v7' -or
    $assemblyReport.status -ne 'complete' -or
    [int]$assemblyReport.component_count -ne 23 -or
    [int]$assemblyReport.retained_v6_oem_component_count -ne 10 -or
    [int]$assemblyReport.added_v7_component_count -ne 13 -or
    [int]$assemblyReport.unexpected_interference_count -ne 0 -or
    [double]$assemblyReport.stage_table_top_alignment_error_mm -gt 0.001 -or
    -not $assemblyReport.assembly_saved -or
    -not $assemblyReport.step_saved) {
    throw 'The authoritative v7 assembly report is not complete and successful.'
}

$components = @($assemblyReport.components)
if ($components.Count -ne 23) {
    throw 'The v7 component record count is not 23.'
}
$componentPaths = @()
foreach ($entry in $manifest.component_files.PSObject.Properties) {
    $partPath = [IO.Path]::GetFullPath((Join-Path $cadDirectory ([string]$entry.Value)))
    if (-not (Test-Path -LiteralPath $partPath)) {
        throw "A manifest component is missing: $partPath"
    }
    $partName = Split-Path -Leaf $partPath
    if (@($components | Where-Object { $_.path -eq $partName }).Count -ne 1) {
        throw "The v7 assembly does not contain exactly one manifest component: $partName"
    }
    $componentPaths += $partPath
}

$sourceBodyCount = 0
$sourceBoundsMm = @(
    [double]::PositiveInfinity,
    [double]::PositiveInfinity,
    [double]::PositiveInfinity,
    [double]::NegativeInfinity,
    [double]::NegativeInfinity,
    [double]::NegativeInfinity
)
foreach ($component in $components) {
    $sourceBodyCount += [int]$component.solid_body_count
    if ($null -eq $component.bounds_mm -or @($component.bounds_mm).Count -ne 6) {
        throw "A v7 component has invalid bounds: $($component.name)"
    }
    for ($axis = 0; $axis -lt 3; $axis++) {
        $sourceBoundsMm[$axis] = [Math]::Min($sourceBoundsMm[$axis], [double]$component.bounds_mm[$axis])
        $sourceBoundsMm[$axis + 3] = [Math]::Max($sourceBoundsMm[$axis + 3], [double]$component.bounds_mm[$axis + 3])
    }
}
if ($sourceBodyCount -ne 350 -or $ExpectedSolidBodyCount - $sourceBodyCount -ne 4) {
    throw 'The v7 source-to-STEP body-count relationship changed.'
}
Assert-VectorClose `
    -Name 'v7 authoritative assembly bounds' `
    -Actual $sourceBoundsMm `
    -Expected $ExpectedBoundsMm `
    -Tolerance $BoundsToleranceMm

$interferences = @($assemblyReport.interferences)
if ($interferences.Count -ne [int]$assemblyReport.interference_count) {
    throw 'The v7 interference inventory count is inconsistent.'
}
foreach ($interference in $interferences) {
    if ($interference.classification -ne 'expected_concept_interface') {
        throw 'The v7 assembly contains an unreviewed interference classification.'
    }
}

$frozenPaths = @()
foreach ($entry in $manifest.v6_frozen_baseline.files_sha256.PSObject.Properties) {
    $frozenPath = Join-Path $cadDirectory $entry.Name
    if (-not (Test-Path -LiteralPath $frozenPath)) {
        throw "A frozen v6 source is missing: $frozenPath"
    }
    if ((Get-Sha256 -Path $frozenPath) -ne ([string]$entry.Value).ToLowerInvariant()) {
        throw "A frozen v6 source hash changed: $($entry.Name)"
    }
    $frozenPaths += $frozenPath
}
$oemPaths = @()
foreach ($entry in $manifest.retained_oem_files_sha256.PSObject.Properties) {
    $oemPath = [IO.Path]::GetFullPath((Join-Path $cadDirectory $entry.Name))
    if (-not (Test-Path -LiteralPath $oemPath)) {
        throw "A retained OEM part is missing: $oemPath"
    }
    if ((Get-Sha256 -Path $oemPath) -ne ([string]$entry.Value).ToLowerInvariant()) {
        throw "A retained OEM part hash changed: $($entry.Name)"
    }
    $oemPaths += $oemPath
}
$frozenAssemblyHash = [string]$manifest.v6_frozen_baseline.files_sha256.'polycamera_concept_v6_mode_a_assembly.SLDASM'
if ($assemblyReport.source_v6_sha256_before -ne $frozenAssemblyHash -or
    $assemblyReport.source_v6_sha256_after -ne $frozenAssemblyHash) {
    throw 'The v7 assembly report does not preserve the frozen v6 source hash.'
}

$vendorStepPath = [IO.Path]::GetFullPath((Join-Path $cadDirectory ([string]$manifest.vendor_stage.source_step)))
if (-not (Test-Path -LiteralPath $vendorStepPath) -or
    (Get-Sha256 -Path $vendorStepPath) -ne ([string]$manifest.vendor_stage.source_step_sha256).ToLowerInvariant()) {
    throw 'The official Zaber STEP is missing or has the wrong hash.'
}

$actualAssemblyHash = Get-Sha256 -Path $assemblyPath
$actualStepHash = Get-Sha256 -Path $stepPath
if ($actualAssemblyHash -ne ([string]$assemblyReport.assembly_sha256).ToLowerInvariant()) {
    throw 'The v7 SLDASM hash does not match the assembly report.'
}
if ($actualStepHash -ne ([string]$assemblyReport.step_sha256).ToLowerInvariant()) {
    throw 'The v7 assembly STEP hash does not match the assembly report.'
}

$stepTimestamp = (Get-Item -LiteralPath $stepPath).LastWriteTimeUtc
$influencePaths = @(
    $manifestPath,
    $configPath,
    $baseConfigPath,
    $generationReportPath,
    $generatorPath,
    $legacyGeneratorPath,
    $v6GeneratorPath,
    $importerPath,
    $genericImporterPath,
    $vendorImporterPath,
    $assemblerPath,
    $vendorStepPath
) + $frozenPaths + $oemPaths + $componentPaths
foreach ($path in $influencePaths) {
    if ($stepTimestamp -lt (Get-Item -LiteralPath $path).LastWriteTimeUtc) {
        throw "The v7 assembly STEP is stale relative to: $path"
    }
}
if ($stepTimestamp -lt (Get-Item -LiteralPath $assemblyPath).LastWriteTimeUtc) {
    throw 'The v7 assembly STEP is older than the SLDASM.'
}
if ((Get-Item -LiteralPath $assemblyReportPath).LastWriteTimeUtc -lt $stepTimestamp) {
    throw 'The v7 assembly report is older than the STEP.'
}

[void][Reflection.Assembly]::LoadFrom($sldworksInterop)
[void][Reflection.Assembly]::LoadFrom($swconstInterop)

$source = @'
using System;
using System.Runtime.InteropServices;
using SolidWorks.Interop.sldworks;
using SolidWorks.Interop.swconst;

public sealed class PolyCameraV7StepResult
{
    public int LoadErrors;
    public int DocumentType;
    public int SolidBodyCount;
    public double[] BoundsMm;
    public string SolidWorksRevision;
}

public static class PolyCameraV7StepVerification
{
    public static PolyCameraV7StepResult Run(string stepPath)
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
            if (applicationType == null)
                throw new InvalidOperationException("SolidWorks COM registration was not found.");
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
        PolyCameraV7StepResult result = new PolyCameraV7StepResult();
        result.BoundsMm = new double[]
        {
            double.PositiveInfinity, double.PositiveInfinity, double.PositiveInfinity,
            double.NegativeInfinity, double.NegativeInfinity, double.NegativeInfinity
        };

        try
        {
            if (application.GetOpenDocumentByName(stepPath) != null)
                throw new InvalidOperationException("Close the v7 STEP in SolidWorks before verification: " + stepPath);

            application.SetUserPreferenceToggle(interconnectPreference, false);
            application.SetUserPreferenceToggle(multibodyPreference, true);
            application.SetUserPreferenceIntegerValue(
                mappingPreference,
                (int)swImportNeutralAssemblyStructureMapping_e.swImportNeutralAssemblyStructureMapping_MultibodyPart);
            application.CommandInProgress = true;

            int loadErrors = 0;
            object importData = application.GetImportFileData(stepPath);
            model = application.LoadFile4(stepPath, "", importData, ref loadErrors);
            if (model == null)
                throw new InvalidOperationException("SolidWorks could not re-import the v7 assembly STEP. Error=" + loadErrors);

            result.LoadErrors = loadErrors;
            result.DocumentType = model.GetType();
            result.SolidWorksRevision = application.RevisionNumber();
            if (result.DocumentType != (int)swDocumentTypes_e.swDocPART)
                return result;

            PartDoc part = (PartDoc)model;
            object[] bodies = (object[])part.GetBodies2((int)swBodyType_e.swSolidBody, false);
            result.SolidBodyCount = bodies == null ? 0 : bodies.Length;
            if (bodies != null)
            {
                foreach (object entry in bodies)
                {
                    double[] bodyBounds = (double[])((Body2)entry).GetBodyBox();
                    for (int axis = 0; axis < 3; axis++)
                    {
                        result.BoundsMm[axis] = Math.Min(result.BoundsMm[axis], bodyBounds[axis] * 1000.0);
                        result.BoundsMm[axis + 3] = Math.Max(result.BoundsMm[axis + 3], bodyBounds[axis + 3] * 1000.0);
                    }
                }
            }
            return result;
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
                    if (model != null) application.CloseDoc(model.GetTitle());
                }
                finally
                {
                    if (startedApplication) application.ExitApp();
                }
            }
        }
    }
}
'@

if (-not ('PolyCameraV7StepVerification' -as [type])) {
    Add-Type -TypeDefinition $source -ReferencedAssemblies @(
        'System.dll',
        $sldworksInterop,
        $swconstInterop
    )
}

$result = [PolyCameraV7StepVerification]::Run($stepPath)
[double[]]$actualBoundsMm = @($result.BoundsMm | ForEach-Object { [double]$_ })
$maximumBoundsErrorMm = 0.0
for ($index = 0; $index -lt $ExpectedBoundsMm.Count; $index++) {
    $maximumBoundsErrorMm = [Math]::Max(
        $maximumBoundsErrorMm,
        [Math]::Abs($actualBoundsMm[$index] - [double]$ExpectedBoundsMm[$index]))
}
$checks = [ordered]@{
    source_metadata_valid = $true
    frozen_v6_hashes_match = $true
    retained_oem_hashes_match = $true
    generation_dependency_hashes_match = $true
    official_vendor_step_hash_matches = $true
    assembly_hash_matches = $true
    step_hash_matches = $true
    component_inventory_valid = $true
    generation_checks_pass = $true
    source_bounds_match = $true
    neutral_import_load_clean = ([int]$result.LoadErrors -eq 0)
    neutral_import_is_multibody_part = ([int]$result.DocumentType -eq 1)
    neutral_import_body_count_matches = ([int]$result.SolidBodyCount -eq $ExpectedSolidBodyCount)
    neutral_import_bounds_match = ($maximumBoundsErrorMm -le $BoundsToleranceMm)
}
$passed = -not (@($checks.Values | Where-Object { -not $_ }).Count)
$finalReport = [ordered]@{
    schema_version = 1
    source = "${designId}_assembly.step"
    status = 'complete'
    generated_utc = [DateTime]::UtcNow.ToString('o')
    units = 'mm'
    solidworks_revision = [string]$result.SolidWorksRevision
    load_errors = [int]$result.LoadErrors
    imported_document_type = [int]$result.DocumentType
    source_component_count = $components.Count
    source_solid_body_count = $sourceBodyCount
    solid_body_count = [int]$result.SolidBodyCount
    expected_solid_body_count = $ExpectedSolidBodyCount
    bounds_mm = @($actualBoundsMm | ForEach-Object { [Math]::Round($_, 6) })
    expected_bounds_mm = @($ExpectedBoundsMm)
    maximum_bounds_error_mm = [Math]::Round($maximumBoundsErrorMm, 6)
    bounds_tolerance_mm = $BoundsToleranceMm
    assembly_sha256 = $actualAssemblyHash
    step_sha256 = $actualStepHash
    interference_count = [int]$assemblyReport.interference_count
    unexpected_interference_count = [int]$assemblyReport.unexpected_interference_count
    manufacturing_status = [string]$assemblyReport.manufacturing_status
    checks = $checks
    passed = $passed
}
Write-VerificationReport -Path $reportPath -Report $finalReport
if (-not $passed) {
    throw "V7 STEP verification failed. See $reportPath"
}

Write-Output "v7 STEP verified: bodies=$($result.SolidBodyCount); maxBoundsErrorMm=$maximumBoundsErrorMm; report=$reportPath"
