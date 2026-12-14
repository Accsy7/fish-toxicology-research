using System;
using System.IO;
using System.Text;
using System.Windows.Forms;
using System.Runtime.InteropServices;

internal static class Picker {
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
    [STAThread] static int Main(string[] args) {
        if (args.Length!=1) return 2;
        SetProcessDPIAware();
        Application.EnableVisualStyles();
        string result=null;
        if (args[0]=="folder") {
            using (var dialog=new FolderBrowserDialog()) {
                dialog.Description="选择本机资料文件夹。需要创建资料库时，请选择存放它的上级文件夹。";
                dialog.ShowNewFolderButton=true;
                if (dialog.ShowDialog()==DialogResult.OK) result=dialog.SelectedPath;
            }
        } else if (args[0]=="names") {
            using (var dialog=new OpenFileDialog()) {
                dialog.Filter="同义词原件 (*.gz)|*.gz";
                dialog.Title="选择以制表符分隔的同义词原件";
                dialog.CheckFileExists=true;
                dialog.Multiselect=false;
                dialog.RestoreDirectory=true;
                if (dialog.ShowDialog()==DialogResult.OK) result=dialog.FileName;
            }
        } else return 2;
        if (result!=null) {
            byte[] path=new UTF8Encoding(false).GetBytes(result);
            using(var output=Console.OpenStandardOutput()) output.Write(path,0,path.Length);
        }
        return 0;
    }
}
