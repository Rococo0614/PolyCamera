param(
    [switch]$KeepSolidWorksOpen
)

$ErrorActionPreference = 'Stop'

$cadDirectory = Split-Path -Parent $MyInvocation.MyCommand.Path
$generatorPath = Join-Path $cadDirectory 'generate_polycamera_concept_v7.py'
$legacyGeneratorPath = Join-Path $cadDirectory 'generate_polycamera_concept_v1.py'
$v6GeneratorPath = Join-Path $cadDirectory 'generate_polycamera_concept_v6.py'
$configPath = Join-Path $cadDirectory 'polycamera_concept_v7_mode_a.json'
$manifestPath = Join-Path $cadDirectory 'polycamera_concept_v7_manifest.json'
$reportPath = Join-Path $cadDirectory 'polycamera_concept_v7_mode_a_generation_report.json'
$genericImporter = Join-Path $cadDirectory 'import_polycamera_concept_v1_to_solidworks.ps1'
$vendorImporter = Join-Path $cadDirectory 'import_zaber_xrst120_to_solidworks.ps1'
$vendorStep = Join-Path $cadDirectory 'vendor\Zaber\X-RST120AK-DE50.step'
$vendorPart = Join-Path $cadDirectory 'vendor\Zaber\X-RST120AK-DE50.SLDPRT'
$componentIds = @(
    'polycamera_v7_frame_base',
    'polycamera_v7_frame_optical_dome',
    'polycamera_v7_camera_receivers',
    'polycamera_v7_light_gimbals',
    'polycamera_v7_controller_panels',
    'polycamera_v7_mode_a_accessories',
    'polycamera_v7_turntable_base_adapter',
    'polycamera_v7_turntable_load_plate',
    'polycamera_v7_turntable_locators',
    'polycamera_v7_fasteners_turntable_base_m6',
    'polycamera_v7_fasteners_load_plate_m6',
    'polycamera_v7_fasteners_adapter_frame_m8'
)

foreach ($path in @(
    $generatorPath,
    $legacyGeneratorPath,
    $v6GeneratorPath,
    $configPath,
    $manifestPath,
    $genericImporter,
    $vendorImporter
)) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Required v7 import input is missing: $path"
    }
}

if (-not (Test-Path -LiteralPath $vendorStep) -or
    -not (Test-Path -LiteralPath $vendorPart) -or
    (Get-Item -LiteralPath $vendorPart).LastWriteTimeUtc -lt (Get-Item -LiteralPath $vendorStep).LastWriteTimeUtc -or
    (Get-Item -LiteralPath $vendorPart).LastWriteTimeUtc -lt (Get-Item -LiteralPath $vendorImporter).LastWriteTimeUtc) {
    & $vendorImporter
    if (-not $?) {
        throw 'The official Zaber STEP import failed.'
    }
}

if (-not (Test-Path -LiteralPath $reportPath)) {
    throw "Generate the v7 custom meshes before importing them: $reportPath"
}
$report = Get-Content -LiteralPath $reportPath -Raw | ConvertFrom-Json
if ($report.design_id -ne 'polycamera_concept_v7_mode_a' -or $report.status -ne 'complete') {
    throw 'The v7 generation report is not complete.'
}
$config = Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json
$baseConfigPath = [IO.Path]::GetFullPath((Join-Path $cadDirectory ([string]$config.base_config)))
if (-not (Test-Path -LiteralPath $baseConfigPath)) {
    throw "The v7 base configuration is missing: $baseConfigPath"
}
$generationSources = @(
    $generatorPath,
    $legacyGeneratorPath,
    $v6GeneratorPath,
    $configPath,
    $baseConfigPath,
    $manifestPath
)
foreach ($source in $generationSources) {
    if ((Get-Item -LiteralPath $reportPath).LastWriteTimeUtc -lt (Get-Item -LiteralPath $source).LastWriteTimeUtc) {
        throw "The v7 generation report is stale relative to $source"
    }
    $sourceName = Split-Path -Leaf $source
    $expectedHash = [string]$report.source_dependencies_sha256.$sourceName
    $actualHash = (Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash.ToLowerInvariant()
    if ([string]::IsNullOrWhiteSpace($expectedHash) -or $actualHash -ne $expectedHash) {
        throw "The v7 generation source hash changed: $source"
    }
}

for ($index = 0; $index -lt $componentIds.Count; $index++) {
    $componentId = $componentIds[$index]
    $stlPath = Join-Path $cadDirectory "$componentId.stl"
    foreach ($path in @($stlPath, $reportPath)) {
        if (-not (Test-Path -LiteralPath $path)) {
            throw "Required v7 component input is missing: $path"
        }
    }
    foreach ($source in $generationSources) {
        if ((Get-Item -LiteralPath $stlPath).LastWriteTimeUtc -lt (Get-Item -LiteralPath $source).LastWriteTimeUtc) {
            throw "The v7 component mesh is stale: $stlPath"
        }
    }
    $keepOpen = $KeepSolidWorksOpen.IsPresent -and $index -eq $componentIds.Count - 1
    & $genericImporter -DesignId $componentId -KeepSolidWorksOpen:$keepOpen
    if (-not $?) {
        throw "The SolidWorks import failed for $componentId."
    }
    [GC]::Collect()
    [GC]::WaitForPendingFinalizers()
    if ($index -lt $componentIds.Count - 1) {
        Start-Sleep -Milliseconds 1000
    }
}
