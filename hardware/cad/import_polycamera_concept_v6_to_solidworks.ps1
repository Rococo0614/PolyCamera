param(
    [ValidateSet('mode_a', 'mode_b', 'all')]
    [string]$State = 'all',
    [switch]$KeepSolidWorksOpen
)

$ErrorActionPreference = 'Stop'

$cadDirectory = Split-Path -Parent $MyInvocation.MyCommand.Path
$v6Generator = Join-Path $cadDirectory 'generate_polycamera_concept_v6.py'
$manifestPath = Join-Path $cadDirectory 'polycamera_concept_v6_manifest.json'
$genericImporter = Join-Path $cadDirectory 'import_polycamera_concept_v1_to_solidworks.ps1'
$stateIds = switch ($State) {
    'mode_a' { @('polycamera_concept_v6_mode_a') }
    'mode_b' { @('polycamera_concept_v6_mode_b') }
    default { @('polycamera_concept_v6_mode_a', 'polycamera_concept_v6_mode_b') }
}

foreach ($path in @($v6Generator, $manifestPath, $genericImporter)) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Required v6 import input is missing: $path"
    }
}

$commonStructureSignature = $null
foreach ($designId in $stateIds) {
    $configPath = Join-Path $cadDirectory "$designId.json"
    $stlPath = Join-Path $cadDirectory "$designId.stl"
    $reportPath = Join-Path $cadDirectory "${designId}_generation_report.json"
    $accessoryId = "${designId}_accessories"
    $accessoryConfigPath = Join-Path $cadDirectory "$accessoryId.json"
    $accessoryStlPath = Join-Path $cadDirectory "$accessoryId.stl"
    foreach ($path in @($configPath, $stlPath, $reportPath, $accessoryConfigPath, $accessoryStlPath)) {
        if (-not (Test-Path -LiteralPath $path)) {
            throw "Required v6 state input is missing: $path"
        }
    }

    $config = Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json
    $report = Get-Content -LiteralPath $reportPath -Raw | ConvertFrom-Json
    if ($config.design_id -ne $designId -or $report.design_id -ne $designId -or $report.status -ne 'complete') {
        throw "The v6 state configuration/report is not complete for $designId."
    }
    if ($report.physical_camera_quantity -ne 1) {
        throw "The v6 report must declare exactly one physical camera for $designId."
    }
    if ($null -eq $commonStructureSignature) {
        $commonStructureSignature = [string]$report.common_structure_signature_sha256
    } elseif ($commonStructureSignature -ne [string]$report.common_structure_signature_sha256) {
        throw 'The mode A and mode B common structure signatures differ.'
    }

    foreach ($artifact in @($stlPath, $accessoryStlPath, $reportPath)) {
        if ((Get-Item -LiteralPath $artifact).LastWriteTimeUtc -lt
            (Get-Item -LiteralPath $v6Generator).LastWriteTimeUtc -or
            (Get-Item -LiteralPath $artifact).LastWriteTimeUtc -lt
            (Get-Item -LiteralPath $manifestPath).LastWriteTimeUtc -or
            (Get-Item -LiteralPath $artifact).LastWriteTimeUtc -lt
            (Get-Item -LiteralPath $configPath).LastWriteTimeUtc) {
            throw "The v6 artifact is stale and must be regenerated: $artifact"
        }
    }

    & $genericImporter -DesignId $designId -KeepSolidWorksOpen:$KeepSolidWorksOpen.IsPresent
    if (-not $?) {
        throw "The generic SolidWorks importer failed for $designId."
    }
    & $genericImporter -DesignId $accessoryId -KeepSolidWorksOpen:$KeepSolidWorksOpen.IsPresent
    if (-not $?) {
        throw "The generic SolidWorks importer failed for $accessoryId."
    }
}
