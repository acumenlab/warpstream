# Shared helpers for maintaining the per-user warpstream shim on PATH.
#
# The user PATH is read and written through HKCU\Environment instead of $env:PATH
# so that machine-wide entries are untouched and %VARIABLE% references in the
# existing value are preserved.

function Get-UserPathState {
    $state = @{
        Value = ""
        Kind  = [Microsoft.Win32.RegistryValueKind]::ExpandString
    }
    $key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey("Environment")
    if ($null -eq $key) {
        return $state
    }
    try {
        $state.Value = [string]$key.GetValue(
            "Path",
            "",
            [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames
        )
        try {
            $state.Kind = $key.GetValueKind("Path")
        } catch {
            # The value does not exist yet; keep the default kind.
        }
    } finally {
        $key.Close()
    }
    return $state
}

function Set-UserPath {
    param(
        [Parameter(Mandatory = $true)][AllowEmptyString()][string]$Value,
        [Parameter(Mandatory = $true)][Microsoft.Win32.RegistryValueKind]$Kind
    )
    $key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey("Environment", $true)
    if ($null -eq $key) {
        throw "Could not open HKCU\Environment for writing."
    }
    try {
        $key.SetValue("Path", $Value, $Kind)
    } finally {
        $key.Close()
    }
}

function Add-UserPathEntry {
    param([Parameter(Mandatory = $true)][string]$Entry)
    $state = Get-UserPathState
    $parts = @()
    if ($state.Value) {
        $parts = @($state.Value -split ';' | Where-Object { $_ -ne "" })
    }
    $normalized = $Entry.TrimEnd('\')
    $exists = @($parts | Where-Object { $_.TrimEnd('\') -ieq $normalized }).Count -gt 0
    if ($exists) {
        return
    }
    $parts += $Entry
    Set-UserPath -Value ($parts -join ';') -Kind $state.Kind
}

function Remove-UserPathEntry {
    param([Parameter(Mandatory = $true)][string]$Entry)
    $state = Get-UserPathState
    if (-not $state.Value) {
        return
    }
    $normalized = $Entry.TrimEnd('\')
    $parts = @($state.Value -split ';' | Where-Object {
        $_ -ne "" -and $_.TrimEnd('\') -ine $normalized
    })
    $newValue = $parts -join ';'
    if ($newValue -eq $state.Value) {
        return
    }
    Set-UserPath -Value $newValue -Kind $state.Kind
}

function Send-EnvironmentChanged {
    try {
        if (-not ("WarpStream.NativeMethods" -as [type])) {
            Add-Type -Namespace WarpStream -Name NativeMethods -MemberDefinition @'
[DllImport("user32.dll", SetLastError = true, CharSet = CharSet.Auto)]
public static extern IntPtr SendMessageTimeout(IntPtr hWnd, uint Msg, UIntPtr wParam, string lParam, uint fuFlags, uint uTimeout, out UIntPtr lpdwResult);
'@
        }
        $result = [UIntPtr]::Zero
        [WarpStream.NativeMethods]::SendMessageTimeout(
            [IntPtr]0xffff, 0x1A, [UIntPtr]::Zero, "Environment", 2, 5000, [ref]$result
        ) | Out-Null
    } catch {
        # Best effort. A new logon still picks up the updated user PATH.
    }
}
