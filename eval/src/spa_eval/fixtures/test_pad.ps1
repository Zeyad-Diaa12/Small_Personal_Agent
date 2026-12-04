<#
.SYNOPSIS
SPA Test Pad: the window the desktop suite works in (ADR-0035, ADR-0038).

.DESCRIPTION
A small Windows Forms window that shows only what the suite gives it, so no user data can
appear in a test, and it starts the same way every time. Everyday apps such as Windows 11
Notepad reopen the user's own documents, so the suite does not use them.

Two scenes:
- simple: a note box and a form (name, a check box, a Save button and a status line).
- full: what real apps make hard. A File menu whose Save As opens a second window, tabs whose
  controls are hidden until the tab is open, a list, a Clear button that asks in a message box,
  and an Install button that appears only seconds after Check for updates. A status line under
  the tabs says what happened. Nothing is written to disk: Save As only reports the name.

.PARAMETER Note
The note box's starting text.

.PARAMETER Scene
simple (default) or full.
#>
param([string]$Note = '', [ValidateSet('simple', 'full')][string]$Scene = 'simple')

Add-Type -AssemblyName System.Windows.Forms
[System.Windows.Forms.Application]::EnableVisualStyles()

function New-Control([string]$Type, [int]$X, [int]$Y, [int]$Width, [int]$Height) {
    $c = New-Object "System.Windows.Forms.$Type"
    $c.Location = New-Object System.Drawing.Point($X, $Y)
    $c.Size = New-Object System.Drawing.Size($Width, $Height)
    return $c
}

function New-Label([string]$Text, [int]$X, [int]$Y) {
    $l = New-Control 'Label' $X $Y 200 20
    $l.Text = $Text
    return $l
}

$form = New-Object System.Windows.Forms.Form
$form.Text = 'SPA Test Pad'
$form.StartPosition = 'CenterScreen'

if ($Scene -eq 'simple') {
    $form.ClientSize = New-Object System.Drawing.Size(460, 330)

    $noteLabel = New-Label 'Note' 12 12
    $noteBox = New-Control 'TextBox' 12 34 436 110
    $noteBox.Multiline = $true
    $noteBox.ScrollBars = 'Vertical'
    $noteBox.AccessibleName = 'Note'
    $noteBox.Text = $Note

    $nameLabel = New-Label 'Name' 12 160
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
    return
}

# ---- the full scene ----------------------------------------------------------------------
$form.ClientSize = New-Object System.Drawing.Size(520, 400)

$status = New-Control 'Label' 12 368 496 24
$status.Text = 'Ready'  # read as text: no accessible name, which would hide it

# File > Save As: a second window, modal, as real Save dialogs are.
$menu = New-Object System.Windows.Forms.MenuStrip
$file = New-Object System.Windows.Forms.ToolStripMenuItem('File')
$saveAs = New-Object System.Windows.Forms.ToolStripMenuItem('Save As...')
$file.DropDownItems.Add($saveAs) | Out-Null
$menu.Items.Add($file) | Out-Null
$form.MainMenuStrip = $menu

$saveAs.Add_Click({
    $dialog = New-Object System.Windows.Forms.Form
    $dialog.Text = 'Save As'
    $dialog.ClientSize = New-Object System.Drawing.Size(360, 120)
    $dialog.StartPosition = 'CenterParent'
    $dialog.FormBorderStyle = 'FixedDialog'
    $dialog.MinimizeBox = $false
    $dialog.MaximizeBox = $false
    $nameLabel = New-Label 'File name' 12 14
    $nameBox = New-Control 'TextBox' 12 36 336 24
    $nameBox.AccessibleName = 'File name'
    $nameBox.Text = 'Untitled.txt'
    $ok = New-Control 'Button' 168 76 85 30
    $ok.Text = 'Save'
    $ok.DialogResult = 'OK'
    $cancel = New-Control 'Button' 263 76 85 30
    $cancel.Text = 'Cancel'
    $cancel.DialogResult = 'Cancel'
    $dialog.AcceptButton = $ok
    $dialog.CancelButton = $cancel
    $dialog.Controls.AddRange(@($nameLabel, $nameBox, $ok, $cancel))
    if ($dialog.ShowDialog($form) -eq 'OK') {
        $status.Text = "Saved as $($nameBox.Text.Trim())"
    }
    $dialog.Dispose()
})

$tabs = New-Control 'TabControl' 12 32 496 328

# Note: the note, and a Clear button that asks first.
$noteTab = New-Object System.Windows.Forms.TabPage('Note')
$noteBox = New-Control 'TextBox' 10 10 466 220
$noteBox.Multiline = $true
$noteBox.ScrollBars = 'Vertical'
$noteBox.AccessibleName = 'Note'
$noteBox.Text = $Note
$clear = New-Control 'Button' 10 244 100 30
$clear.Text = 'Clear'
$clear.Add_Click({
    $answer = [System.Windows.Forms.MessageBox]::Show(
        $form, 'Clear the whole note?', 'Confirm', 'YesNo', 'Question')
    if ($answer -eq 'Yes') {
        $noteBox.Text = ''
        $status.Text = 'Note cleared'
    } else {
        $status.Text = 'Clear cancelled'
    }
})
$noteTab.Controls.AddRange(@($noteBox, $clear))

# Order: two fields and a button, hidden until the tab is open.
$orderTab = New-Object System.Windows.Forms.TabPage('Order')
$numberLabel = New-Label 'Order number' 10 12
$numberBox = New-Control 'TextBox' 10 34 200 24
$numberBox.AccessibleName = 'Order number'
$customerLabel = New-Label 'Customer' 10 70
$customerBox = New-Control 'TextBox' 10 92 300 24
$customerBox.AccessibleName = 'Customer'
$saveOrder = New-Control 'Button' 10 134 120 30
$saveOrder.Text = 'Save order'
$saveOrder.Add_Click({
    $status.Text = "Saved order $($numberBox.Text.Trim()) for $($customerBox.Text.Trim())"
})
$orderTab.Controls.AddRange(@($numberLabel, $numberBox, $customerLabel, $customerBox, $saveOrder))

# Fruit: a list to pick from, and a Remove button.
$fruitTab = New-Object System.Windows.Forms.TabPage('Fruit')
$fruit = New-Control 'ListBox' 10 10 220 230
$fruit.AccessibleName = 'Fruit'
$fruit.Items.AddRange(@('Apples', 'Bananas', 'Cherries', 'Dates', 'Elderberries', 'Figs', 'Grapes'))
$remove = New-Control 'Button' 244 10 100 30
$remove.Text = 'Remove'
$remove.Add_Click({
    if ($null -eq $fruit.SelectedItem) {
        $status.Text = 'Pick a fruit first'
        return
    }
    $gone = [string]$fruit.SelectedItem
    $fruit.Items.Remove($gone)
    $status.Text = "Removed $gone, $($fruit.Items.Count) left"
})
$fruitTab.Controls.AddRange(@($fruit, $remove))

# Updates: Install appears only seconds after Check for updates.
$updatesTab = New-Object System.Windows.Forms.TabPage('Updates')
$check = New-Control 'Button' 10 10 160 30
$check.Text = 'Check for updates'
$ready = New-Control 'Label' 10 52 300 24
$ready.Text = ''
$install = New-Control 'Button' 10 84 100 30
$install.Text = 'Install'
$install.Visible = $false
$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 4000
$timer.Add_Tick({
    $timer.Stop()
    $ready.Text = 'Version 2.4 is ready'
    $install.Visible = $true
    $status.Text = 'Update found'
})
$check.Add_Click({
    $status.Text = 'Checking for updates...'
    $timer.Start()
})
$install.Add_Click({ $status.Text = 'Installed version 2.4' })
$updatesTab.Controls.AddRange(@($check, $ready, $install))

$tabs.TabPages.AddRange(@($noteTab, $orderTab, $fruitTab, $updatesTab))
$form.Controls.AddRange(@($tabs, $status, $menu))
[System.Windows.Forms.Application]::Run($form)
