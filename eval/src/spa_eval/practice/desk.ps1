# Isolated Windows Forms fixture. No network, shell expansion or user data.
param([string]$Scratch, [string]$First, [string]$Second, [string]$Third)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
$form = New-Object System.Windows.Forms.Form
$form.Text = 'SPA practice desk'
$form.ClientSize = New-Object System.Drawing.Size(380, 180)
$form.FormBorderStyle = 'FixedDialog'
$form.MaximizeBox = $false
$form.MinimizeBox = $false
$form.StartPosition = 'CenterScreen'
$choices = @()
foreach ($name in @($First, $Second, $Third)) {
    $choice = New-Object System.Windows.Forms.RadioButton
    $choice.Text = $name
    $choice.AccessibleName = $name
    $choice.SetBounds(20 + 115 * $choices.Count, 24, 110, 32)
    $choices += $choice
    $form.Controls.Add($choice)
}
$apply = New-Object System.Windows.Forms.Button
$apply.Text = 'Apply'
$apply.SetBounds(20, 70, 110, 36)
$apply.Enabled = $false
$form.Controls.Add($apply)
$status = New-Object System.Windows.Forms.Label
$status.Text = 'Choose a destination'
$status.SetBounds(20, 125, 340, 35)
$form.Controls.Add($status)
foreach ($choice in $choices) {
    $choice.Add_CheckedChanged({ $apply.Enabled = $true })
}
$apply.Add_Click({
    foreach ($selected in $choices) {
        if ($selected.Checked) {
            [IO.File]::AppendAllText((Join-Path $Scratch 'events'), $selected.Text + [Environment]::NewLine)
            $status.Text = 'Applied ' + $selected.Text
        }
    }
})
$form.Add_Shown({
    [IO.File]::WriteAllText((Join-Path $Scratch 'window'), $form.Handle.ToInt64().ToString())
})
[System.Windows.Forms.Application]::Run($form)
$form.Dispose()
