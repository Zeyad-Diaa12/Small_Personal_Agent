function New-InstallerBranding {
    param(
        [Parameter(Mandatory)][string]$Directory,
        [Parameter(Mandatory)][string]$Mascot
    )

    Add-Type -AssemblyName System.Drawing
    $navy = [Drawing.ColorTranslator]::FromHtml('#1f2a44')
    $cream = [Drawing.ColorTranslator]::FromHtml('#fbf6ea')
    $gold = [Drawing.ColorTranslator]::FromHtml('#f6dc9a')
    $light = [Drawing.SolidBrush]::new($cream)
    $accent = [Drawing.SolidBrush]::new($gold)
    $ink = [Drawing.SolidBrush]::new($navy)
    $title = [Drawing.Font]::new('Segoe UI', 24, [Drawing.FontStyle]::Bold, [Drawing.GraphicsUnit]::Pixel)
    $label = [Drawing.Font]::new('Segoe UI', 13, [Drawing.FontStyle]::Regular, [Drawing.GraphicsUnit]::Pixel)
    $small = [Drawing.Font]::new('Segoe UI', 11, [Drawing.FontStyle]::Regular, [Drawing.GraphicsUnit]::Pixel)
    $sprite = [Drawing.Image]::FromFile($Mascot)
    try {
        $sidebar = [Drawing.Bitmap]::new(164, 314, [Drawing.Imaging.PixelFormat]::Format24bppRgb)
        try {
            $graphics = [Drawing.Graphics]::FromImage($sidebar)
            try {
                $graphics.Clear($navy)
                $graphics.InterpolationMode = [Drawing.Drawing2D.InterpolationMode]::NearestNeighbor
                $graphics.PixelOffsetMode = [Drawing.Drawing2D.PixelOffsetMode]::Half
                $graphics.TextRenderingHint = [Drawing.Text.TextRenderingHint]::AntiAliasGridFit
                $graphics.FillRectangle($accent, 20, 41, 24, 2)
                $graphics.DrawString('SPA', $title, $light, 18, 53)
                $graphics.DrawString('Small Personal Agent', $label, $accent, 19, 89)
                $graphics.DrawImage($sprite, [Drawing.Rectangle]::new(8, 112, 148, 148))
                $graphics.FillRectangle($accent, 20, 268, 124, 1)
                $graphics.DrawString('Runs on your PC.', $small, $light, 19, 276)
                $graphics.DrawString('You stay in control.', $small, $light, 19, 292)
            } finally { $graphics.Dispose() }
            $sidebar.Save((Join-Path $Directory 'sidebar.bmp'), [Drawing.Imaging.ImageFormat]::Bmp)
        } finally { $sidebar.Dispose() }

        $header = [Drawing.Bitmap]::new(150, 57, [Drawing.Imaging.PixelFormat]::Format24bppRgb)
        try {
            $graphics = [Drawing.Graphics]::FromImage($header)
            try {
                $graphics.Clear($cream)
                $graphics.InterpolationMode = [Drawing.Drawing2D.InterpolationMode]::NearestNeighbor
                $graphics.PixelOffsetMode = [Drawing.Drawing2D.PixelOffsetMode]::Half
                $graphics.TextRenderingHint = [Drawing.Text.TextRenderingHint]::AntiAliasGridFit
                $graphics.DrawImage($sprite, [Drawing.Rectangle]::new(18, 4, 48, 48))
                $graphics.DrawString('SPA', $title, $ink, 64, 6)
                $graphics.DrawString('Preview', $label, $ink, 66, 33)
            } finally { $graphics.Dispose() }
            $header.Save((Join-Path $Directory 'header.bmp'), [Drawing.Imaging.ImageFormat]::Bmp)
        } finally { $header.Dispose() }
    } finally {
        $sprite.Dispose()
        $title.Dispose()
        $small.Dispose()
        $label.Dispose()
        $ink.Dispose()
        $accent.Dispose()
        $light.Dispose()
    }
}
