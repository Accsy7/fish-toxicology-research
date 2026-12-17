using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

internal static class Restore {
    static readonly string Home=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"FishToxicology","Desktop2");
    static readonly string Backups=Path.Combine(Home,"manager","backups");
    static readonly string App=Path.Combine(Path.GetDirectoryName(System.Reflection.Assembly.GetExecutingAssembly().Location),"software","app");
    const string Title="恢复 FishToxicology 管理记录";

    [STAThread] static int Main(string[] args){
        try{
            if(args.Length!=0)return 2;
            Application.EnableVisualStyles();
            using(var single=new Mutex(false,@"Local\FishToxicology-Desktop-v2")){
                bool owned;
                try{owned=single.WaitOne(0);}catch(AbandonedMutexException){owned=true;}
                if(!owned)throw new Exception("请先从 Windows 通知区域退出 FishToxicology，再恢复管理记录。");
                try{return Choose();}finally{single.ReleaseMutex();}
            }
        }catch(Exception e){
            MessageBox.Show(e.Message,Title,MessageBoxButtons.OK,MessageBoxIcon.Error);
            return 2;
        }
    }
    static int Choose(){
        if(!Directory.Exists(Backups)||Directory.GetFiles(Backups,"management-*.sqlite").Length==0)
            throw new Exception("还没有可用的管理备份。请在软件「本地维护」中备份管理记录。\n\n"+Backups);
        string name;
        using(var select=new OpenFileDialog()){
            select.Title="选择管理备份，建议按修改时间排序";
            select.InitialDirectory=Backups;
            select.RestoreDirectory=true;
            select.Filter="管理备份 (management-*.sqlite)|management-*.sqlite";
            select.Multiselect=false;select.CheckFileExists=true;
            if(select.ShowDialog()!=DialogResult.OK)return 0;
            name=Path.GetFileName(select.FileName);
            if(!String.Equals(select.FileName,Path.Combine(Backups,name),StringComparison.OrdinalIgnoreCase)||
               !Regex.IsMatch(name,@"^management-[0-9]{12,16}-[0-9a-f]{8}\.sqlite$"))
                throw new Exception("请从本机管理备份目录选择文件。\n\n"+Backups);
        }
        if(!File.Exists(Path.ChangeExtension(Path.Combine(Backups,name),".json")))
            throw new Exception("缺少同名的 .json 校验文件。请找回原配文件，或选择另一份完整备份。");
        string title=File.GetLastWriteTime(Path.Combine(Backups,name)).ToString("yyyy-MM-dd HH:mm:ss");
        if(MessageBox.Show("使用 "+title+" 的备份恢复任务、资料版本登记、断点和设置？\n\n"+
            "备份以后的管理记录将不再显示。现有管理文件会保留，资料库和个人导出不会被改动。\n\n"+
            "恢复后，请重新接入资料盘并核对数据版本。",Title,MessageBoxButtons.YesNo,MessageBoxIcon.Question,
            MessageBoxDefaultButton.Button2)!=DialogResult.Yes)return 0;
        var py=Path.Combine(App,"software","runtime","python","python.exe");
        var info=new ProcessStartInfo(py,"-I -B -X utf8 \""+Path.Combine(App,"recovery_v2.py")+"\" --restore "+name);
        info.UseShellExecute=false;info.CreateNoWindow=true;info.RedirectStandardOutput=true;
        info.RedirectStandardError=true;info.StandardOutputEncoding=Encoding.UTF8;
        info.WorkingDirectory=App;info.EnvironmentVariables["FISH_V2_STATE"]=Home;
        using(var child=Process.Start(info)){
            var text=child.StandardOutput.ReadToEndAsync();
            var stderr=child.StandardError.ReadToEndAsync();
            child.WaitForExit();
            if(child.ExitCode!=0)throw new Exception("恢复未完成，当前记录仍保留。\n"+text.Result);
        }
        MessageBox.Show("管理记录已恢复。请重新打开软件并核对资料库。",Title,MessageBoxButtons.OK,MessageBoxIcon.Information);
        return 0;
    }
}
