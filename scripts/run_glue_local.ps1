param(
    [ValidateSet('test', 'historical', 'lote01', 'lote02')][string]$Mode = 'test',
    [string]$InputDirectory,
    [string]$OutputDirectory,
    [string]$IngestedAt,
    [string]$Table
)
$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$image = 'public.ecr.aws/glue/aws-glue-libs@sha256:a54bd25fb72c55a2f28d07656a3cda943a042f345cc25f4c2c170667be864f01'
$dockerArgs = @('run', '--rm', '--network', 'none', '--memory', '6g', '--cpus', '2',
    '--mount', "type=bind,source=$repoRoot,target=/workspace,readonly",
    '-w', '/workspace', '-e', 'PYTHONDONTWRITEBYTECODE=1')
if ($Mode -eq 'test') {
    $dockerArgs += @('--entrypoint', 'python3', $image, '-m', 'pytest',
        '--with-integration', '-p', 'no:cacheprovider', '-q')
} else {
    if (!$InputDirectory -or !$OutputDirectory -or !$IngestedAt) {
        throw 'Historical mode requires InputDirectory, OutputDirectory and IngestedAt.'
    }
    $inputPath = (Resolve-Path -LiteralPath $InputDirectory).Path
    $outputPath = [IO.Path]::GetFullPath($OutputDirectory)
    if ($outputPath -eq $inputPath -or $outputPath.StartsWith($inputPath + '\') -or
        $inputPath.StartsWith($outputPath + '\') -or
        $outputPath.StartsWith($repoRoot + '\') -or $outputPath -eq $repoRoot) {
        throw 'Input, output and repository must be separate directories.'
    }
    New-Item -ItemType Directory -Path $outputPath -Force | Out-Null
    if ($Mode -ne 'historical' -and $Table) { throw 'Table is only supported for historical mode.' }
    $scriptPath = switch ($Mode) {
        'lote01' { 'pipelines/bronze/lote_01.py' }
        'lote02' { 'pipelines/bronze/lote_02.py' }
        default { 'pipelines/bronze/historical.py' }
    }
    $dockerArgs += @('-e', 'PYTHONPATH=/workspace',
        '--mount', "type=bind,source=$inputPath,target=/input,readonly",
        '--mount', "type=bind,source=$outputPath,target=/output",
        '--entrypoint', 'spark-submit', $image, '--master', 'local[2]', '--driver-memory', '3g',
        '--conf', 'spark.sql.shuffle.partitions=2', '--conf', 'spark.ui.enabled=false',
        $scriptPath, '--input', '/input', '--output', '/output',
        '--ingested-at', $IngestedAt)
    if ($Table) { $dockerArgs += @('--table', $Table) }
}
& docker @dockerArgs
if ($LASTEXITCODE -ne 0) { throw "Glue local failed with exit code $LASTEXITCODE" }
