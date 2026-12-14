param(
    [ValidateSet('mode_a', 'mode_b', 'all')]
    [string]$State = 'all',
    [double]$BoundsToleranceMm = 0.25,
    [double]$DatumToleranceMm = 0.001,
    [double]$AxisToleranceDeg = 0.001
)

$ErrorActionPreference = 'Stop'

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

$cadDirectory = Split-Path -Parent $MyInvocation.MyCommand.Path
$manifestPath = Join-Path $cadDirectory 'polycamera_concept_v6_manifest.json'
$generatorPath = Join-Path $cadDirectory 'generate_polycamera_concept_v6.py'
$importerPath = Join-Path $cadDirectory 'import_polycamera_concept_v6_to_solidworks.ps1'
$assemblyWrapperPath = Join-Path $cadDirectory 'assemble_polycamera_concept_v6.ps1'
$finalizerPath = Join-Path $cadDirectory 'finalize_polycamera_concept_v6_state.ps1'
$genericVerifierPath = Join-Path $cadDirectory 'verify_polycamera_concept_step.ps1'
$stateIds = switch ($State) {
    'mode_a' { @('polycamera_concept_v6_mode_a') }
    'mode_b' { @('polycamera_concept_v6_mode_b') }
    default { @('polycamera_concept_v6_mode_a', 'polycamera_concept_v6_mode_b') }
}
$stepBaselines = @{
    'polycamera_concept_v6_mode_a' = @{
        SolidBodyCount = 287
        BoundsMm = @(-358.25, -358.25, -188.0, 358.25, 358.25, 378.0)
    }
    'polycamera_concept_v6_mode_b' = @{
        SolidBodyCount = 291
        BoundsMm = @(-358.25, -358.25, -188.0, 358.25, 358.25, 434.0)
    }
}

foreach ($path in @(
    $manifestPath,
    $generatorPath,
    $importerPath,
    $assemblyWrapperPath,
    $finalizerPath,
    $genericVerifierPath
)) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Required v6 verification input is missing: $path"
    }
}

$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
if ($manifest.design_family -ne 'polycamera_concept_v6' -or
    [int]$manifest.physical_camera_quantity -ne 1) {
    throw 'The v6 manifest is not valid for STEP verification.'
}

$commonStructureSignature = $null
foreach ($designId in $stateIds) {
    $configPath = Join-Path $cadDirectory "$designId.json"
    $accessoryConfigPath = Join-Path $cadDirectory "${designId}_accessories.json"
    $generationReportPath = Join-Path $cadDirectory "${designId}_generation_report.json"
    $structurePath = Join-Path $cadDirectory "$designId.SLDPRT"
    $accessoryPath = Join-Path $cadDirectory "${designId}_accessories.SLDPRT"
    $assemblyPath = Join-Path $cadDirectory "${designId}_assembly.SLDASM"
    $stepPath = Join-Path $cadDirectory "${designId}_assembly.step"
    $assemblyReportPath = Join-Path $cadDirectory "${designId}_assembly_report.json"

    $stateInputs = @(
        $configPath,
        $accessoryConfigPath,
        $generationReportPath,
        $structurePath,
        $accessoryPath,
        $assemblyPath,
        $stepPath,
        $assemblyReportPath
    )
    foreach ($path in $stateInputs) {
        if (-not (Test-Path -LiteralPath $path)) {
            throw "Required v6 state verification input is missing: $path"
        }
    }

    $config = Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json
    $generationReport = Get-Content -LiteralPath $generationReportPath -Raw | ConvertFrom-Json
    $assemblyReport = Get-Content -LiteralPath $assemblyReportPath -Raw | ConvertFrom-Json
    if ($config.design_id -ne $designId -or
        $generationReport.design_id -ne $designId -or
        $generationReport.status -ne 'complete' -or
        $assemblyReport.design_id -ne $designId -or
        $assemblyReport.design_family -ne 'polycamera_concept_v6' -or
        $assemblyReport.status -ne 'complete' -or
        [int]$assemblyReport.component_count -ne 12 -or
        [int]$assemblyReport.interference_count -ne 0 -or
        [int]$assemblyReport.physical_camera_quantity -ne 1 -or
        -not $assemblyReport.assembly_saved -or
        -not $assemblyReport.step_saved) {
        throw "The authoritative v6 reports are not complete for $designId."
    }

    $expectedMode = if ($designId.EndsWith('mode_a')) { 'mode_a_nearfield' } else { 'mode_b_remote' }
    if ($config.active_mode -ne $expectedMode -or
        $generationReport.mode_id -ne $expectedMode -or
        $assemblyReport.mode_id -ne $expectedMode -or
        $assemblyReport.station_id -ne $config.active_station_id -or
        $assemblyReport.physical_camera_id -ne $manifest.physical_camera_id) {
        throw "The v6 mode/station inventory is inconsistent for $designId."
    }

    foreach ($check in $generationReport.v6_checks.PSObject.Properties) {
        if (-not [bool]$check.Value) {
            throw "The generation check '$($check.Name)' failed for $designId."
        }
    }
    $signature = [string]$generationReport.common_structure_signature_sha256
    if ([string]::IsNullOrWhiteSpace($signature)) {
        throw "The common structure signature is missing for $designId."
    }
    if ($null -eq $commonStructureSignature) {
        $commonStructureSignature = $signature
    } elseif ($commonStructureSignature -ne $signature) {
        throw 'The mode A and mode B common structure signatures differ.'
    }

    $datumPairs = @(
        @{ Name = 'camera interface'; Actual = @($assemblyReport.camera_interface_center_mm); Expected = @($generationReport.optical_datums.camera_interface_center_mm) },
        @{ Name = 'camera C-mount'; Actual = @($assemblyReport.camera_c_mount_target_mm); Expected = @($generationReport.optical_datums.camera_c_mount_target_mm) },
        @{ Name = 'camera view axis'; Actual = @($assemblyReport.camera_view_axis_world); Expected = @($generationReport.optical_datums.camera_view_axis_world) },
        @{ Name = 'lens front'; Actual = @($assemblyReport.lens_front_mm); Expected = @($generationReport.optical_datums.lens_front_mm) },
        @{ Name = 'ring front'; Actual = @($assemblyReport.ring_front_target_mm); Expected = @($generationReport.optical_datums.ring_front_target_mm) }
    )
    foreach ($pair in $datumPairs) {
        Assert-VectorClose -Name "$designId $($pair.Name)" -Actual $pair.Actual -Expected $pair.Expected -Tolerance $DatumToleranceMm
    }

    $components = @($assemblyReport.components)
    if ($components.Count -ne 12) {
        throw "The component record count is not 12 for $designId."
    }
    $cameraFileName = Split-Path -Leaf ([string]$config.vendor_camera_part)
    if (@($components | Where-Object { $_.path -eq $cameraFileName }).Count -ne 1 -or
        @($components | Where-Object { $_.path -eq "${designId}_accessories.SLDPRT" }).Count -ne 1) {
        throw "The state does not contain exactly one camera and one accessory part for $designId."
    }

    $sourceBodyCount = 0
    $assemblyBounds = @(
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
            throw "A component has no valid bounds in $designId."
        }
        for ($axis = 0; $axis -lt 3; $axis++) {
            $assemblyBounds[$axis] = [Math]::Min($assemblyBounds[$axis], [double]$component.bounds_mm[$axis])
            $assemblyBounds[$axis + 3] = [Math]::Max($assemblyBounds[$axis + 3], [double]$component.bounds_mm[$axis + 3])
        }
        if ($null -ne $component.datum_alignment_error_mm -and
            [double]$component.datum_alignment_error_mm -gt $DatumToleranceMm) {
            throw "A component datum exceeds tolerance in $designId."
        }
        if ($null -ne $component.optical_axis_error_deg -and
            [double]$component.optical_axis_error_deg -gt $AxisToleranceDeg) {
            throw "A component optical axis exceeds tolerance in $designId."
        }
    }
    $baseline = $stepBaselines[$designId]
    $expectedBodyCount = [int]$baseline.SolidBodyCount
    [double[]]$expectedBounds = @($baseline.BoundsMm | ForEach-Object { [double]$_ })
    Assert-VectorClose `
        -Name "$designId authoritative assembly bounds" `
        -Actual $assemblyBounds `
        -Expected $expectedBounds `
        -Tolerance $BoundsToleranceMm
    # SolidWorks' neutral re-import body count is a frozen regression value and is not the source-component sum.
    if ($expectedBodyCount - $sourceBodyCount -ne 4) {
        throw "The source-to-STEP body-count relationship changed for $designId."
    }

    $stepInfluences = @(
        $manifestPath,
        $generatorPath,
        $importerPath,
        $assemblyWrapperPath,
        $finalizerPath,
        $configPath,
        $accessoryConfigPath,
        $generationReportPath,
        $structurePath,
        $accessoryPath,
        ([IO.Path]::GetFullPath((Join-Path $cadDirectory ([string]$config.vendor_camera_part)))),
        ([IO.Path]::GetFullPath((Join-Path $cadDirectory ([string]$config.vendor_ring_part)))),
        ([IO.Path]::GetFullPath((Join-Path $cadDirectory ([string]$config.vendor_spot_head_part)))),
        ([IO.Path]::GetFullPath((Join-Path $cadDirectory ([string]$config.vendor_spot_controller_part))))
    )
    foreach ($path in $stepInfluences) {
        if (-not (Test-Path -LiteralPath $path)) {
            throw "A v6 STEP influence is missing: $path"
        }
        if ((Get-Item -LiteralPath $stepPath).LastWriteTimeUtc -lt
            (Get-Item -LiteralPath $path).LastWriteTimeUtc) {
            throw "The v6 assembly STEP is stale relative to: $path"
        }
    }
    if ((Get-Item -LiteralPath $assemblyReportPath).LastWriteTimeUtc -lt
        (Get-Item -LiteralPath $stepPath).LastWriteTimeUtc) {
        throw "The v6 assembly report is older than the STEP for $designId."
    }

    & $genericVerifierPath `
        -DesignId $designId `
        -ExpectedSolidBodyCount $expectedBodyCount `
        -ExpectedBoundsMm $expectedBounds `
        -BoundsToleranceMm $BoundsToleranceMm
    if (-not $?) {
        throw "The STEP back-read verifier failed for $designId."
    }
    Write-Output "v6 STEP verified: design=$designId; bodies=$expectedBodyCount; signature=$signature"
}
