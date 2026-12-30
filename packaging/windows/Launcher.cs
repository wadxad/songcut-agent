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
[assembly: AssemblyDescription("声帧 Agent · 本地歌切")]

class Launcher : Form {
#if OFFLINE
    const string Edition = "离线版";
    const string HelpText = "内置运行组件、分段模型和 Whisper Large-v3 Turbo，安装无需联网。\n请预留 4 GB 空间。安装完成后自动打开 Agent。";
    const string Failure = "离线安装或自检失败。请检查剩余空间并核对安装包的 SHA-256。";
    const bool Offline = true;
#else
    const string Edition = "在线版";
    const string HelpText = "首次安装下载约 982 MB，含 Whisper Large-v3 Turbo 和运行组件。\n官方源不可用时自动切换国内镜像。请预留 4 GB 空间。";
    const string Failure = "组件准备或自检失败。请检查网络连接和剩余空间，重新运行可复用已校验的下载。";
    const bool Offline = false;
#endif
    static readonly string Legacy = Path.Combine(Environment.GetEnvironmentVariable("LOCALAPPDATA"), "SongcutAgent");
    static readonly string Locator = Path.Combine(Legacy,"install.path");
    static string Home, Previous;
    static bool Import, Isolated;
    static string Versions {get{return Path.Combine(Home,"runtime");}}
    static string Pointer {get{return Path.Combine(Versions,"active.txt");}}
    static string Entry {get{return Path.Combine(Home,"SongcutAgent.exe");}}
    static string Target;
    static string Log {get{return Path.Combine(Home,"logs","setup.log");}}
    static readonly string Python = "python.exe";
    static readonly object LogLock = new object();
    static bool busy, logging;
    readonly Label detail = new Label();
    readonly ProgressBar bar = new ProgressBar();
    readonly CheckBox shortcut = new CheckBox();
    readonly Button install = new Button();
    readonly TextBox pathBox = new TextBox();
    readonly Button browse = new Button();
    readonly CheckBox migrate = new CheckBox();

    static string DefaultHome() {
        try {
            if (File.Exists(Locator)) {
                string path=ValidateHome(File.ReadAllText(Locator).Trim());
                if (File.Exists(Path.Combine(path,".songcut-root"))) return path;
            }
        } catch(Exception) {} // Allow a new location when the previous drive is unavailable.
        return Legacy;
    }

    static bool Same(string x, string y) {
        return String.Equals(x,y,StringComparison.OrdinalIgnoreCase);
    }

    static string ValidateHome(string path) {
        path=path.Trim();
        if (!System.Text.RegularExpressions.Regex.IsMatch(path,@"^[a-zA-Z]:[\\/]") ||
            path.Substring(2).IndexOfAny(new[]{':','*','?','"','<','>','|'})>=0)
            throw new Exception("请输入本机绝对路径，例如 D:\\SongcutAgent。");
        path=Path.GetFullPath(path).TrimEnd('\\');
        if (path.Length<=3 || path.Length>110)
            throw new Exception("请选择磁盘内的专用文件夹，路径请控制在 110 个字符内。");
        for (DirectoryInfo d=new DirectoryInfo(path);d!=null;d=d.Parent) {
            if (d.Exists && (d.Attributes & FileAttributes.ReparsePoint)!=0)
                throw new Exception("安装路径不能经过目录链接。");
            if (d.Parent!=null && File.Exists(Path.Combine(d.Parent.FullName,".songcut-root")))
                throw new Exception("请勿安装到另一个声帧目录内部。");
        }
        var drive=new DriveInfo(Path.GetPathRoot(path));
        if (!drive.IsReady || drive.DriveType==DriveType.Network)
            throw new Exception("请选择可用的本地磁盘。");
        bool legacy=Same(path,Legacy);
        string marker=Path.Combine(path,".songcut-root");
        if (File.Exists(marker)) {
            if (File.ReadAllText(marker).Trim()!="songcut-v2") throw new Exception("无法识别该安装目录。");
        } else if (Directory.Exists(path) && Directory.GetFileSystemEntries(path).Length>0 && !legacy) {
            throw new Exception("请选择空文件夹或已有的声帧安装目录，不会覆盖其他文件。");
        }
        foreach(string part in new[]{"runtime","models","config","projects","updates","cache","logs","output","cache\\temp","cache\\downloads","models\\whisper","models\\ina","models\\ced-small","logs\\setup.log","runtime\\active.txt"}) {
            string dir=Path.Combine(path,part);
            if ((File.Exists(dir) || Directory.Exists(dir)) && (File.GetAttributes(dir) & FileAttributes.ReparsePoint)!=0)
                throw new Exception("安装目录内有链接，请换用空目录。");
        }
        return path;
    }

    static void Replace(string tmp,string target) {
        if (File.Exists(target)) File.Replace(tmp,target,null);
        else File.Move(tmp,target);
    }

    static void Save(string dest,string value) {
        string temp=dest+"."+Guid.NewGuid().ToString("N");
        File.WriteAllText(temp,value,new UTF8Encoding(false));
        Replace(temp,dest);
    }

    static void WriteLog(string line) {
        if (logging) lock (LogLock) File.AppendAllText(Log, line + Environment.NewLine, Encoding.UTF8);
    }

    static void Run(string folder, string args, Action<int,string> update) {
        int progress=5;
        string failed="";
        var p = new ProcessStartInfo(Path.Combine(folder, Python), "-I -B -X utf8 " + args) {
            UseShellExecute=false, WorkingDirectory=folder, CreateNoWindow=true,
            RedirectStandardError=true, RedirectStandardOutput=true,
            StandardOutputEncoding=Encoding.UTF8, StandardErrorEncoding=Encoding.UTF8
        };
        foreach (string name in new [] {"DEEPSEEK_API_KEY","DASHSCOPE_API_KEY","PYTHONHOME","PYTHONPATH"})
            p.EnvironmentVariables.Remove(name);
        foreach (string name in new[]{"TMPDIR","TEMP","TMP"})
            p.EnvironmentVariables[name]=Path.Combine(Home,"cache","temp");
        p.EnvironmentVariables["SONGCUT_PREVIOUS"]=Previous;
        p.EnvironmentVariables["SONGCUT_IMPORT"]=Import?"1":"0";
        using (var child = new Process { StartInfo=p }) {
            child.OutputDataReceived += delegate(object sender, DataReceivedEventArgs ev) {
                string line = ev.Data;
                if (line==null) return;
                WriteLog(line);
                if (line.StartsWith("SOURCE ")) update(progress,line.Substring(7));
                if (line.StartsWith("FAILED ")) failed=line.Substring(7);
                if (line.StartsWith("PROGRESS ")) {
                    string[] parts=line.Split(new []{' '},3);
                    if (parts.Length==3 && Int32.TryParse(parts[1],out progress)) update(progress,parts[2]);
                }
            };
            child.ErrorDataReceived += delegate(object sender, DataReceivedEventArgs ev) {
                if (ev.Data!=null) WriteLog(ev.Data);
            };
            child.Start();
            child.BeginOutputReadLine();
            child.BeginErrorReadLine();
            child.WaitForExit();
            if (child.ExitCode!=0 && failed!="")
                throw new Exception("官方源和国内镜像均未能下载或校验以下组件。\n"+failed+
                                    "\n请检查网络后重试，或使用离线版安装到同一目录。");
            if (child.ExitCode!=0)
                throw new Exception(Failure);
        }
    }

    static void InstallModels(string folder, Action<int,string> update) {
        string temp=Path.Combine(Home,"cache","temp",Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(temp);
        try {
            update(87,"正在解压内置分段模型…");
            using (var data=Assembly.GetExecutingAssembly().GetManifestResourceStream("models.zip"))
            using (var zip=new ZipArchive(data,ZipArchiveMode.Read)) zip.ExtractToDirectory(temp);
            Run(folder,"setup_runtime.py models \""+temp+"\""+(Offline?" --offline":""),update);
        } finally {
            try {Directory.Delete(temp,true);} catch(IOException) {} catch(UnauthorizedAccessException) {}
        }
    }

    static bool Ready() {
        if (!File.Exists(Pointer)) return false;
        string id=File.ReadAllText(Pointer).Trim();
        if (!System.Text.RegularExpressions.Regex.IsMatch(id, @"^\d+\.\d+\.\d+-[a-f0-9]{12}$")) return false;
        Target=Path.Combine(Versions,id);
        return File.Exists(Path.Combine(Target,Python)) && File.Exists(Path.Combine(Target,"ready"))
            && File.ReadAllText(Path.Combine(Target,"ready"))==Build.Tag;
    }

    static void Prepare(Action<int,string> update, bool repair) {
        Home=ValidateHome(Home);
        if (File.Exists(Path.Combine(Home,"projects","studio.lock")) ||
            (Import && (File.Exists(Path.Combine(Previous,"projects","studio.lock")) ||
              File.Exists(Path.Combine(Previous,"studio.lock")))))
            throw new Exception("请先关闭正在运行的 Agent，再安装或迁移。");
        bool rebuild=!Ready() || repair || Offline;
        if (rebuild && new DriveInfo(Path.GetPathRoot(Home)).AvailableFreeSpace<4L*1024*1024*1024)
            throw new Exception("目标磁盘剩余空间不足 4 GB。");
        Directory.CreateDirectory(Home);
        Save(Path.Combine(Home,".songcut-root"),"songcut-v2");
        foreach(string part in new[]{"runtime","models","cache\\temp","cache\\downloads","logs","updates","output"})
            Directory.CreateDirectory(Path.Combine(Home,part));
        File.WriteAllText(Log, "Songcut Agent "+Build.Tag+Environment.NewLine, Encoding.UTF8);
        logging=true;
        if (rebuild) {
            string id=Guid.NewGuid().ToString("N").Substring(0,12);
            string stage=Path.Combine(Versions,Build.Version+"-"+id);
            bool activated=false;
            Directory.CreateDirectory(stage);
            try {
                update(2,"正在解压内置 Python 和 Agent…");
                using (var data=Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
                using (var zip=new ZipArchive(data,ZipArchiveMode.Read)) zip.ExtractToDirectory(stage);
#if OFFLINE
                update(4,"正在解压离线组件…");
                using (var data=Assembly.GetExecutingAssembly().GetManifestResourceStream("offline.zip"))
                using (var zip=new ZipArchive(data,ZipArchiveMode.Read)) zip.ExtractToDirectory(Path.Combine(stage,"offline"));
                Run(stage, "setup_runtime.py install-offline", update);
#else
                Run(stage, "setup_runtime.py install \""+Path.Combine(Home,"cache","downloads")+"\"", update);
#endif
                InstallModels(stage,update);
                Run(stage,"setup_runtime.py migrate",update);
                File.WriteAllText(Path.Combine(stage,"ready"), Build.Tag);
                // Some antivirus scanners keep new DLLs open. Activate with a tiny
                // pointer file instead of moving the extracted runtime directory.
                InstallStarter();
                Save(Pointer,Path.GetFileName(stage));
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
            InstallModels(Target,update);
            Run(Target,"setup_runtime.py migrate",update);
            InstallStarter();
        }
        if (!Isolated) {
            Directory.CreateDirectory(Legacy);
            Save(Locator,Home);
        }
        try {Run(Target,"setup_runtime.py cleanup",update);} catch (Exception e) {WriteLog(e.Message);}
        update(100,"Agent 已就绪");
    }

    static void InstallStarter() {
        string next=Entry+"."+Guid.NewGuid().ToString("N");
        using(var data=Assembly.GetExecutingAssembly().GetManifestResourceStream("starter.exe"))
        using(var file=File.Create(next)) data.CopyTo(file);
        Replace(next,Entry);
    }

    static void Launch() {
        Process.Start(new ProcessStartInfo(Entry){ WorkingDirectory=Home, UseShellExecute=false });
    }

    static void Shortcut() {
        dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        string desktop=Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
        dynamic link=shell.CreateShortcut(Path.Combine(desktop,"Songcut Agent.lnk"));
        link.TargetPath=Entry;
        link.Arguments="";
        link.WorkingDirectory=Home;
        link.IconLocation=Entry+",0";
        link.Description="声帧 Agent";
        link.Save();
    }

    void UpdateStatus(int percent,string msg) {
        BeginInvoke((Action)delegate {bar.Value=Math.Min(percent,100); detail.Text=msg;});
    }

    async void StartInstall(bool repair) {
        if (busy) return;
        logging=false;
        busy=true;
        install.Enabled=false;
        shortcut.Enabled=false;
        browse.Enabled=pathBox.Enabled=migrate.Enabled=false;
        install.Text="正在准备";
        try {
            Home=ValidateHome(pathBox.Text);
            Import=migrate.Visible && migrate.Checked;
            await Task.Run(()=>Prepare(UpdateStatus,repair));
            if (shortcut.Checked) {
                try { Shortcut(); }
                catch(Exception) { MessageBox.Show("未能创建桌面快捷方式。可再次双击本程序打开 Agent。"); }
            }
            await Task.Run((Action)Launch);
            busy=false;
            Close();
        } catch (Exception e) {
            busy=false;
            try { if(File.Exists(Log)) WriteLog(e.ToString()); } catch(Exception) {}
            detail.Text="安装未完成，请检查目录或安装日志后重试。";
            MessageBox.Show(e.Message+(logging?"\n\n安装日志\n"+Log:""),Text,MessageBoxButtons.OK,MessageBoxIcon.Warning);
            install.Text="重试";
            install.Enabled=true;
            shortcut.Enabled=true;
            browse.Enabled=pathBox.Enabled=migrate.Enabled=true;
        }
    }

    static bool HasData(string root) {
        return File.Exists(Path.Combine(root,"projects","studio.db")) ||
            File.Exists(Path.Combine(root,"config","settings.db")) ||
            (Same(root,Legacy) && File.Exists(Path.Combine(root,"studio.db")));
    }

    void RefreshPath() {
        try {
            string dest=ValidateHome(pathBox.Text);
            migrate.Visible=HasData(Previous) && !File.Exists(Path.Combine(dest,"projects","studio.db"))
                && !File.Exists(Path.Combine(dest,"config","settings.db"));
            var drive=new DriveInfo(Path.GetPathRoot(dest));
            detail.Text=String.Format("可用 {0:0.0} GB    ·    安装后双击目录内的 SongcutAgent.exe",drive.AvailableFreeSpace/1073741824.0);
        } catch(Exception ex) {migrate.Visible=false;detail.Text=ex.Message;}
    }

    Launcher(bool repair) {
        if (Previous==null) Previous=DefaultHome();
        if (Home==null) Home=Previous;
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
        ClientSize=new Size(620,414);
        var brand=new PictureBox { Image=Icon.ToBitmap(), SizeMode=PictureBoxSizeMode.Zoom };
        brand.SetBounds(32,22,43,43);
        var title=new Label { Text="声帧  Agent",Font=new Font(Font.FontFamily,20,FontStyle.Bold) };
        title.SetBounds(84,20,410,54);
        var help=new Label { Text=HelpText };
        help.SetBounds(30,80,560,52);
        var location=new Label { Text="安装目录    ·    程序、模型、项目、配置、缓存与默认输出" };
        location.SetBounds(30,141,560,28);
        pathBox.SetBounds(33,174,451,30);
        pathBox.Text=Home;
        pathBox.TextChanged+=delegate {RefreshPath();};
        browse.Text="浏览…";
        browse.SetBounds(493,170,94,36);
        browse.Click+=delegate {
            using (var folder=new FolderBrowserDialog()) {
                folder.Description="选择安装位置。非空目录会自动建议使用 SongcutAgent 子目录。";
                if (Directory.Exists(pathBox.Text)) folder.SelectedPath=pathBox.Text;
                if (folder.ShowDialog(this)==DialogResult.OK) {
                    string dest=folder.SelectedPath;
                    try {
                        if (!Same(dest,Legacy) && !File.Exists(Path.Combine(dest,".songcut-root")) &&
                            (dest.Length<=3 || Directory.GetFileSystemEntries(dest).Length!=0))
                            dest=Path.Combine(dest,"SongcutAgent");
                        pathBox.Text=dest;
                    } catch(Exception e) {MessageBox.Show(e.Message);}
                }
            }
        };
        migrate.Text="复制原项目、设置和加密密钥，保留旧数据（请使用个人目录）";
        migrate.Checked=true;
        migrate.SetBounds(32,222,562,30);
        detail.SetBounds(30,267,562,40);
        bar.SetBounds(33,311,554,9);
        shortcut.Text="创建桌面快捷方式";
        shortcut.Checked=true;
        shortcut.SetBounds(32,343,240,42);
        install.Text=repair?"修复并启动":"安装并启动";
        install.SetBounds(447,343,140,42);
        install.FlatStyle=FlatStyle.Flat;
        install.FlatAppearance.BorderSize=0;
        install.BackColor=Color.FromArgb(114,78,226);
        install.ForeColor=Color.White;
        install.Click+=delegate {StartInstall(repair);};
        AcceptButton=install;
        Controls.AddRange(new Control[] {brand,title,help,location,pathBox,browse,migrate,detail,bar,shortcut,install});
        RefreshPath();
        FormClosing+=delegate(object sender,FormClosingEventArgs e){if(busy)e.Cancel=true;};
    }

    [STAThread]
    static int Main(string[] args) {
        bool test=Array.IndexOf(args,"--check")>=0;
        bool repair=Array.IndexOf(args,"--repair")>=0;
        try {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Previous=DefaultHome();
            int index=Array.IndexOf(args,"--dir");
            Home=index<0 ? Previous : args[index+1];
            Import=Array.IndexOf(args,"--import")>=0;
            Isolated=Array.IndexOf(args,"--isolated")>=0;
            if (Isolated) {
                if (!test || index<0 || Import || Directory.Exists(Home))
                    throw new Exception("独立自检需要 --check 和全新安装目录。");
                Previous=Home;
            }
            using (var mutex=new Mutex(false,@"Local\SongcutAgentSetup")) {
                bool acquired;
                try { acquired=mutex.WaitOne(0); } catch(AbandonedMutexException){ acquired=true; }
                if (!acquired) throw new Exception("已有安装任务正在运行，请等待完成。");
                try {
                    if (test) {
                        Prepare((n,s)=>{},repair);
                        return 0;
                    }
                    Application.Run(new Launcher(repair));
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
