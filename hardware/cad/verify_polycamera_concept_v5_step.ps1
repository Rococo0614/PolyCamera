param(
    [int]$ExpectedSolidBodyCount = 242
)

& (Join-Path $PSScriptRoot 'verify_polycamera_concept_step.ps1') `
    -DesignId polycamera_concept_v5 `
    -ExpectedSolidBodyCount $ExpectedSolidBodyCount `
    -ExpectedBoundsMm @(-358.25, -358.25, -188.0, 358.25, 358.25, 438.064)
