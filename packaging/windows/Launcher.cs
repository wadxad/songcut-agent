using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

[assembly: AssemblyTitle("Songcut Agent")]
[assembly: AssemblyProduct("Songcut Agent")]
[assembly: AssemblyDescription("声帧 · 本地歌切工作台")]

class Launcher : Form {
#if OFFLINE
    const string Edition = "离线版";
    const string HelpText = "已内置 Python、音视频工具和分段模型，安装无需联网。\n请预留 3 GB 空间。安装完成后自动打开工作台。";
    const string Failure = "离线安装或自检失败。请检查剩余空间并核对安装包的 SHA-256。";
    const string ModelArgs = "setup_runtime.py models-offline";
#else
    const string Edition = "在线版";
    const string HelpText = "内置 Python，无需管理员权限。首次运行将联网下载约 435 MB，\n请预留 3 GB 空间。安装完成后自动打开工作台。";
    const string Failure = "组件准备或自检失败。请检查网络连接和剩余空间，重新运行可复用已校验的下载。";
    const string ModelArgs = "setup_runtime.py models";
#endif
    static readonly string Home = Path.Combine(Environment.GetEnvironmentVariable("LOCALAPPDATA"), "SongcutAgent");
    static readonly string Versions = Path.Combine(Home, "runtime");
    static readonly string Pointer = Path.Combine(Versions, Build.Tag+".current");
    static string Target;
    static readonly string Log = Path.Combine(Home, "setup.log");
    static readonly string Python = "python.exe";
    static readonly string StartArgs = "-I -B -X utf8 -m songcut_desktop";
    static readonly object LogLock = new object();
    static string missing = "";
    static bool busy;
    readonly Label detail = new Label();
    readonly ProgressBar bar = new ProgressBar();
    readonly CheckBox shortcut = new CheckBox();
    readonly Button install = new Button();

    static void WriteLog(string line) {
        lock (LogLock) File.AppendAllText(Log, line + Environment.NewLine, Encoding.UTF8);
    }

    static void Run(string folder, string args, Action<int,string> update) {
        var p = new ProcessStartInfo(Path.Combine(folder, Python), "-I -B -X utf8 " + args) {
            UseShellExecute=false, WorkingDirectory=folder, CreateNoWindow=true,
            RedirectStandardError=true, RedirectStandardOutput=true,
            StandardOutputEncoding=Encoding.UTF8, StandardErrorEncoding=Encoding.UTF8
        };
        foreach (string name in new [] {"DEEPSEEK_API_KEY","DASHSCOPE_API_KEY","PYTHONHOME","PYTHONPATH"})
            p.EnvironmentVariables.Remove(name);
        using (var child = new Process { StartInfo=p }) {
            child.OutputDataReceived += delegate(object sender, DataReceivedEventArgs ev) {
                string line = ev.Data;
                if (line==null) return;
                WriteLog(line);
                if (line.StartsWith("MISSING ")) missing=line.Substring(8);
                if (line.StartsWith("PROGRESS ")) {
                    string[] parts=line.Split(new []{' '},3);
                    int pct;
                    if (parts.Length==3 && Int32.TryParse(parts[1],out pct)) update(pct,parts[2]);
                }
            };
            child.ErrorDataReceived += delegate(object sender, DataReceivedEventArgs ev) {
                if (ev.Data!=null) WriteLog(ev.Data);
            };
            child.Start();
            child.BeginOutputReadLine();
            child.BeginErrorReadLine();
            child.WaitForExit();
            if (child.ExitCode!=0)
                throw new Exception(Failure);
        }
    }

    static bool Ready() {
        if (!File.Exists(Pointer)) return false;
        string id=File.ReadAllText(Pointer).Trim();
        if (!System.Text.RegularExpressions.Regex.IsMatch(id, "^[a-f0-9]{12}$")) return false;
        Target=Path.Combine(Versions,Build.Version+"-"+id);
        return File.Exists(Path.Combine(Target,Python)) && File.Exists(Path.Combine(Target,"ready"));
    }

    static void Prepare(Action<int,string> update, bool repair) {
        Directory.CreateDirectory(Versions);
        File.WriteAllText(Log, "Songcut Agent "+Build.Tag+Environment.NewLine, Encoding.UTF8);
        missing="";
        if (!Ready() || repair) {
            string id=Guid.NewGuid().ToString("N").Substring(0,12);
            string stage=Path.Combine(Versions,Build.Version+"-"+id);
            bool activated=false;
            Directory.CreateDirectory(stage);
            try {
                update(2,"正在解压内置 Python 和工作台…");
                using (var data=Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
                using (var zip=new ZipArchive(data,ZipArchiveMode.Read)) zip.ExtractToDirectory(stage);
#if OFFLINE
                update(4,"正在解压离线组件和模型…");
                using (var data=Assembly.GetExecutingAssembly().GetManifestResourceStream("offline.zip"))
                using (var zip=new ZipArchive(data,ZipArchiveMode.Read)) zip.ExtractToDirectory(Path.Combine(stage,"offline"));
                Run(stage, "setup_runtime.py install-offline", update);
#else
                Run(stage, "setup_runtime.py install \""+Path.Combine(Home,"downloads")+"\"", update);
#endif
                Run(stage,ModelArgs,update);
                File.WriteAllText(Path.Combine(stage,"ready"), Build.Tag);
                // Some antivirus scanners keep new DLLs open. Activate with a tiny
                // pointer file instead of moving the extracted runtime directory.
                string next=Pointer+"."+id;
                File.WriteAllText(next,id,Encoding.ASCII);
                if (File.Exists(Pointer)) File.Replace(next,Pointer,null);
                else File.Move(next,Pointer);
                activated=true;
                Target=stage;
            } finally {
                // Only the private directory created for this installation can be removed.
                if (!activated && Directory.Exists(stage)) {
                    try { Directory.Delete(stage,true); } catch(IOException) {} catch(UnauthorizedAccessException) {}
                }
            }
        } else {
            Run(Target,"setup_runtime.py verify",update);
            Run(Target,ModelArgs,update);
        }
        update(100,"工作台已就绪");
    }

    static void Launch() {
        var info = new ProcessStartInfo(Path.Combine(Target,Python),StartArgs) {
            WorkingDirectory=Target, UseShellExecute=false, CreateNoWindow=true
        };
        using (var app = Process.Start(info)) {
            if (app.WaitForExit(3500) && app.ExitCode!=0)
                throw new Exception("工作台启动失败。请关闭工作台后重新运行安装器并加上 --repair。");
        }
    }

    static void Shortcut() {
        dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        string desktop=Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
        dynamic link=shell.CreateShortcut(Path.Combine(desktop,"Songcut Agent.lnk"));
        link.TargetPath=Path.Combine(Target,"pythonw.exe");
        link.Arguments=StartArgs;
        link.WorkingDirectory=Target;
        link.IconLocation=Path.Combine(Target,"Songcut.ico")+",0";
        link.Description="声帧 Agent";
        link.Save();
    }

    void UpdateStatus(int percent,string msg) {
        BeginInvoke((Action)delegate {bar.Value=Math.Min(percent,100); detail.Text=msg;});
    }

    async void StartInstall(bool repair) {
        if (busy) return;
        busy=true;
        install.Enabled=false;
        shortcut.Enabled=false;
        install.Text="正在准备";
        try {
            await Task.Run(()=>Prepare(UpdateStatus,repair));
            if (shortcut.Checked) {
                try { Shortcut(); }
                catch(Exception) { MessageBox.Show("未能创建桌面快捷方式。可再次双击本程序打开工作台。"); }
            }
            if (missing!="") MessageBox.Show("暂时无法准备"+missing+"。可先手动剪辑。联网后运行安装器并加上 --models 可重试。","模型下载未完成");
            await Task.Run((Action)Launch);
            busy=false;
            Close();
        } catch (Exception e) {
            busy=false;
            WriteLog(e.ToString());
            detail.Text="安装未完成，检查安装日志后可点击重试。";
            MessageBox.Show(e.Message+"\n\n安装日志\n"+Log,Text,MessageBoxButtons.OK,MessageBoxIcon.Warning);
            install.Text="重试";
            install.Enabled=true;
            shortcut.Enabled=true;
        }
    }

    Launcher(bool repair) {
        Text="声帧 Agent  ·  "+Edition+"  ·  "+Build.Version;
        Icon=new Icon(Assembly.GetExecutingAssembly().GetManifestResourceStream("Songcut.ico"),128,128);
        Font=new Font("Microsoft YaHei UI",10);
        AutoScaleMode=AutoScaleMode.Dpi;
        AutoScaleDimensions=new SizeF(96,96);
        BackColor=Color.White;
        ForeColor=Color.FromArgb(33,36,64);
        StartPosition=FormStartPosition.CenterScreen;
        FormBorderStyle=FormBorderStyle.FixedDialog;
        MaximizeBox=false;
        ClientSize=new Size(536,288);
        var brand=new PictureBox { Image=Icon.ToBitmap(), SizeMode=PictureBoxSizeMode.Zoom };
        brand.SetBounds(32,22,43,43);
        var title=new Label { Text="声帧  Agent",Font=new Font(Font.FontFamily,20,FontStyle.Bold) };
        title.SetBounds(84,20,410,54);
        var help=new Label { Text=HelpText };
        help.SetBounds(30,83,485,56);
        detail.Text="安装到当前用户的本地应用目录";
        detail.SetBounds(30,151,480,28);
        bar.SetBounds(33,184,470,9);
        shortcut.Text="创建桌面快捷方式";
        shortcut.Checked=true;
        shortcut.SetBounds(32,217,240,42);
        install.Text=repair?"修复并启动":"安装并启动";
        install.SetBounds(364,218,140,42);
        install.FlatStyle=FlatStyle.Flat;
        install.FlatAppearance.BorderSize=0;
        install.BackColor=Color.FromArgb(114,78,226);
        install.ForeColor=Color.White;
        install.Click+=delegate {StartInstall(repair);};
        AcceptButton=install;
        Controls.AddRange(new Control[] {brand,title,help,detail,bar,shortcut,install});
        FormClosing+=delegate(object sender,FormClosingEventArgs e){if(busy)e.Cancel=true;};
    }

    [STAThread]
    static int Main(string[] args) {
        bool test=Array.IndexOf(args,"--check")>=0;
        bool repair=Array.IndexOf(args,"--repair")>=0;
        bool models=Array.IndexOf(args,"--models")>=0;
        try {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Directory.CreateDirectory(Home);
            using (var mutex=new Mutex(false,@"Local\SongcutAgentSetup")) {
                bool acquired;
                try { acquired=mutex.WaitOne(0); } catch(AbandonedMutexException){ acquired=true; }
                if (!acquired) throw new Exception("已有安装任务正在运行，请等待完成。");
                try {
                    if (test) {
                        Prepare((n,s)=>{},false);
                        return missing==""?0:2;
                    }
                    if (Ready() && !repair && !models) Launch();
                    else Application.Run(new Launcher(repair));
                } finally { mutex.ReleaseMutex(); }
            }
            return 0;
        } catch(Exception e) {
            try { WriteLog(e.ToString()); } catch (Exception) {}
            if (!test) MessageBox.Show(e.Message,"声帧 Agent");
            return 1;
        }
    }
}
