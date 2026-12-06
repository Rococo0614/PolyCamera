param(
    [int]$ExpectedSolidBodyCount = 203
)

& (Join-Path $PSScriptRoot 'verify_polycamera_concept_step.ps1') `
    -DesignId polycamera_concept_v4 `
    -ExpectedSolidBodyCount $ExpectedSolidBodyCount `
    -ExpectedBoundsMm @(-312.0, -354.25, -144.0, 312.0, 312.0, 314.0)
