using System;
using System.IO;
using System.Text;
using System.Security.Cryptography;
using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Threading;
using System.Windows.Forms;
using System.Drawing;
using System.Runtime.InteropServices;
using System.ComponentModel;
using System.Web.Script.Serialization;
using System.Collections.Generic;
class Launcher {
 static readonly string Home=Path.GetDirectoryName(System.Reflection.Assembly.GetExecutingAssembly().Location);
#if DESKTOP_V2
 static readonly string Working=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"FishToxicology","Desktop2");
 static readonly string Prefix=@"Local\FishToxicology-Desktop-v2";
#else
 static readonly string Working=Home;
 static readonly string Prefix="Local\\FishToxicology-"+Hash(Home.ToLowerInvariant()).Substring(0,24);
#endif
 static readonly string State=Path.Combine(Working,"runtime","session.json");
 static Process Child; static IntPtr Job; static string Token,Run,StopName; static int Port;
 static Mutex Single; static bool OwnMutex,Ready,Uncontained; static EventWaitHandle StopSignal;
 static bool Headless,NoBrowser; static NotifyIcon Tray;
 static StartupWindow Splash;
 static void CloseStartup(){if(Splash!=null){Splash.Dispose();Splash=null;}}
 static string Phase="starting",Reason="",Cleanup="not-started"; static int Outcome=2;
 static object LogLock=new object();
 static JavaScriptSerializer Json=new JavaScriptSerializer(){MaxJsonLength=1024*1024};
 [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern IntPtr CreateJobObject(IntPtr a,string name);
 [DllImport("kernel32.dll",SetLastError=true)] static extern bool SetInformationJobObject(IntPtr j,int c,IntPtr p,uint n);
 [DllImport("kernel32.dll",SetLastError=true)] static extern bool QueryInformationJobObject(IntPtr j,int c,out Accounting p,uint n,IntPtr length);
 [DllImport("kernel32.dll",SetLastError=true)] static extern bool AssignProcessToJobObject(IntPtr j,IntPtr p);
 [DllImport("kernel32.dll",SetLastError=true)] static extern bool TerminateJobObject(IntPtr j,uint exitCode);
 [DllImport("kernel32.dll",SetLastError=true)] static extern bool CloseHandle(IntPtr p);
 [DllImport("kernel32.dll",SetLastError=true)] static extern bool TerminateProcess(IntPtr p,uint exitCode);
 [DllImport("kernel32.dll",SetLastError=true)] static extern uint WaitForSingleObject(IntPtr p,uint milliseconds);
 [DllImport("kernel32.dll",SetLastError=true)] static extern uint ResumeThread(IntPtr t);
 [DllImport("kernel32.dll",SetLastError=true)] static extern bool SetHandleInformation(IntPtr h,uint mask,uint flags);
 [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern IntPtr CreateFile(string name,uint access,uint share,IntPtr security,uint mode,uint flags,IntPtr template);
 [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern bool CreateProcess(string app,StringBuilder command,IntPtr pa,IntPtr ta,bool inherit,uint flags,IntPtr env,string cwd,ref Startup si,out ProcInfo pi);
 [StructLayout(LayoutKind.Sequential)] struct Basic {public long a,b;public uint flags;public UIntPtr min,max;public uint active;public UIntPtr affinity;public uint priority,scheduling;}
 [StructLayout(LayoutKind.Sequential)] struct IO {public ulong a,b,c,d,e,f;}
 [StructLayout(LayoutKind.Sequential)] struct Limits {public Basic basic;public IO io;public UIntPtr a,b,c,d;}
 [StructLayout(LayoutKind.Sequential)] struct Accounting {public long a,b,c,d;public uint faults,total,active,terminated;}
 [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)] struct Startup {
  public uint cb;public string reserved,desktop,title;public uint x,y,xsize,ysize,xchars,ychars,fill,flags;public ushort show,reserved2;public IntPtr reservedPtr,input,output,error;
 }
 [StructLayout(LayoutKind.Sequential)] struct ProcInfo {public IntPtr process,thread;public uint pid,tid;}
 static Exception Native(string action){return new Win32Exception(Marshal.GetLastWin32Error(),action);}
 static void JobStart() {
  Job=CreateJobObject(IntPtr.Zero,null);if(Job==IntPtr.Zero)throw Native("无法创建独立运行任务。");
  Limits l=new Limits();l.basic.flags=0x2000;int n=Marshal.SizeOf(l);IntPtr p=Marshal.AllocHGlobal(n);
  try {Marshal.StructureToPtr(l,p,false);if(!SetInformationJobObject(Job,9,p,(uint)n))throw Native("无法设置退出保护。");}finally{Marshal.FreeHGlobal(p);}
 }
 static uint Active(){Accounting a;if(!QueryInformationJobObject(Job,1,out a,(uint)Marshal.SizeOf(typeof(Accounting)),IntPtr.Zero))throw Native("无法核对后台退出状态。");return a.active;}
 static string Q(string s){return "\""+s.Replace("\"","\\\"")+"\"";}
 static string Hash(string v){using(var s=SHA256.Create())return BitConverter.ToString(s.ComputeHash(Encoding.UTF8.GetBytes(v))).Replace("-","").ToLowerInvariant();}
 static void Atomic(string path,object value) {
  string tmp=path+"."+Run+".pending";File.WriteAllText(tmp,Json.Serialize(value),new UTF8Encoding(false));
  var deadline=Stopwatch.StartNew();
  while(true){
   try{if(File.Exists(path))File.Replace(tmp,path,null);else File.Move(tmp,path);return;}
   catch(IOException e){int code=e.HResult&0xffff;if((code!=32&&code!=33)||deadline.ElapsedMilliseconds>=2000)throw;Thread.Sleep(20);}
  }
 }
 static void Publish() {
  Atomic(State,new {schema="fish-portable-session-v2",run_id=Run,home=Home,launcher_pid=Process.GetCurrentProcess().Id,
   launcher_started_ticks=Process.GetCurrentProcess().StartTime.ToUniversalTime().Ticks.ToString(),backend_pid=Child==null?0:Child.Id,
   port=Port,token=(Phase=="failed"||Phase=="stopped")?null:Token,stop_event=StopName,status=Phase,reason=Reason,ready=Phase=="ready"&&Ready,exit_code=Outcome,
   cleanup=Cleanup,updated_utc=DateTime.UtcNow.ToString("o")});
 }
 static string Request(string method,string route,int port,string token) {
  var w=(HttpWebRequest)WebRequest.Create("http://127.0.0.1:"+port+route);w.Proxy=null;w.Method=method;
  w.Timeout=1000;w.ReadWriteTimeout=1000;w.Headers["X-Portable-Session"]=token;if(method=="POST")w.ContentLength=0;
  using(var r=w.GetResponse())using(var sr=new StreamReader(r.GetResponseStream(),Encoding.UTF8))return sr.ReadToEnd();
 }
 static Dictionary<string,object> ReadState(){using(var f=new FileStream(State,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete))using(var r=new StreamReader(f,Encoding.UTF8))return Json.Deserialize<Dictionary<string,object>>(r.ReadToEnd());}
 static Process ValidOwner(Dictionary<string,object> s) {
  if((string)s["schema"]!="fish-portable-session-v2"||!String.Equals((string)s["home"],Home,StringComparison.OrdinalIgnoreCase))throw new InvalidDataException("运行记录不属于此软件目录。");
  var p=Process.GetProcessById(Convert.ToInt32(s["launcher_pid"]));
  if(p.Id==Process.GetCurrentProcess().Id||!String.Equals(p.MainModule.FileName,Path.Combine(Home,"FishToxicology.exe"),StringComparison.OrdinalIgnoreCase)||
     p.StartTime.ToUniversalTime().Ticks.ToString()!=(string)s["launcher_started_ticks"]) {p.Dispose();throw new InvalidDataException("运行进程与记录不符，未停止其他程序。");}
  IntPtr heldHandle=p.Handle; // Retain the process identity and exit status before it can exit.
  return p;
 }
 static bool Healthy(Dictionary<string,object> s) {
  try {
   var h=Json.Deserialize<Dictionary<string,object>>(Request("GET","/api/portable-launch/health",Convert.ToInt32(s["port"]),(string)s["token"]));
   return String.Equals((string)h["home"],Home,StringComparison.OrdinalIgnoreCase)&&(string)h["run_id"]==(string)s["run_id"]&&Convert.ToInt32(h["backend_pid"])==Convert.ToInt32(s["backend_pid"])&&Convert.ToBoolean(h["running"]);
  }catch(WebException){return false;}
 }
 static bool TakeMutex() {try{return Single.WaitOne(0);}catch(AbandonedMutexException){return true;}}
 static int Quit() {
  using(var m=new Mutex(false,Prefix)){
   bool free=false;try{free=m.WaitOne(0);}catch(AbandonedMutexException){free=true;}
   if(free){m.ReleaseMutex();Log("quit: no running instance");return 3;}
  }
  Process owner=null;Dictionary<string,object> s=null;
  var limit=Stopwatch.StartNew();
  while(limit.ElapsedMilliseconds<5000){
   try{s=ReadState();if((string)s["status"]=="starting"||(string)s["status"]=="ready"||(string)s["status"]=="stopping"){owner=ValidOwner(s);break;}}
   catch(IOException){}catch(ArgumentException){}catch(InvalidOperationException){}catch(KeyNotFoundException){}catch(InvalidDataException){}
   Thread.Sleep(25);
  }
  if(owner==null)throw new Exception("未找到可核对的本目录运行进程；没有停止其他程序。");
  using(owner){
   string expected=Prefix+"-stop-"+(string)s["run_id"];
   if((string)s["stop_event"]!=expected)throw new Exception("停止事件与当前运行记录不符。");
   using(var e=EventWaitHandle.OpenExisting(expected))e.Set();
   if(!owner.WaitForExit(20000))throw new Exception("退出等待超时：主启动器仍在运行；退出未完成。");
   var final=Json.Deserialize<Dictionary<string,object>>(File.ReadAllText(Path.Combine(Working,"runtime","logs","result-"+(string)s["run_id"]+".json"),Encoding.UTF8));
   if((string)final["run_id"]!=(string)s["run_id"]||(string)final["cleanup"]!="complete"||
      (string)final["status"]!="stopped"||Convert.ToInt32(final["exit_code"])!=0||owner.ExitCode!=0)
    throw new Exception("主程序未正常退出；进程返回 "+owner.ExitCode+"。请查看 runtime\\logs。");
   Log("quit confirmed run="+s["run_id"]+" owner_exit=0 cleanup=complete");return 0;
  }
 }
 static bool ExistingReady() {
  try {var s=ReadState();if((string)s["status"]!="ready")return false;
   using(var p=ValidOwner(s)){if(p.HasExited||!Healthy(s))return false;}
   if(!NoBrowser)Browser(Convert.ToInt32(s["port"]));return true;
  }catch(IOException){return false;}catch(ArgumentException){return false;}catch(InvalidOperationException){return false;}catch(KeyNotFoundException){return false;}catch(InvalidDataException){return false;}
 }
 static void Browser(int port){Process.Start(new ProcessStartInfo("http://127.0.0.1:"+port+"/?view=1&tab=data"){UseShellExecute=true});}
 static void Log(string text){lock(LogLock){Directory.CreateDirectory(Path.Combine(Working,"runtime","logs"));string name=OwnMutex?"launcher.log":"command-"+Process.GetCurrentProcess().Id+".log";File.AppendAllText(Path.Combine(Working,"runtime","logs",name),DateTime.UtcNow.ToString("o")+" "+text+Environment.NewLine,new UTF8Encoding(false));}}
 static void Error(Exception e){try{Log(e.ToString());}catch{}if(!Headless)MessageBox.Show(e.Message+"\n\n详情见 "+Path.Combine(Working,"runtime","logs")+"。","鱼类毒性研究数据库",MessageBoxButtons.OK,MessageBoxIcon.Error);}
 static Exception StartupFailure(int code){
#if DESKTOP_V2
  switch(code){
   case 21:return new Exception("管理数据库未通过完整性检查。请保留现有文件，从开始菜单打开「恢复管理记录」，选择最近的可用备份。");
   case 22:return new Exception("无法确认管理目录的归属。请检查该目录或上级文件夹是否包含链接或重定向。");
   case 23:return new Exception("管理记录正在使用。请先退出其他正在运行的版本或恢复工具，再启动软件。");
   case 24:return new Exception("无法访问本机管理目录。请核对当前账户的读取和写入权限。");
   case 25:return new Exception("本机管理目录所在磁盘空间不足。请腾出空间后重试。");
   case 26:return new Exception("本机端口刚被其他程序占用。重新打开软件会自动选择可用端口。");
   case 27:return new Exception("管理记录来自不兼容的版本。请使用保存这些记录的相应版本打开。");
   case 28:return new Exception("找不到当前选用的管理文件。请保留原件，从开始菜单打开「恢复管理记录」。");
  }
#endif
  return new Exception("本机服务启动失败，返回 "+code+"。请查看 backend-"+Run+".log。");
 }
 static int FreePort(int preferred){var s=new Socket(AddressFamily.InterNetwork,SocketType.Stream,ProtocolType.Tcp);s.ExclusiveAddressUse=true;try{s.Bind(new IPEndPoint(IPAddress.Loopback,preferred));return ((IPEndPoint)s.LocalEndPoint).Port;}catch(SocketException){s.Dispose();s=new Socket(AddressFamily.InterNetwork,SocketType.Stream,ProtocolType.Tcp);s.ExclusiveAddressUse=true;s.Bind(new IPEndPoint(IPAddress.Loopback,0));return ((IPEndPoint)s.LocalEndPoint).Port;}finally{s.Dispose();}}
 static void StartOwned(string py,string boot,string app,string config) {
  string tmp=Path.Combine(Working,"runtime","tmp");Environment.SetEnvironmentVariable("TEMP",tmp);Environment.SetEnvironmentVariable("TMP",tmp);Environment.SetEnvironmentVariable("PYTHONDONTWRITEBYTECODE","1");
  // The child is suspended until job membership is established, so its descendants cannot escape.
  using(var output=new FileStream(Path.Combine(Working,"runtime","logs","backend-"+Run+".log"),FileMode.CreateNew,FileAccess.Write,FileShare.ReadWrite))
  using(var input=new Microsoft.Win32.SafeHandles.SafeFileHandle(CreateFile("NUL",0x80000000,3,IntPtr.Zero,3,0,IntPtr.Zero),true)){
   if(input.IsInvalid)throw Native("无法打开后台输入。");
   IntPtr oh=output.SafeFileHandle.DangerousGetHandle(),ih=input.DangerousGetHandle();
   if(!SetHandleInformation(oh,1,1)||!SetHandleInformation(ih,1,1))throw Native("无法连接后台日志。");
   Startup si=new Startup();si.cb=(uint)Marshal.SizeOf(si);si.flags=0x100;si.input=ih;si.output=oh;si.error=oh;
   ProcInfo pi;
   string args=Q(py)+" -I -B -X utf8 "+Q(boot)+" --port "+Port+" --token "+Token+" --run-id "+Run+" --stop-event "+Q(StopName)+(config==null?"":" --config "+Q(config));
   if(!CreateProcess(py,new StringBuilder(args),IntPtr.Zero,IntPtr.Zero,true,0x08000004,IntPtr.Zero,app,ref si,out pi))throw Native("后台进程无法启动。");
   try {
    if(!AssignProcessToJobObject(Job,pi.process))throw Native("无法将后台归入本软件退出保护。");
    Child=Process.GetProcessById((int)pi.pid);
    IntPtr heldChildHandle=Child.Handle;
    Publish(); // Child is still suspended here; cancellation already has an owned process.
    if(ResumeThread(pi.thread)==0xffffffff)throw Native("无法继续启动后台。");
   }catch{
    if(!TerminateProcess(pi.process,2)||WaitForSingleObject(pi.process,5000)!=0){Uncontained=true;Cleanup="unconfirmed-created-process";throw new Exception("后台创建失败，未能确认已创建进程结束。请保留日志；未停止其他程序。");}
    throw;
   }
   finally{CloseHandle(pi.thread);CloseHandle(pi.process);}
  }
 }
 static bool StopRequested(){return StopSignal!=null&&StopSignal.WaitOne(0);}
 static void RequestStop(){if(StopSignal!=null)StopSignal.Set();}
 static void CleanupOwned(bool requested) {
  if(Job==IntPtr.Zero){Cleanup="complete";return;}
  bool forcedStartup=false;Exception failure=null;
  if(Child!=null&&!Child.HasExited){
   if(requested){try{Request("POST","/api/portable-launch/shutdown",Port,Token);}catch(WebException){}}
   if(!Child.WaitForExit(requested&&Ready?12000:1000)){
    if(requested&&!Ready)forcedStartup=true;
    else if(requested)failure=new Exception("后台未在期限内正常退出；已结束本软件所属进程，退出仍记为失败。");
   }
  }
  int? childExit=Child!=null&&Child.HasExited?(int?)Child.ExitCode:null;
  if(requested&&childExit.HasValue&&childExit.Value!=0)failure=new Exception("退出期间后台异常结束，返回 "+childExit.Value+"。");
  if(Active()>0&&!TerminateJobObject(Job,0))throw Native("无法结束本软件附属进程。");
  var watch=Stopwatch.StartNew();while(Active()>0&&watch.ElapsedMilliseconds<3000)Thread.Sleep(20);
  if(Active()!=0)throw new Exception("本软件仍有附属进程，退出未完成。");
  if(!CloseHandle(Job))throw Native("无法关闭本软件进程任务。");Job=IntPtr.Zero;
  if(Uncontained)throw new Exception("Job内进程已结束，但仍无法确认创建失败的独立进程状态。");
  Cleanup="complete";Log("cleanup run="+Run+" method="+(forcedStartup?"cancel-during-start":"graceful-or-fault")+" active=0");
  if(failure!=null)throw failure;
 }
 [DllImport("kernel32.dll")] static extern bool AttachConsole(int processId);
 static int Tool(string[] args) {
  AttachConsole(-1);Console.OutputEncoding=new UTF8Encoding(false);try{Console.SetOut(new StreamWriter(Console.OpenStandardOutput()){AutoFlush=true});Console.SetError(new StreamWriter(Console.OpenStandardError()){AutoFlush=true});}catch{}
  string app=Path.Combine(Home,"software","app"),py=Path.Combine(app,"software","runtime","python","python.exe");
  var words=new List<string>();words.Add("-I -B -X utf8");words.Add(Q(Path.Combine(app,"portable_tools.py")));for(int i=1;i<args.Length;i++)words.Add(Q(args[i]));
  var info=new ProcessStartInfo(py,String.Join(" ",words));info.UseShellExecute=false;info.CreateNoWindow=true;info.WorkingDirectory=app;info.RedirectStandardOutput=true;info.RedirectStandardError=true;info.StandardOutputEncoding=Encoding.UTF8;info.StandardErrorEncoding=Encoding.UTF8;
  Directory.CreateDirectory(Path.Combine(Working,"runtime","tmp"));info.EnvironmentVariables["TEMP"]=Path.Combine(Working,"runtime","tmp");info.EnvironmentVariables["TMP"]=info.EnvironmentVariables["TEMP"];info.EnvironmentVariables["PYTHONDONTWRITEBYTECODE"]="1";
  var child=Process.Start(info);var output=child.StandardOutput.ReadToEndAsync();var error=child.StandardError.ReadToEndAsync();child.WaitForExit();Console.Write(output.Result);Console.Error.Write(error.Result);Log("tool exit="+child.ExitCode);return child.ExitCode;
 }
 static int RunMain(string[] args){
  bool quit=Array.IndexOf(args,"--quit")>=0;string config=null;int preferred=8810;
  for(int i=0;i<args.Length;i++){if(args[i]=="--config"&&i+1<args.Length)config=args[++i];else if(args[i]=="--port"&&i+1<args.Length)preferred=Int32.Parse(args[++i]);}
  if(quit)return Quit();
  if(preferred<1024||preferred>65535)throw new Exception("端口范围无效。");
  Single=new Mutex(false,Prefix);
  var waiting=Stopwatch.StartNew();
  while(!(OwnMutex=TakeMutex())){
   if(!Headless && StartupWindow.NotifyIfStarting(Prefix+"-startup-window"))return 0;
   if(ExistingReady())return 0;
   #if DESKTOP_V2
   try{var other=ReadState();if(!String.Equals((string)other["home"],Home,StringComparison.OrdinalIgnoreCase))
      throw new ApplicationException("另一个版本仍在使用资料库。请先从通知区域退出该版本。");}catch(IOException){}
#endif
   if(waiting.ElapsedMilliseconds>120000)throw new Exception("此目录的程序仍在启动或退出；没有启动重复后台。");
   Thread.Sleep(100);
  }
  if(!Headless){Application.EnableVisualStyles();Splash=new StartupWindow(Prefix+"-startup-window");}
  Directory.CreateDirectory(Path.Combine(Working,"runtime","logs"));Directory.CreateDirectory(Path.Combine(Working,"runtime","tmp"));
  Run=Guid.NewGuid().ToString("N");StopName=Prefix+"-stop-"+Run;StopSignal=new EventWaitHandle(false,EventResetMode.ManualReset,StopName);
  byte[] key=new byte[32];using(var rng=RandomNumberGenerator.Create())rng.GetBytes(key);Token=BitConverter.ToString(key).Replace("-","").ToLowerInvariant();Port=FreePort(preferred);
  string app=Path.Combine(Home,"software","app"),py=Path.Combine(app,"software","runtime","python","python.exe"),boot=Path.Combine(app,"portable_boot.py");
  Publish();
  if(!File.Exists(py)||!File.Exists(boot))throw new Exception("软件文件不完整，请从可信安装包恢复程序文件。");
  if(StopRequested()){Reason="cancelled_during_start";return 0;}
  if(Splash!=null)Splash.SetStage("正在启动本地服务…");
  JobStart();StartOwned(py,boot,app,config);
  if(Splash!=null)Splash.SetStage("正在等待数据库就绪…");
  var starting=Stopwatch.StartNew();
  while(!Ready){
   if(Child.HasExited){if(StopRequested()&&Child.ExitCode==0){Reason="cancelled_during_start";return 0;}throw StartupFailure(Child.ExitCode);}
   if(StopRequested()){Reason="cancelled_during_start";return 0;}
   try{var h=Json.Deserialize<Dictionary<string,object>>(Request("GET","/api/portable-launch/health",Port,Token));
    if(!String.Equals((string)h["home"],Home,StringComparison.OrdinalIgnoreCase)||(string)h["run_id"]!=Run||Convert.ToInt32(h["backend_pid"])!=Child.Id||!Convert.ToBoolean(h["running"]))throw new Exception("就绪应答来自另一软件目录。");
    if(StopRequested()){Reason="cancelled_during_start";return 0;}
    Ready=true;
   }catch(WebException){}
   if(!Ready&&starting.ElapsedMilliseconds>90000){
    string progress=Path.Combine(Working,"runtime","discovery-"+Run+".progress");
    if(!File.Exists(progress)||(DateTime.UtcNow-File.GetLastWriteTimeUtc(progress)).TotalSeconds>90)
     throw new Exception("后台启动超时，请查看日志。");
    if(Splash!=null)Splash.SetStage("正在校验已有资料，完成后自动打开…");
   }
   if(!Ready)StopSignal.WaitOne(100);
  }
  Phase="ready";Publish();Log("ready run="+Run+" port="+Port+" backend="+Child.Id);
  if(!NoBrowser){if(Splash!=null)Splash.SetStage("正在打开浏览器…");Browser(Port);}
  CloseStartup();
  if(Headless){
   while(!StopRequested()){
    if(Child.HasExited)throw new Exception("后台意外退出，返回 "+Child.ExitCode+"。请查看 runtime\\logs\\backend-"+Run+".log。");
    StopSignal.WaitOne(50);
   }
  }else{
   Tray=new NotifyIcon();
#if DESKTOP_V2
   Tray.Icon=Icon.ExtractAssociatedIcon(Path.Combine(Home,"FishToxicology.exe"))??SystemIcons.Application;
#else
   Tray.Icon=SystemIcons.Application;
#endif
   Tray.Text="鱼类毒性研究数据库";Tray.Visible=true;
   var menu=new ContextMenuStrip();menu.Items.Add("打开数据库",null,(s,e)=>Browser(Port));menu.Items.Add("退出",null,(s,e)=>RequestStop());Tray.ContextMenuStrip=menu;Tray.DoubleClick+=(s,e)=>Browser(Port);
   using(var timer=new System.Windows.Forms.Timer()){timer.Interval=100;timer.Tick+=(s,e)=>{if(StopRequested()||Child.HasExited)Application.Exit();};timer.Start();Application.Run();}
   if(!StopRequested())throw new Exception("后台意外退出，返回 "+Child.ExitCode+"。请查看日志。");
  }
  Reason="requested_stop";return 0;
 }
 [STAThread] static int Main(string[] args) {
  Headless=Array.IndexOf(args,"--headless")>=0;NoBrowser=Headless||Array.IndexOf(args,"--no-browser")>=0;
#if !DESKTOP_V2
  if(args.Length>0&&args[0]=="--tool"){Headless=true;try{return Tool(args);}catch(Exception e){Error(e);return 2;}}
#else
  Environment.SetEnvironmentVariable("FISH_V2_STATE",Working);
#endif
  Exception report=null;
  try{Outcome=RunMain(args);}catch(Exception e){Reason=e.Message;Outcome=2;report=e;try{Log(e.ToString());}catch{}}
  finally{
   CloseStartup();
   if(OwnMutex){
    try{
     Phase="stopping";if(Run!=null)Publish();
     CleanupOwned(Outcome==0&&StopRequested());
    }catch(Exception e){Reason=e.Message;Outcome=2;report=e;try{Log(e.ToString());}catch{}}
    finally{
     if(Job!=IntPtr.Zero){if(!CloseHandle(Job)){Outcome=2;Reason="作业句柄关闭失败。";}Job=IntPtr.Zero;}
     Phase=Outcome==0?"stopped":"failed";
     try{if(Run!=null){Publish();Atomic(Path.Combine(Working,"runtime","logs","result-"+Run+".json"),ReadState());Log("finished run="+Run+" exit="+Outcome+" reason="+Reason);}}catch(Exception e){Outcome=2;report=e;}
     if(Run!=null){try{File.Delete(Path.Combine(Working,"runtime","discovery-"+Run+".progress"));}catch(IOException){}catch(UnauthorizedAccessException){}}
     if(StopSignal!=null)StopSignal.Dispose();
     Single.ReleaseMutex();
    }
   }
   if(Tray!=null)Tray.Dispose();if(Single!=null)Single.Dispose();if(Child!=null)Child.Dispose();
  }
  if(report!=null)Error(report); // UI error dialogs cannot delay owned-process cleanup.
  return Outcome;
 }
}
