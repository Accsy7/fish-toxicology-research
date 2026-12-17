// Removal is limited to byte-identical, first-party distribution entries.
// There is no recursive removal of an installation root or a data directory.
using System;
using System.IO;
using System.IO.Compression;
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


    // Some legacy copies have only a previously verified whole-archive hash.
    // Pin SHA256(SHA256(zip)) so an installer never needs a private manifest,
    // example ZIP, list of documents, or credentials in the public build.
    static readonly HashSet<string> OriginalArchives = new HashSet<string>(StringComparer.OrdinalIgnoreCase) {
        "515C6D3986D97365A4D662570D017B599A8CDCB0A513D4CE124C0298C78DAA5A", // .16
        "00BA45ABF5D3024BB7FBA30ACA1EFA77F0639A226D24FEA0B0159361422372F1", // .17
        "493DB0DD630643369A9039E936AF16C9E09CDEBB4C7806CFE139671ED226454E", // .18
        "63C000325CB70A5ADE31231B551FD3B1897C6FE355F2FDC044F34B09B76C9ABA", // .19
        "2DB366FE3E2FB089AA5FDC10E51D5AAAF691263E2D794A1A8C3FEF4A501C7F56", // .20
#if FIXTURE
        Synthetic.ArchivePin
#endif
    };
    readonly string archive;
    bool ArchiveConfirms(string expected,int length) {
        if(String.IsNullOrWhiteSpace(archive))return false;
        if(archive.Length<5||archive[1]!=':'||archive[2]!='\\'||archive.Substring(2).Contains(":")||
           !archive.EndsWith(".zip",StringComparison.OrdinalIgnoreCase)||
           !String.Equals(archive,Path.GetFullPath(archive),StringComparison.OrdinalIgnoreCase)||
           new DriveInfo(Path.GetPathRoot(archive)).DriveType==DriveType.Network)
           throw new IOException("请选择本机保存的原始 ZIP 文件。");
        using(var guard=new Pinned(Path.GetDirectoryName(archive)))
        using(var handle=Open(archive,false,false))
        using(var stream=new FileStream(handle,FileAccess.Read))
        using(var sha=SHA256.Create()){
            if(stream.Length<1||stream.Length>512L*1024*1024||
               !OriginalArchives.Contains(Hash(sha.ComputeHash(stream))))
                throw new IOException("这个 ZIP 与已登记的原包不符。文件均已保留。");
            stream.Position=0;
            using(var zip=new ZipArchive(stream,ZipArchiveMode.Read,true)){
                ZipArchiveEntry found=null;
                foreach(var item in zip.Entries){
                    if(item.Name!="release-manifest.json")continue;
                    if(found!=null)return false;
                    found=item;
                }
                if(found==null||found.Length!=length)return false;
                using(var member=found.Open()){
                    if(Hex(sha.ComputeHash(member))!=expected)
                        throw new IOException("原包与所选程序的清单不同。请为该目录选择同一版本的原包。");
                }
            }
        }
        return true;
    }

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
    public LegacyRemoval(string root,string archivePath=null) {
        archive=archivePath;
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
            if(!Trusted.Contains(hex)&&!ArchiveConfirms(hex,bytes.Length))
                throw new IOException("清单未直接登记。.16 至 .20 可另选原 ZIP 核验。未移除任何文件。");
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
    readonly TextBox path=new TextBox(), zipPath=new TextBox(), review=new TextBox();
    readonly Button browse=new Button(), archive=new Button(), confirm=new Button(), close=new Button();
    readonly Label summary=new Label();
    LegacyRemoval plan;
    bool busy;
    public RemovalWindow(string target) {
        Text="FishToxicology  ·  旧便携版卸载";ClientSize=new Size(676,563);StartPosition=FormStartPosition.CenterScreen;
        AutoScaleMode=AutoScaleMode.Dpi;Font=new Font("Microsoft YaHei UI",10);FormBorderStyle=FormBorderStyle.FixedDialog;
        MaximizeBox=false;BackColor=Color.White;
        var header=new Label{Text="核对并移除旧便携版程序",Font=new Font(Font,FontStyle.Bold)};
        header.SetBounds(24,20,610,30);
        var note=new Label{Text="仅适用于旧便携版。桌面版请从开始菜单卸载。\n保留资料库、个人文献、设置、导出、断点和回执，跳过已修改及未识别文件。"};
        note.SetBounds(24,55,625,54);
        path.SetBounds(24,116,493,32);path.ReadOnly=true;
        browse.Text="选择程序目录";browse.SetBounds(525,112,125,36);
        zipPath.SetBounds(24,162,493,32);zipPath.ReadOnly=true;
        archive.Text="选原 ZIP 核验";archive.SetBounds(525,158,125,36);archive.Enabled=false;
        summary.SetBounds(24,209,626,55);
        review.SetBounds(24,266,626,205);review.Multiline=true;review.ReadOnly=true;review.ScrollBars=ScrollBars.Both;review.WordWrap=false;
        confirm.Text="移除便携程序";confirm.Enabled=false;confirm.SetBounds(388,500,134,38);
        close.Text="关闭";close.SetBounds(535,500,115,38);
        Controls.AddRange(new Control[]{header,note,path,browse,zipPath,archive,summary,review,confirm,close});
        close.Click+=delegate{Close();};
        FormClosing+=(sender,args)=>{if(busy)args.Cancel=true;};
        browse.Click+=delegate{
            using(var dlg=new FolderBrowserDialog{Description="选择包含 FishToxicology.exe 和发行清单的文件夹",ShowNewFolderButton=false}){
                if(dlg.ShowDialog()==DialogResult.OK)Preview(dlg.SelectedPath);
            }
        };
        archive.Click+=delegate{
            using(var dlg=new OpenFileDialog{Title="为所选目录提供对应版本的原始 ZIP（.16 至 .20）",Filter="ZIP 文件|*.zip",CheckFileExists=true,Multiselect=false,RestoreDirectory=true}){
                if(dlg.ShowDialog()==DialogResult.OK)Preview(path.Text,dlg.FileName);
            }
        };
        Shown+=delegate{
            if(target!=null)Preview(target);
            else summary.Text="请选择原程序所在目录。预览不会修改文件。";
        };
        confirm.Click+=delegate{
            if(plan!=null&&MessageBox.Show(this,"仅移除清单中通过核对的 "+plan.Removable.Count+" 个程序文件及发行清单？\n\n"+plan.Root+
                "\n\n资料库、个人资料和修改过的文件会保留。","确认移除旧便携版",MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)==DialogResult.Yes)Apply();
        };
    }
    void Block(bool value){busy=value;browse.Enabled=close.Enabled=!busy;archive.Enabled=!busy&&path.TextLength>0;confirm.Enabled=false;UseWaitCursor=busy;}
    async void Preview(string folder,string original=null){
        Block(true);review.Clear();path.Text=folder;zipPath.Text=original??"仅 .16 至 .20 需要匹配的原包，无需解压。";summary.Text="正在逐项比对清单与文件内容…";plan=null;
        try{
            var next=new LegacyRemoval(folder,original);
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
        if((args.Length==2||args.Length==3)&&args[0]=="--preview"){
            try{
                var plan=new LegacyRemoval(args[1],args.Length==3?args[2]:null);plan.Execute(false);
                Console.WriteLine(new JavaScriptSerializer().Serialize(new {version=plan.Version,files=plan.Removable.Count,bytes=plan.Bytes,held=plan.Held.Count,preserved=plan.Preserved}));return 0;
            }catch(Exception e){Console.Error.WriteLine(e.Message);return 2;}
        }
#if FIXTURE
        if((args.Length==2||args.Length==3)&&args[0]=="--fixture-confirm"){
            try{var plan=new LegacyRemoval(args[1],args.Length==3?args[2]:null);plan.Execute(false);plan.Execute(true);return plan.Held.Count==0?0:4;}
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
