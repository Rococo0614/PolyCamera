param(
    [ValidateSet('mode_a', 'mode_b', 'all')]
    [string]$State = 'all',
    [switch]$KeepSolidWorksOpen
)

$ErrorActionPreference = 'Stop'

$cadDirectory = Split-Path -Parent $MyInvocation.MyCommand.Path
$genericAssembler = Join-Path $cadDirectory 'assemble_polycamera_concept.ps1'
$finalizer = Join-Path $cadDirectory 'finalize_polycamera_concept_v6_state.ps1'
$v6Generator = Join-Path $cadDirectory 'generate_polycamera_concept_v6.py'
$manifestPath = Join-Path $cadDirectory 'polycamera_concept_v6_manifest.json'
$stateIds = switch ($State) {
    'mode_a' { @('polycamera_concept_v6_mode_a') }
    'mode_b' { @('polycamera_concept_v6_mode_b') }
    default { @('polycamera_concept_v6_mode_a', 'polycamera_concept_v6_mode_b') }
}

foreach ($path in @($genericAssembler, $finalizer, $v6Generator, $manifestPath)) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Required v6 assembly input is missing: $path"
    }
}

foreach ($designId in $stateIds) {
    $configPath = Join-Path $cadDirectory "$designId.json"
    $generationReportPath = Join-Path $cadDirectory "${designId}_generation_report.json"
    $structurePath = Join-Path $cadDirectory "$designId.SLDPRT"
    $accessoryPath = Join-Path $cadDirectory "${designId}_accessories.SLDPRT"
    foreach ($path in @($configPath, $generationReportPath, $structurePath, $accessoryPath)) {
        if (-not (Test-Path -LiteralPath $path)) {
            throw "Required v6 state assembly input is missing: $path"
        }
    }
    foreach ($artifact in @($generationReportPath, $structurePath, $accessoryPath)) {
        if ((Get-Item -LiteralPath $artifact).LastWriteTimeUtc -lt
            (Get-Item -LiteralPath $v6Generator).LastWriteTimeUtc -or
            (Get-Item -LiteralPath $artifact).LastWriteTimeUtc -lt
            (Get-Item -LiteralPath $manifestPath).LastWriteTimeUtc -or
            (Get-Item -LiteralPath $artifact).LastWriteTimeUtc -lt
            (Get-Item -LiteralPath $configPath).LastWriteTimeUtc) {
            throw "The v6 state assembly input is stale: $artifact"
        }
    }

    & $genericAssembler -ConfigPath $configPath
    if (-not $?) {
        throw "The bootstrap assembler failed for $designId."
    }
    & $finalizer -DesignId $designId -KeepSolidWorksOpen:$KeepSolidWorksOpen.IsPresent
    if (-not $?) {
        throw "The v6 state finalizer failed for $designId."
    }
}
