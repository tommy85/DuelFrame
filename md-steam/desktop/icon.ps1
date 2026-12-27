param([Parameter(Mandatory=$true)][string]$Destination)

# Render the same two cards as the application sidebar at all shell sizes.
Add-Type -ReferencedAssemblies System.Drawing -TypeDefinition @'
using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;

public static class DuelFrameIcon
{
    static GraphicsPath Box(float x, float y, float w, float h, float r)
    {
        var path = new GraphicsPath();
        path.AddArc(x, y, r, r, 180, 90);
        path.AddArc(x+w-r, y, r, r, 270, 90);
        path.AddArc(x+w-r, y+h-r, r, r, 0, 90);
        path.AddArc(x, y+h-r, r, r, 90, 90);
        path.CloseFigure();
        return path;
    }

    static byte[] Render(int size)
    {
        using (var image = new Bitmap(size, size, PixelFormat.Format32bppArgb))
        using (var g = Graphics.FromImage(image))
        using (var basePath = Box(2, 2, 124, 124, 46))
        using (var background = new LinearGradientBrush(new Point(32, 0), new Point(91, 128),
                    Color.FromArgb(36, 66, 95), Color.FromArgb(10, 29, 50)))
        using (var line = new Pen(Color.FromArgb(126, 239, 212), 5))
        using (var face = new LinearGradientBrush(new Point(60, 28), new Point(98, 102),
                    Color.FromArgb(8, 179, 164), Color.FromArgb(0, 106, 110)))
        using (var back = Box(-24, -36, 48, 72, 11))
        using (var front = Box(47, 24, 57, 79, 13))
        using (var buffer = new MemoryStream())
        {
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.ScaleTransform(size/128f, size/128f);
            g.FillPath(background, basePath);
            var saved = g.Save();
            g.TranslateTransform(51, 68);
            g.RotateTransform(-17);
            g.DrawPath(line, back);
            g.Restore(saved);
            g.FillPath(face, front);
            g.DrawPath(line, front);
            g.FillPolygon(Brushes.White, new[] { new Point(76, 40), new Point(91, 63),
                new Point(76, 87), new Point(61, 63) });
            image.Save(buffer, ImageFormat.Png);
            return buffer.ToArray();
        }
    }

    public static void Write(string path)
    {
        int[] sizes = {16, 24, 32, 48, 64, 128, 256};
        var images = Array.ConvertAll<int, byte[]>(sizes, Render);
        int offset = 6 + 16 * sizes.Length;
        using (var writer = new BinaryWriter(File.Create(path)))
        {
            writer.Write((short)0);
            writer.Write((short)1);
            writer.Write((short)sizes.Length);
            for (int i = 0; i < sizes.Length; ++i)
            {
                writer.Write((byte)sizes[i]);
                writer.Write((byte)sizes[i]);
                writer.Write((short)0);
                writer.Write((short)1);
                writer.Write((short)32);
                writer.Write(images[i].Length);
                writer.Write(offset);
                offset += images[i].Length;
            }
            foreach (byte[] data in images) writer.Write(data);
        }
    }
}
'@
[DuelFrameIcon]::Write([IO.Path]::GetFullPath($Destination))
