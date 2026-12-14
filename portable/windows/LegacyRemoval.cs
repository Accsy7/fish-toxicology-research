// Removal is limited to byte-identical, first-party distribution entries.
// There is no recursive removal of an installation root or a data directory.
using System;
using System.IO;
using System.Collections.Generic;
using System.Drawing;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using System.Web.Script.Serialization;
using System.Security.Cryptography;
using System.Runtime.InteropServices;
using System.ComponentModel;
using Microsoft.Win32.SafeHandles;

namespace FishToxicology {
internal sealed class LegacyRemoval {
    public class Entry { public string path; public long bytes; public string sha256; }
    public class Release { public string schema; public string id; public Entry[] software_files; }
    static readonly HashSet<string> Trusted = new HashSet<string>(StringComparer.OrdinalIgnoreCase) {
        "377FE773233F4BD2545154A1A33A04096D227766DD23E8DDAFA20613CA34BA2D",
        "C129176D9E2E1E4563914838DBD8DE4798F51CA638E599631A3B4263829EEF8A",
        "4A5A7C252298A6F66F40C2224E2219175B73CE62104E95C2C97A07D27BAF269F",
        "B4EEFA8C7668D861299983939DFADD40B9981A45DED5E8FC62D2CAE0AD065B19",
        "C834BD696A88B76217DD294504DA7D1E8B3FEEA937D7112E18AD12191920632F",
        "6B584C97D1E9671EDB0B41BEEE8A5A71E24184652ABA205F0CE5B267648F9007",
#if FIXTURE
        Synthetic.ManifestHash
#endif
    };

    [StructLayout(LayoutKind.Sequential)]
    struct HandleInfo {
        public uint flags,ct0,ct1,at0,at1,mt0,mt1,volume,hi,lo,links,idhi,idlo;
    }
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
    static extern SafeFileHandle CreateFile(string path,uint access,uint share,IntPtr sec,uint mode,uint flags,IntPtr template);
    [DllImport("kernel32.dll",SetLastError=true)]
    static extern bool GetFileInformationByHandle(SafeFileHandle h,out HandleInfo info);
    [DllImport("kernel32.dll",SetLastError=true)]
    static extern bool SetFileInformationByHandle(SafeFileHandle h,int kind,ref int disposition,uint size);
    internal static string Hex(byte[] data) { return BitConverter.ToString(data).Replace("-","").ToLowerInvariant(); }
    internal static string Hash(byte[] data){ using(var s=SHA256.Create())return Hex(s.ComputeHash(data)); }
    static string Native(string value) { return @"\\?\"+value; }
    static SafeFileHandle Open(string path,bool folder,bool remove) {
        var h=CreateFile(Native(path),(folder?0x80u:0x80000000u)|(remove?0x10000u:0u),
                         folder?3u:1u,IntPtr.Zero,3,0x00200000u|(folder?0x02000000u:0u),IntPtr.Zero);
        if(h.IsInvalid){
            int code=Marshal.GetLastWin32Error();h.Dispose();
            if(code==2||code==3)throw new FileNotFoundException();
            throw new Win32Exception(code);
        }
        HandleInfo s;
        if(!GetFileInformationByHandle(h,out s)||(s.flags&0x400)!=0||((s.flags&16)!=0)!=folder||(!folder&&s.links!=1)){
            h.Dispose();throw new IOException("检测到链接或文件类型异常，已保留。");
        }
        return h;
    }
    // Hold a non-delete-sharing handle on each ancestor until the operation ends.
    sealed class Pinned : IDisposable {
        readonly List<SafeFileHandle> locks=new List<SafeFileHandle>();
        public Pinned(string folder) {
            try{
                var dirs=new Stack<string>();
                for(var p=new DirectoryInfo(folder);p!=null;p=p.Parent) dirs.Push(p.FullName);
                while(dirs.Count>0)locks.Add(Open(dirs.Pop(),true,false));
            }catch{Dispose();throw;}
        }
        public void Dispose(){foreach(var h in locks)h.Dispose();}
    }
    static bool Allowed(string name) {
        if(name=="FishToxicology.exe"||name=="MCP-check.cmd"||name=="使用说明.txt"||name=="B机操作说明.txt")return true;
        if(!name.StartsWith("software/app/",StringComparison.Ordinal))return false;
        // These two manifests are required for data-only adoption after uninstall.
        if(name=="software/app/reader-files.json.gz"||name=="software/app/sources/material_catalog.json")return false;
        foreach(string part in new[]{"data/","research/","runtime/","user/","recipient-materials/","FishToxicology-Library/"})
            if(name.StartsWith("software/app/"+part,StringComparison.OrdinalIgnoreCase))return false;
        return true;
    }
    static void Mark(SafeFileHandle h) {
        int disposition=1;
        if(!SetFileInformationByHandle(h,4,ref disposition,4))throw new Win32Exception(Marshal.GetLastWin32Error());
    }
    internal readonly string Root;
    internal string Version;
    internal List<Entry> Removable=new List<Entry>();
    internal List<string> Held=new List<string>();
    internal long Bytes;
    internal int Preserved, Removed;
    string manifestHash;
    public LegacyRemoval(string root) {
        if(String.IsNullOrWhiteSpace(root)||root.Length<4||root[1]!=':'||root[2]!='\\'||root.Substring(2).Contains(":")||
           root.Contains("~")||root.IndexOfAny(new[]{'\0','*','?'})>=0)throw new IOException("请选用本机完整路径。");
        Root=Path.GetFullPath(root).TrimEnd('\\');
        if(Root.Length<4||!String.Equals(Root,root.TrimEnd('\\'),StringComparison.OrdinalIgnoreCase)||
           new DriveInfo(Path.GetPathRoot(Root)).DriveType==DriveType.Network)
           throw new IOException("请选择已解压的 FishToxicology 文件夹。");
    }
    Entry Read(out Release release) {
        using(var h=Open(Path.Combine(Root,"release-manifest.json"),false,false))
        using(var stream=new FileStream(h,FileAccess.Read)){
            if(stream.Length<1||stream.Length>2*1024*1024)throw new IOException("发行清单大小不符。");
            byte[] bytes=new BinaryReader(stream).ReadBytes((int)stream.Length);
            string hex=Hash(bytes);
            if(!Trusted.Contains(hex))throw new IOException("发行清单未登记或已更改。未移除任何文件。");
            release=new JavaScriptSerializer().Deserialize<Release>(Encoding.UTF8.GetString(bytes));
            if(release.schema!="fish-portable-release-v1"||release.software_files==null)
                throw new IOException("发行版本不兼容。");
            return new Entry{path="release-manifest.json",bytes=bytes.Length,sha256=hex};
        }
    }
    string Target(string rel){
        if(String.IsNullOrEmpty(rel)||rel.IndexOfAny(new[]{'\\',':','\0','*','?'})>=0)
            throw new IOException("清单路径不符合预期。");
        foreach(string p in rel.Split('/'))if(p.Length==0||p.TrimEnd('.',' ')!=p)throw new IOException("不接受相对跳转。");
        string path=Path.GetFullPath(Path.Combine(Root,rel.Replace('/','\\')));
        if(!path.StartsWith(Root+"\\",StringComparison.OrdinalIgnoreCase))throw new IOException("清单范围无效。");
        return path;
    }
    bool Inspect(Entry entry,bool remove){
        string file=Target(entry.path);
        using(var parent=new Pinned(Path.GetDirectoryName(file)))
        using(var h=Open(file,false,remove))
        using(var stream=new FileStream(h,FileAccess.Read))
        using(var sha=SHA256.Create()){
            if(stream.Length!=entry.bytes||!String.Equals(Hex(sha.ComputeHash(stream)),entry.sha256,StringComparison.OrdinalIgnoreCase))
                throw new IOException("内容发生变化");
            if(remove)Mark(h);
        }
        return true;
    }
    internal void Execute(bool remove){
        string mutexName=@"Local\FishToxicology-"+Hash(Encoding.UTF8.GetBytes(Root.ToLowerInvariant())).Substring(0,24);
        using(var single=new Mutex(false,mutexName)){
            bool own=false;
            try{
                try{own=single.WaitOne(0);}catch(AbandonedMutexException){own=true;}
                if(!own)throw new IOException("程序仍在运行。请先从通知区域完全退出。");
                using(var guard=new Pinned(Root)){
                    Release rel;Entry control;
                    try{control=Read(out rel);}catch(FileNotFoundException){throw new IOException("没有找到原始 release-manifest.json，请选择软件根目录。");}
                    if(!remove){
                        manifestHash=control.sha256;Version=rel.id;
                        foreach(var e in rel.software_files){
                            if(!Allowed(e.path)){Preserved++;continue;}
                            try{
                                Inspect(e,false);Removable.Add(e);Bytes+=e.bytes;
                            }catch(FileNotFoundException){}catch(Exception ex){Held.Add(e.path+" · "+ex.Message);}
                        }
                    }else{
                        if(manifestHash!=control.sha256)throw new IOException("清单已变更，请重新预览。");
                        var dirs=new SortedSet<string>(StringComparer.OrdinalIgnoreCase);
                        foreach(var e in Removable){
                            try{
                                Inspect(e,true);Removed++;
                                for(var p=Path.GetDirectoryName(Target(e.path));!String.Equals(p,Root,StringComparison.OrdinalIgnoreCase);p=Path.GetDirectoryName(p))
                                    dirs.Add(p);
                            }catch(Exception ex){Held.Add(e.path+" · "+ex.Message);}
                        }
                        if(Held.Count==0)try{Inspect(control,true);}catch(Exception ex){Held.Add(control.path+" · "+ex.Message);}
                        var sorted=new List<string>(dirs);
                        sorted.Sort((a,b)=>b.Length.CompareTo(a.Length));
                        foreach(var d in sorted){
                            try{
                                using(var parent=new Pinned(Path.GetDirectoryName(d)))
                                using(var folder=Open(d,true,true))Mark(folder); // only empty folders can be removed
                            }catch(Exception){/* Nonempty or in-use folders stay intact. */}
                        }
                    }
                }
            }finally{if(own)single.ReleaseMutex();}
        }
    }
}

sealed class RemovalWindow:Form {
    readonly TextBox path=new TextBox(), review=new TextBox();
    readonly Button browse=new Button(), confirm=new Button(), close=new Button();
    readonly Label summary=new Label();
    LegacyRemoval plan;
    bool busy;
    public RemovalWindow(string target) {
        Text="FishToxicology  ·  便携版卸载";ClientSize=new Size(676,510);StartPosition=FormStartPosition.CenterScreen;
        AutoScaleMode=AutoScaleMode.Dpi;Font=new Font("Microsoft YaHei UI",10);FormBorderStyle=FormBorderStyle.FixedDialog;
        MaximizeBox=false;BackColor=Color.White;
        var header=new Label{Text="仅移除选定版本的程序文件",Font=new Font(Font,FontStyle.Bold)};
        header.SetBounds(24,20,610,30);
        var note=new Label{Text="保留资料库、随包文献、个人配置、导出、下载断点和回执。\n发生变化、被占用或无法识别的文件将保留。"};
        note.SetBounds(24,55,625,54);
        path.SetBounds(24,116,493,32);path.ReadOnly=true;
        browse.Text="选择程序目录";browse.SetBounds(525,112,125,36);
        summary.SetBounds(24,162,626,55);
        review.SetBounds(24,219,626,205);review.Multiline=true;review.ReadOnly=true;review.ScrollBars=ScrollBars.Both;review.WordWrap=false;
        confirm.Text="卸载程序";confirm.Enabled=false;confirm.SetBounds(388,450,134,38);
        close.Text="关闭";close.SetBounds(535,450,115,38);
        Controls.AddRange(new Control[]{header,note,path,browse,summary,review,confirm,close});
        close.Click+=delegate{Close();};
        FormClosing+=(sender,args)=>{if(busy)args.Cancel=true;};
        browse.Click+=delegate{
            using(var dlg=new FolderBrowserDialog{Description="选择包含 FishToxicology.exe 和发行清单的文件夹",ShowNewFolderButton=false}){
                if(dlg.ShowDialog()==DialogResult.OK)Preview(dlg.SelectedPath);
            }
        };
        Shown+=delegate{
            if(target!=null)Preview(target);
            else summary.Text="请选择原程序所在目录。预览不会修改文件。";
        };
        confirm.Click+=delegate{
            if(plan!=null&&MessageBox.Show(this,"仅移除清单中通过核对的 "+plan.Removable.Count+" 个程序文件及发行清单？\n\n"+plan.Root+
                "\n\n资料库、个人资料和修改过的文件会保留。","确认卸载",MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)==DialogResult.Yes)Apply();
        };
    }
    void Block(bool value){busy=value;browse.Enabled=close.Enabled=!busy;confirm.Enabled=false;UseWaitCursor=busy;}
    async void Preview(string folder){
        Block(true);review.Clear();path.Text=folder;summary.Text="正在逐项比对清单与文件内容…";plan=null;
        try{
            var next=new LegacyRemoval(folder);
            await Task.Run(()=>next.Execute(false));plan=next;
            summary.Text=String.Format("{0}\n可移除 {1:N0} 个文件，约 {2:N1} MiB。另保留 {3} 个异常项。",plan.Version,plan.Removable.Count,plan.Bytes/1048576d,plan.Held.Count);
            var items=new List<string>();
            foreach(string h in plan.Held)items.Add("保留    "+h);
            foreach(var e in plan.Removable)items.Add("移除    "+e.path);
            review.MaxLength=0;review.Lines=items.ToArray();
        }catch(Exception e){summary.Text=e.Message;}
        finally{Block(false);confirm.Enabled=plan!=null&&plan.Removable.Count>0;}
    }
    async void Apply(){
        Block(true);summary.Text="正在重新比对并移除程序文件，请勿关机…";
        try{
            await Task.Run(()=>plan.Execute(true));
            summary.Text="已移除 "+plan.Removed+" 个程序文件，保留 "+plan.Held.Count+" 个异常项。\n个人资料和已有数据库仍在原位置。";
            review.Lines=plan.Held.ToArray();
        }catch(Exception e){summary.Text=e.Message;}
        finally{Block(false);plan=null;}
    }
    [STAThread] static int Main(string[] args) {
        if(args.Length==2&&args[0]=="--preview"){
            try{
                var plan=new LegacyRemoval(args[1]);plan.Execute(false);
                Console.WriteLine(new JavaScriptSerializer().Serialize(new {version=plan.Version,files=plan.Removable.Count,bytes=plan.Bytes,held=plan.Held.Count,preserved=plan.Preserved}));return 0;
            }catch(Exception e){Console.Error.WriteLine(e.Message);return 2;}
        }
#if FIXTURE
        if(args.Length==2&&args[0]=="--fixture-confirm"){
            try{var plan=new LegacyRemoval(args[1]);plan.Execute(false);plan.Execute(true);return plan.Held.Count==0?0:4;}
            catch(Exception e){Console.Error.WriteLine(e.Message);return 2;}
        }
#endif
        if(args.Length>1)return 2;
        Application.EnableVisualStyles();
        string here=Path.GetDirectoryName(System.Reflection.Assembly.GetExecutingAssembly().Location);
        string root=args.Length==1?args[0]:File.Exists(Path.Combine(here,"release-manifest.json"))?here:null;
        Application.Run(new RemovalWindow(root));return 0;
    }
}
}
