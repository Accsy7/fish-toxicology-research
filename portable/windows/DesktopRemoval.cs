using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;
using System.Threading;
using Microsoft.Win32;

internal static class DesktopRemoval {
    // The actual uninstall log is created by the per-user Windows installer.
    // Never launch a path obtained from an arbitrary registry value or an argument.
    [STAThread] static int Main(string[] args) {
        try {
            var app=Path.GetDirectoryName(System.Reflection.Assembly.GetExecutingAssembly().Location);
            var expected=Path.Combine(app,"maintenance","unins000.exe");
            string key=@"Software\Microsoft\Windows\CurrentVersion\Uninstall\FishToxicology.Desktop."+BuildVersion.Value+"_is1";
            using(var reg=Registry.CurrentUser.OpenSubKey(key)){
                string actual=reg==null?"":Convert.ToString(reg.GetValue("UninstallString","")).Trim('"');
                if(!String.Equals(expected,actual,StringComparison.OrdinalIgnoreCase)||!File.Exists(expected))
                    throw new Exception("未找到本次安装登记。请从 Windows 设置的「已安装的应用」核对本版本。");
            }
            foreach(var path in new[]{app,Path.GetDirectoryName(expected),expected}){
                if((File.GetAttributes(path)&FileAttributes.ReparsePoint)!=0)
                    throw new Exception("无法确认程序路径。请检查安装目录。");
            }
            if(args.Length==1&&args[0]=="--check-registration")return 0;
            if(args.Length!=0)return 2;
            Mutex live;
            if(Mutex.TryOpenExisting(@"Local\FishToxicology-Desktop-v2",out live)){
                live.Dispose();throw new Exception("请从通知区域退出 FishToxicology 后再卸载。");
            }
            if(MessageBox.Show("仅卸载桌面版 FishToxicology "+BuildVersion.Value+" 及对应的快捷方式。\n\n"+
               "已接入的资料库、文献、任务记录、设置和导出都会保留。若要清理缓存，可先在软件的「设置」中操作。\n\n继续打开 Windows 卸载向导？",
               "卸载 FishToxicology 桌面版",MessageBoxButtons.YesNo,MessageBoxIcon.Question,MessageBoxDefaultButton.Button2)!=DialogResult.Yes)return 0;
            Process.Start(new ProcessStartInfo(expected){UseShellExecute=false});
            return 0;
        } catch(Exception e) {
            if(args.Length==0)MessageBox.Show(e.Message,"无法启动卸载向导",MessageBoxButtons.OK,MessageBoxIcon.Error);
            return 2;
        }
    }
}
