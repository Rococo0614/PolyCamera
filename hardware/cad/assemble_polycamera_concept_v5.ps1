param(
    [string]$ConfigPath = (Join-Path $PSScriptRoot 'polycamera_concept_v5.json'),
    [switch]$KeepSolidWorksOpen
)

$parameters = @{ ConfigPath = $ConfigPath }
if ($KeepSolidWorksOpen.IsPresent) {
    $parameters.KeepSolidWorksOpen = $true
}
& (Join-Path $PSScriptRoot 'assemble_polycamera_concept.ps1') @parameters
