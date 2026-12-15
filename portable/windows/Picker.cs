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
        } else if (args[0]=="names"||args[0]=="ecotox"||args[0]=="papers"||args[0]=="restore") {
            using (var dialog=new OpenFileDialog()) {
                dialog.Filter=args[0]=="names"?"同义词原件 (*.gz)|*.gz":"ECOTOX 归档 (*.zip)|*.zip";
                dialog.Title=args[0]=="names"?"选择以制表符分隔的同义词原件":"选择已获准使用的 ECOTOX 日期归档";
                dialog.CheckFileExists=true;
                dialog.Multiselect=args[0]=="papers";
                if (args[0]=="papers") {
                    dialog.Filter="支持的文档|*.pdf;*.txt;*.md;*.csv;*.tsv;*.xlsx";
                    dialog.Title="选择个人文档，可多选";
                }
                if (args[0]=="restore") {
                    dialog.Filter="文档备份或资料库 (*.zip)|*.zip";
                    dialog.Title="选择备份文件";
                }
                dialog.RestoreDirectory=true;
                if (dialog.ShowDialog()==DialogResult.OK) result=String.Join("\n",dialog.FileNames);
            }
        } else return 2;
        if (result!=null) {
            byte[] path=new UTF8Encoding(false).GetBytes(result);
            using(var output=Console.OpenStandardOutput()) output.Write(path,0,path.Length);
        }
        return 0;
    }
}
