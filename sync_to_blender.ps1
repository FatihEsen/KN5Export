# Syncs development repository to Blender addons folders
$src = $PSScriptRoot
$targets = @(
    "C:\Users\Fatih\AppData\Roaming\Blender Foundation\Blender\5.3\scripts\addons\KN5Export",
    "C:\Users\Fatih\AppData\Roaming\Blender Foundation\Blender\5.2\scripts\addons\KN5Export"
)

foreach ($dst in $targets) {
    if (Test-Path $dst) {
        Get-ChildItem -Path $src -Filter "*.py" | ForEach-Object {
            Copy-Item -Path $_.FullName -Destination $dst -Force
            Write-Host "Synced to $(Split-Path $dst -Leaf): $($_.Name)"
        }
        if (Test-Path "$src\blender_manifest.toml") {
            Copy-Item -Path "$src\blender_manifest.toml" -Destination $dst -Force
        }
        if (Test-Path "$dst\__pycache__") {
            Remove-Item -Path "$dst\__pycache__\*" -Recurse -Force -ErrorAction SilentlyContinue
        }
        Write-Host "All KN5 Studio addon files synced to $dst successfully!"
    } else {
        Write-Warning "Blender addons path not found: $dst"
    }
}
