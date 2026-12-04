<#
.SYNOPSIS
SPA Test Pad: the window the desktop suite works in (ADR-0035).

.DESCRIPTION
A small Windows Forms window with a note box and a form (name, a check box, a Save button and
a status line). It shows only what the suite gives it, so no user data can appear in a test,
and it starts the same way every time. Everyday apps such as Windows 11 Notepad reopen the
user's own documents, so the suite does not use them.

.PARAMETER Note
The note box's starting text.
#>
param([string]$Note = '')

Add-Type -AssemblyName System.Windows.Forms
[System.Windows.Forms.Application]::EnableVisualStyles()

function New-Control([string]$Type, [int]$X, [int]$Y, [int]$Width, [int]$Height) {
    $c = New-Object "System.Windows.Forms.$Type"
    $c.Location = New-Object System.Drawing.Point($X, $Y)
    $c.Size = New-Object System.Drawing.Size($Width, $Height)
    return $c
}

$form = New-Object System.Windows.Forms.Form
$form.Text = 'SPA Test Pad'
$form.ClientSize = New-Object System.Drawing.Size(460, 330)
$form.StartPosition = 'CenterScreen'

$noteLabel = New-Control 'Label' 12 12 200 20
$noteLabel.Text = 'Note'
$noteBox = New-Control 'TextBox' 12 34 436 110
$noteBox.Multiline = $true
$noteBox.ScrollBars = 'Vertical'
$noteBox.AccessibleName = 'Note'
$noteBox.Text = $Note

$nameLabel = New-Control 'Label' 12 160 200 20
$nameLabel.Text = 'Name'
$nameBox = New-Control 'TextBox' 12 182 280 24
$nameBox.AccessibleName = 'Name'

$subscribe = New-Control 'CheckBox' 12 216 200 24
$subscribe.Text = 'Subscribe'

$save = New-Control 'Button' 12 250 100 30
$save.Text = 'Save'

$status = New-Control 'Label' 12 292 436 24
$status.Text = 'Not saved'  # read as text: no accessible name, which would hide it

$save.Add_Click({
    $suffix = if ($subscribe.Checked) { ' (subscribed)' } else { '' }
    $status.Text = "Saved: $($nameBox.Text)$suffix"
})

$form.Controls.AddRange(@($noteLabel, $noteBox, $nameLabel, $nameBox, $subscribe, $save, $status))
[System.Windows.Forms.Application]::Run($form)
