using System;
using System.Diagnostics;
using System.IO;
using System.Text.RegularExpressions;
using System.Windows.Forms;

static class Start {
    [STAThread]
    static void Main() {
        try {
            string root=AppDomain.CurrentDomain.BaseDirectory;
            string active=File.ReadAllText(Path.Combine(root,"runtime","active.txt")).Trim();
            if (!Regex.IsMatch(active,@"^\d+\.\d+\.\d+-[a-f0-9]{12}$")) throw new InvalidDataException();
            string target=Path.Combine(root,"runtime",active);
            if (!File.Exists(Path.Combine(target,"ready"))) throw new InvalidDataException();
            var info=new ProcessStartInfo(Path.Combine(target,"pythonw.exe"),"-I -B -X utf8 -m songcut_desktop") {
                WorkingDirectory=target, UseShellExecute=false, CreateNoWindow=true
            };
            string temp=Path.Combine(root,"cache","temp");
            Directory.CreateDirectory(temp);
            foreach (string key in new[]{"TEMP","TMP","TMPDIR"}) info.EnvironmentVariables[key]=temp;
            info.EnvironmentVariables["PYTHONPYCACHEPREFIX"]=Path.Combine(root,"cache","bytecode");
            using (var p=Process.Start(info)) {
                if (p.WaitForExit(3500) && p.ExitCode!=0) throw new Exception("启动自检失败。");
            }
        } catch (Exception e) {
            MessageBox.Show("Agent 启动失败。请运行安装器，选择原目录修复。\n"+e.Message,"声帧 Agent");
        }
    }
}
