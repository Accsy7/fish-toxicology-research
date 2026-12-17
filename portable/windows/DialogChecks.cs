// Hosted-only UI regression helper. It is never copied into an installer.
// Interact solely with labelled controls on this project's disposable test windows.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

internal static class DialogChecks {
    delegate bool Visitor(IntPtr w,IntPtr l);
    [StructLayout(LayoutKind.Sequential)] struct Rect {public int left, top, right, bottom;}
    [DllImport("user32.dll")] static extern bool EnumWindows(Visitor fn,IntPtr arg);
    [DllImport("user32.dll")] static extern bool EnumChildWindows(IntPtr w,Visitor fn,IntPtr arg);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr w);
    [DllImport("user32.dll")] static extern bool IsWindowEnabled(IntPtr w);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr w,out int id);
    [DllImport("user32.dll")] static extern int GetDlgCtrlID(IntPtr w);
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr w,out Rect bounds);
    [DllImport("user32.dll")] static extern bool PrintWindow(IntPtr w,IntPtr dc,uint flags);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetClassName(IntPtr w,StringBuilder s,int n);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetWindowText(IntPtr w,StringBuilder s,int n);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern IntPtr SendMessageTimeout(
        IntPtr w,int msg,IntPtr size,StringBuilder s,int flags,int millis,out IntPtr result);
    [DllImport("user32.dll")] static extern bool PostMessage(IntPtr w,int msg,IntPtr first,IntPtr second);
    static readonly IntPtr Zero=IntPtr.Zero;
    static string folder;
    static int pid;
    static string Caption(IntPtr w,bool control=false) {
        var s=new StringBuilder(1000);
        if(control){
            IntPtr result;
            SendMessageTimeout(w,13,new IntPtr(s.Capacity),s,2,500,out result);
        }else GetWindowText(w,s,s.Capacity);
        return s.ToString();
    }
    static string Class(IntPtr w) {
        var s=new StringBuilder(100);
        GetClassName(w,s,s.Capacity);
        return s.ToString();
    }
    static List<IntPtr> Visible(IntPtr parent) {
        var rows=new List<IntPtr>();
        Visitor visitor=delegate(IntPtr w,IntPtr data){
            if(IsWindowVisible(w))rows.Add(w);
            return true;
        };
        if(parent==Zero)EnumWindows(visitor,Zero);else EnumChildWindows(parent,visitor,Zero);
        return rows;
    }
    static bool TestDialog(IntPtr w) {
        int id;
        GetWindowThreadProcessId(w,out id);
        if(pid!=0)return id==pid;
        // The Inno bootstrap launches its own temporary wizard process.
        return Caption(w).Contains("FishToxicology") &&
            (Class(w)=="TWizardForm" || Class(w)=="#32770" || Class(w)=="TUninstallProgressForm");
    }
    static string Details(IntPtr w) {
        return Caption(w)+" "+String.Join(" | ",Visible(w).Select(x=>Class(x)+"="+Caption(x,true)));
    }
    static IntPtr WaitFor(string label,Func<IntPtr,bool> match,int seconds=30) {
        var until=DateTime.UtcNow.AddSeconds(seconds);
        while(DateTime.UtcNow<until){
            foreach(var w in Visible(Zero).Where(TestDialog))
                if(IsWindowEnabled(w)&&match(w))return w;
            Thread.Sleep(160);
        }
        foreach(var w in Visible(Zero).Where(TestDialog))Console.WriteLine(Details(w));
        throw new Exception("Missing FishToxicology dialog: "+label);
    }
    static IntPtr Button(IntPtr w,string prefix,int id=0) {
        return Visible(w).FirstOrDefault(b=>Class(b).ToLowerInvariant().Contains("button")
            && IsWindowEnabled(b) && (id!=0?GetDlgCtrlID(b)==id:Caption(b,true).Replace("&","").StartsWith(prefix)));
    }
    static void Click(IntPtr button) {
        if(button==Zero || !IsWindowEnabled(button) || !PostMessage(button,0x00F5,Zero,Zero))
            throw new Exception("Expected an enabled dialog button");
    }
    static void Capture(IntPtr w,string name) {
        Thread.Sleep(400);
        Rect bounds;
        if(!GetWindowRect(w,out bounds))throw new Exception("No dialog bounds");
        using(var img=new Bitmap(bounds.right-bounds.left,bounds.bottom-bounds.top)){
            using(var g=Graphics.FromImage(img)){
                var dc=g.GetHdc();
                try{if(!PrintWindow(w,dc,0))throw new Exception("No window capture");}
                finally{g.ReleaseHdc(dc);}
            }
            img.Save(Path.Combine(folder,name+".png"),ImageFormat.Png);
        }
    }
    static void Legacy(bool remove) {
        var window=WaitFor("portable preview",w=>Caption(w).Contains("旧便携版卸载") && Button(w,"移除便携程序")!=Zero);
        if(!Details(window).Contains("资料库"))throw new Exception("Missing retention note");
        if(!remove)Capture(window,"legacy-uninstall");
        Click(Button(window,"移除便携程序"));
        var confirm=WaitFor("portable consent",w=>Caption(w)=="确认移除旧便携版" && Details(w).Contains("保留"));
        if(!remove)Capture(confirm,"legacy-confirm");
        Click(Button(confirm,"",remove?6:7));
        window=WaitFor("portable result",w=>Caption(w).Contains("旧便携版卸载") &&
             Details(w).Contains(remove?"已移除 ":"可移除 ") && Button(w,"关闭")!=Zero);
        if(remove)Capture(window,"legacy-complete");
        Click(Button(window,"关闭"));
    }
    static void Desktop(bool remove) {
        pid=0;
        var window=WaitFor("windows confirmation",w=>Details(w).Contains("下载断点") &&
            Details(w).Contains("任务记录") && Details(w).Contains("保留") &&
            Button(w,"",6)!=Zero && Button(w,"",7)!=Zero);
        Capture(window,remove?"desktop-confirm":"desktop-uninstall");
        Click(Button(window,"",remove?6:7));
        if(!remove){
            var end=DateTime.UtcNow.AddSeconds(15);
            while(Visible(Zero).Contains(window)){
                if(DateTime.UtcNow>=end)throw new Exception("Confirmation did not cancel");
                Thread.Sleep(100);
            }
            return;
        }
        window=WaitFor("windows result",w=>Details(w).Contains("程序已移除") && Details(w).Contains("原位置"),50);
        Capture(window,"desktop-complete");
        // Inno can give a single OK button the cancel ID so Escape also works.
        Click(Visible(window).Single(b=>Class(b)=="Button" && IsWindowEnabled(b)));
    }
    static void Install() {
        pid=0;
        var window=WaitFor("setup",w=>Class(w)=="TWizardForm" && Button(w,"安装")!=Zero);
        Capture(window,"desktop-setup");
        Click(Button(window,"安装"));
        window=WaitFor("installed",w=>Class(w)=="TWizardForm" && Button(w,"完成")!=Zero,120);
        Capture(window,"desktop-finish");
        Click(Button(window,"完成"));
    }
    static int Main(string[] args) {
        if(Environment.GetEnvironmentVariable("RUNNER_ENVIRONMENT")!="github-hosted" ||
           Environment.GetEnvironmentVariable("GITHUB_ACTIONS")!="true" || args.Length!=2)return 2;
        pid=int.Parse(args[1]);
        if(pid<=0)return 2;
        folder=Path.Combine(Environment.GetEnvironmentVariable("RUNNER_TEMP"),
                            args[0].StartsWith("portable-")?"legacy-screens":"desktop-screens");
        Directory.CreateDirectory(folder);
        try{
            switch(args[0]){
                case "portable-cancel":Legacy(false);break;
                case "portable-confirm":Legacy(true);break;
                case "desktop-cancel":Desktop(false);break;
                case "desktop-confirm":Desktop(true);break;
                case "setup":Install();break;
                default:return 2;
            }
            Console.WriteLine("PASS: hosted wizard "+args[0]);
            return 0;
        }catch(Exception error){
            Console.WriteLine(error.Message);
            return 3;
        }
    }
}
