// Source-only artwork matching the local application's fish mark.
using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Collections.Generic;
using System.IO;

internal static class BuildIcon {
    static byte[] Raster(int size) {
        using(var b=new Bitmap(size,size,PixelFormat.Format32bppArgb))
        using(var g=Graphics.FromImage(b))
        using(var tile=new GraphicsPath())
        using(var fish=new GraphicsPath())
        using(var bg=new LinearGradientBrush(new Rectangle(0,0,48,48),Color.FromArgb(19,156,138),Color.FromArgb(7,111,104),65f))
        using(var line=new Pen(Color.FromArgb(13,110,100),2)){
            g.SmoothingMode=SmoothingMode.AntiAlias;
            g.ScaleTransform(size/48f,size/48f);
            tile.AddArc(1,1,25,25,180,90);tile.AddArc(22,1,25,25,270,90);
            tile.AddArc(22,22,25,25,0,90);tile.AddArc(1,22,25,25,90,90);
            tile.CloseFigure();g.FillPath(bg,tile);
            fish.AddBezier(6,24,14,14,24,13,32,21);
            fish.AddLine(32,21,41,14);fish.AddBezier(41,14,39,20,39,28,41,34);
            fish.AddLine(41,34,32,27);fish.AddBezier(32,27,24,35,14,34,6,24);
            fish.CloseFigure();g.FillPath(Brushes.MintCream,fish);
            g.FillEllipse(Brushes.DarkSlateGray,12,21,4.2f,4.2f);
            line.StartCap=line.EndCap=LineCap.Round;
            if(size>20){g.DrawLine(line,20,24,33,24);g.DrawLine(line,23,24,27,20);g.DrawLine(line,23,24,27,28);}
            using(var memory=new MemoryStream()){
                b.Save(memory,ImageFormat.Png);
                return memory.ToArray();
            }
        }
    }
    static void WizardMark(string folder,string source) {
        using(var fish=Image.FromFile(source))
        using(var panel=new Bitmap(492,942,PixelFormat.Format24bppRgb))
        using(var g=Graphics.FromImage(panel)){
            g.Clear(Color.FromArgb(37,49,59));
            g.InterpolationMode=InterpolationMode.HighQualityBicubic;
            int height=(int)Math.Round(fish.Height*348.0/fish.Width);
            g.DrawImage(fish,new Rectangle(72,(panel.Height-height)/2,348,height));
            using(var rule=new SolidBrush(Color.FromArgb(0,145,188)))
                g.FillRectangle(rule,0,panel.Height-8,panel.Width,8);
            panel.Save(Path.Combine(folder,"setup-side.bmp"),ImageFormat.Bmp);
        }
        using(var bytes=new MemoryStream(Raster(164)))
        using(var mark=Image.FromStream(bytes))
        using(var small=new Bitmap(220,220,PixelFormat.Format24bppRgb))
        using(var g=Graphics.FromImage(small)){
            g.Clear(Color.White);
            g.DrawImage(mark,new Rectangle(28,28,164,164));
            small.Save(Path.Combine(folder,"setup-mark.bmp"),ImageFormat.Bmp);
        }
    }
    static void Main(string[] args) {
        if(args.Length==3)WizardMark(args[1],args[2]);
        int[] sizes={16,20,24,32,40,48,64,128,256};
        var frames=new List<byte[]>();
        using(var outFile=new BinaryWriter(new FileStream(args[0],FileMode.CreateNew,FileAccess.Write))){
            outFile.Write((ushort)0);outFile.Write((ushort)1);outFile.Write((ushort)sizes.Length);
            int offset=6+16*sizes.Length;
            foreach(int size in sizes){
                var frame=Raster(size);frames.Add(frame);
                outFile.Write((byte)(size%256));outFile.Write((byte)(size%256));
                outFile.Write((ushort)0);outFile.Write((ushort)1);outFile.Write((ushort)32);
                outFile.Write(frame.Length);outFile.Write(offset);offset+=frame.Length;
            }
            foreach(var frame in frames)outFile.Write(frame);
        }
    }
}
