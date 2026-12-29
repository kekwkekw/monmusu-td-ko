using System;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Management.Automation;
using System.Reflection;
using System.Security.Cryptography;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

[assembly: System.Runtime.Versioning.TargetFramework(".NETFramework,Version=v4.8")]

namespace MonmusuSetup
{
    // The CLI and window call the same scripts bundled at build time. No external
    // command line, profile or execution-policy change is required.
    static class Program
    {
        public static readonly string Root = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
        public const string GameExe = "monster_musume_tdx.exe";

        [STAThread]
        static int Main(string[] args)
        {
            AppContext.SetSwitch("Switch.System.IO.UseLegacyPathHandling", false);
            AppContext.SetSwitch("Switch.System.IO.BlockLongPaths", false);
            try {
                if (args.Length == 0) {
                    Application.EnableVisualStyles();
                    Application.SetCompatibleTextRenderingDefault(false);
                    Application.Run(new SetupForm());
                } else {
                    Console.SetOut(new StreamWriter(Console.OpenStandardOutput(),new System.Text.UTF8Encoding(false)){AutoFlush=true});
                    Console.SetError(new StreamWriter(Console.OpenStandardError(),new System.Text.UTF8Encoding(false)){AutoFlush=true});
                    if (args.Length != 2 || !new[]{"plan","apply","repair","restore"}.Contains(args[0]))
                        throw new ArgumentException("Setup.exe plan|apply|repair|restore <game-folder>");
                    Console.WriteLine(Run(args[0], Path.GetFullPath(args[1]), null));
                }
                return 0;
            } catch (Exception ex) {
                if (args.Length == 0) MessageBox.Show(ex.Message, "MonmusuMod", MessageBoxButtons.OK, MessageBoxIcon.Error);
                else Console.Error.WriteLine(ex.Message);
                return 1;
            }
        }

        public static string Run(string action, string game, Action<string,int> progress, string backupId = null, string destination = null)
        {
            using (var guard = new Mutex(false, @"Local\MonmusuModSetup"))
            {
                try {
                    if (!guard.WaitOne(0)) throw new InvalidOperationException("이미 설치 또는 복원 중입니다.");
                } catch (AbandonedMutexException) { }
                try {
                    bool list = action == "list";
                    if (list || action == "archive") action = "restore";
                    bool repair = action == "repair";
                    if (repair) action = "apply";
                    if (action == "apply") {
                        if (!File.Exists(Path.Combine(Root,"BUILD.json")) || !Directory.Exists(Path.Combine(Root,"payload")))
                            throw new FileNotFoundException("설치에 필요한 파일이 없습니다. ZIP 전체를 새 폴더에 압축 해제한 뒤 Setup.exe를 실행하세요.");
                        using (var hash = SHA256.Create())
                        using (var file = File.OpenRead(Path.Combine(Root,"BUILD.json"))) {
                            if (BitConverter.ToString(hash.ComputeHash(file)).Replace("-","") != Product.Digest)
                                throw new InvalidDataException("설치본이 일치하지 않습니다. 같은 ZIP을 새 폴더에 모두 풀어 주세요.");
                        }
                    }
                    using (var ps = PowerShell.Create())
                    using (var reader = new StreamReader(Assembly.GetExecutingAssembly().GetManifestResourceStream(action))) {
                        ps.AddScript(reader.ReadToEnd()).AddParameter("GameDir", game).AddParameter("PackageDir", Root);
                        if (list) ps.AddParameter("ListBackups");
                        if (backupId != null) ps.AddParameter("BackupId",backupId).AddParameter("ArchiveTo",destination);
                        if (repair) ps.AddParameter("RepairLoader");
                        if (action == "plan" && progress != null) ps.AddParameter("Window");
                        if (progress != null) ps.Streams.Progress.DataAdded += (s,e) => {
                            int percent = ps.Streams.Progress[e.Index].PercentComplete;
                            if (percent >= 0 && percent <= 100) progress(ps.Streams.Progress[e.Index].StatusDescription, percent);
                        };
                        var result = ps.Invoke();
                        // HadErrors also includes caught lookups of optional files.
                        if (ps.Streams.Error.Count != 0) {
                            var error = ps.Streams.Error.First();
                            throw new Exception(error.ToString(), error.Exception);
                        }
                        if (list) return String.Join("\n",result.Select(row => String.Format("{0}|{1}|{2:yyyy-MM-dd HH:mm}|{3}",
                            row.Properties["Id"].Value,row.Properties["Kind"].Value,row.Properties["Date"].Value,row.Properties["MiB"].Value)));
                        if (result.Count != 1) throw new Exception("설치 결과를 확인할 수 없습니다.");
                        string json = result[0].ToString();
                        string warnings = String.Join("\n", ps.Streams.Warning.Select(w => w.Message));
                        if (progress == null) {
                            if (warnings.Length != 0) Console.Error.WriteLine(warnings);
                            return json;
                        }
                        if (action == "plan") {
                            string mode = (string)result[0].Properties["loader"].Value;
                            if (mode == "repair") return "repair|" + result[0].Properties["reason"].Value;
                            return warnings.Length>0 && mode=="existing" ? "custom" : mode;
                        }
                        return warnings;
                    }
                } catch (Exception e) {
                    int code = e.GetBaseException().HResult & 65535;
                    if (code == 5 || code == 32 || code == 33)
                        throw new IOException("게임과 편집기를 닫고 폴더의 쓰기 권한을 확인하세요.\n" + e.Message, e);
                    if (code == 112 || code == 39) throw new IOException("디스크에 여유 공간을 확보하세요.\n"+e.Message,e);
                    if (code == 206) throw new IOException("더 짧은 경로에 압축을 풀고 다시 시도하세요.\n"+e.Message,e);
                    throw;
                } finally { guard.ReleaseMutex(); }
            }
        }
    }

    sealed class SetupForm : Form
    {
        readonly TextBox path = new TextBox { ReadOnly=true, BackColor=Color.White };
        readonly Button browse = new Button { Text="찾아보기…" };
        readonly Button install = new Button();
        readonly Button restore = new Button { Text="이전 상태 복원" };
        readonly Button backups = new Button { Text="백업 관리" };
        readonly TextBox status = new TextBox { Multiline=true, ReadOnly=true, ScrollBars=ScrollBars.Vertical,
            BorderStyle=BorderStyle.None, BackColor=Color.FromArgb(249,247,242) };
        readonly ProgressBar progress = new ProgressBar();
        bool busy, repair, retry;

        void Place(Control item, int x, int y, int width, int height)
        {
            item.SetBounds(x,y,width,height);
            Controls.Add(item);
        }

        public SetupForm()
        {
            Text = "MonmusuMod " + Product.Version;
            Font = new Font("Malgun Gothic",10);
            AutoScaleMode = AutoScaleMode.Dpi;
            ClientSize = new Size(586,340);
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Color.FromArgb(249,247,242);
            ForeColor = Color.FromArgb(48,45,53);
            Place(new Label {Text="몬스터 소녀 TD X  ·  한국어 패치", Font=new Font(Font.FontFamily,16,FontStyle.Bold)},24,19,540,40);
            Place(new Label {Text="게임을 완전히 종료한 뒤 설치할 게임 폴더를 확인하세요."},26,67,540,29);
            Place(path,26,104,415,32);
            Place(browse,450,101,110,33);
            Place(status,26,154,535,64);
            Place(progress,26,220,534,8);
            Place(restore,26,252,171,45);
            Place(backups,208,252,126,45);
            Place(install,345,252,215,45);
            install.FlatStyle = FlatStyle.Flat;
            install.BackColor = Color.FromArgb(12,102,98);
            install.ForeColor = Color.White;
            install.Font = new Font(Font,FontStyle.Bold);
            Place(new Label {Text="설치할 때 기존 모드와 설정을 게임 폴더에 백업합니다.",ForeColor=Color.DimGray},26,308,540,26);
            browse.Click += delegate {
                using(var dlg = new OpenFileDialog {Title="게임 실행 파일 선택", Filter="몬스터 소녀 TD X|"+Program.GameExe}) {
                    if (dlg.ShowDialog(this) == DialogResult.OK) {
                        path.Text = Path.GetDirectoryName(dlg.FileName);
                        RefreshPlan();
                    }
                }
            };
            install.Click += delegate { Execute(repair ? "repair" : "apply"); };
            backups.Click += async delegate { await ManageBackups(); };
            restore.Click += delegate { Execute("restore"); };
            FormClosing += delegate(object s, FormClosingEventArgs e) { e.Cancel = busy; };
            string home = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),"mnms_td_r18");
            if (File.Exists(Path.Combine(home,Program.GameExe))) path.Text=home;
            Shown += delegate { RefreshPlan(); };
        }

        async Task ManageBackups()
        {
            if (busy) return;
            string game = path.Text;
            busy = true;
            backups.Enabled = browse.Enabled = restore.Enabled = install.Enabled = false;
            progress.Value = 0;
            progress.Style = ProgressBarStyle.Marquee;
            status.Text = "백업별 용량을 확인하고 있습니다.";
            try {
                string rows = await Task.Run(() => Program.Run("list",game,null));
                using (var dialog = new Form {Text="백업 관리",Font=Font,ClientSize=new Size(650,372),
                        StartPosition=FormStartPosition.CenterParent,MinimizeBox=false,MaximizeBox=false,FormBorderStyle=FormBorderStyle.FixedDialog})
                using (var picker = new FolderBrowserDialog {Description="게임 폴더 밖의 보관 위치를 선택하세요.",
                        SelectedPath=Path.GetDirectoryName(game) ?? game}) {
                    var items = new ListBox {Bounds=new Rectangle(15,52,620,170),HorizontalScrollbar=true};
                    var move = new Button {Text="선택한 백업 옮기기…",Bounds=new Rectangle(298,317,209,39),Enabled=false};
                    var done = new Button {Text="닫기",Bounds=new Rectangle(520,317,115,39),DialogResult=DialogResult.Cancel};
                    var lines = rows.Split(new[]{'\n'},StringSplitOptions.RemoveEmptyEntries).Select(x=>x.Split('|')).ToArray();
                    foreach (var row in lines) {
                        string kind = row[1]=="Restored" ? "복원 완료" : row[1]=="Previous" ? "이전 버전" :
                            row[1]=="Pending" ? "이동 중단" : row[1]=="Archived" ? "별도 보관" : row[1]=="Current" ? "현재 단계" : "보존";
                        items.Items.Add(String.Format("{0}   {1}   {2:N0} MiB   {3}",row[2],kind,Int64.Parse(row[3]),row[0]));
                    }
                    items.SelectedIndexChanged += delegate {
                        int i = items.SelectedIndex;
                        move.Enabled = i>=0 && (lines[i][1]=="Restored" || lines[i][1]=="Previous");
                    };
                    move.Click += delegate {
                        if (picker.ShowDialog(dialog) != DialogResult.OK) return;
                        string content = lines[items.SelectedIndex][1]=="Previous" ?
                            "이전 플러그인만 옮깁니다. 나중에 복원하려면 이 드라이브를 연결해야 합니다." : "복원 완료 기록 전체를 옮깁니다.";
                        if (MessageBox.Show(dialog,content+"\n\n"+picker.SelectedPath+"\n이 위치로 옮길까요?",dialog.Text,
                            MessageBoxButtons.YesNo,MessageBoxIcon.Question,MessageBoxDefaultButton.Button2)==DialogResult.Yes)
                            dialog.DialogResult = DialogResult.OK;
                    };
                    dialog.Controls.AddRange(new Control[]{items,move,done,
                        new Label {Bounds=new Rectangle(15,16,620,30),Text=String.Format("게임 폴더의 백업 {0}개   ·   총 {1:N0} MiB",lines.Length,lines.Sum(x=>Int64.Parse(x[3])))},
                        new Label {Bounds=new Rectangle(15,230,620,84),Text="현재 단계와 보존 기록은 유지하세요. 이동 중단 항목은 복원 시 다시 확인합니다.\n복원 완료 항목은 당시 설정과 파일을 포함합니다. 보관할 파일과 설정을 먼저 확인하세요.\n같은 드라이브로 옮기면 여유 공간은 늘지 않습니다."}});
                    dialog.CancelButton=done;
                    if (dialog.ShowDialog(this)!=DialogResult.OK) return;
                    string id=lines[items.SelectedIndex][0], folder=picker.SelectedPath;
                    status.Text="선택한 백업을 확인하고 옮기는 중입니다.";
                    string warnings = await Task.Run(()=>Program.Run("archive",game,Report,id,folder));
                    progress.Style = ProgressBarStyle.Continuous;
                    progress.Value = 100;
                    MessageBox.Show(this,"백업을 보관했습니다.\n"+Path.Combine(folder,id)+"\n"+warnings,Text);
                }
            } catch(Exception ex) { ShowError(ex); }
            finally { progress.Style=ProgressBarStyle.Continuous; progress.Value=0; busy=false; RefreshPlan(); }
        }

        void Report(string activity, int percent)
        {
            BeginInvoke(new Action(delegate {
                progress.Style = ProgressBarStyle.Continuous;
                progress.Value = percent;
                status.Text = activity + "   " + percent + "%";
            }));
        }

        void ShowError(Exception ex)
        {
            using (var dialog = new Form {Text="작업을 완료하지 못했습니다",Font=Font,ClientSize=new Size(570,220),
                    StartPosition=FormStartPosition.CenterParent,MinimizeBox=false,MaximizeBox=false,FormBorderStyle=FormBorderStyle.FixedDialog}) {
                var text = new TextBox {Multiline=true,ReadOnly=true,ScrollBars=ScrollBars.Vertical,Bounds=new Rectangle(15,15,540,143),
                    Text=ex.Message.Replace("\r\n","\n").Replace("\n","\r\n")};
                var close = new Button {Text="확인",Bounds=new Rectangle(430,170,125,36),DialogResult=DialogResult.OK};
                var copy = new Button {Text="내용 복사",Bounds=new Rectangle(15,170,125,36)};
                copy.Click += delegate {
                    try { Clipboard.SetText(text.Text); copy.Text="복사 완료"; }
                    catch (System.Runtime.InteropServices.ExternalException) { text.Focus(); text.SelectAll(); }
                };
                dialog.Controls.AddRange(new Control[]{text,copy,close});
                dialog.AcceptButton=dialog.CancelButton=close;
                dialog.ShowDialog(this);
            }
        }

        async void RefreshPlan()
        {
            bool valid = path.Text.Length>0 && File.Exists(Path.Combine(path.Text,Program.GameExe));
            string plugin = Path.Combine(path.Text,@"BepInEx\plugins\MonmusuMod");
            bool update = valid && Directory.Exists(plugin);
            retry = repair = false;
            install.Enabled = backups.Enabled = restore.Enabled = false;
            install.Text=update ? "업데이트 / 다시 설치" : "설치";
            if (!valid) {
                status.Text="찾아보기에서 " + Program.GameExe + " 파일을 선택하세요.";
                return;
            }
            busy = true;
            browse.Enabled = false;
            status.Text = "설치 상태를 확인하고 있습니다.";
            string game = path.Text;
            try {
                string plan = await Task.Run(() => Program.Run("plan",game,(step,p) => {}));
                repair = plan.StartsWith("repair|",StringComparison.Ordinal);
                install.Enabled = true;
                if (repair) install.Text = "로더 복구";
                status.Text = repair ? "로더 확인 필요  ·  " + plan.Substring(7) + "\r\n로더를 복구한 뒤 업데이트하세요."
                    : plan == "custom" ? "변경된 로더를 유지하고 패치만 설치합니다. 로더 복구는 별도로 진행하세요."
                    : update ? "기존 한국어 패치를 찾았습니다.\r\n개인 설정과 기존 로더를 유지합니다."
                    : plan == "existing" ? "기존 BepInEx를 유지하고 한국어 패치를 설치합니다."
                    : "BepInEx 6 IL2CPP와 한국어 패치를 함께 설치합니다.";
            } catch (Exception ex) {
                status.Text = ex.Message;
                retry = true;
                install.Text = "다시 확인";
                install.Enabled = true;
            } finally {
                backups.Enabled = Directory.Exists(Path.Combine(game,@"BepInEx\MonmusuMod-backups"));
                restore.Enabled = update && File.Exists(Path.Combine(plugin,"installation.id"));
                browse.Enabled = true;
                busy = false;
            }
        }

        async void Execute(string action)
        {
            if (busy) return;
            if (retry && action != "restore") { RefreshPlan(); return; }
            bool fixing = action == "repair";
            if (fixing && MessageBox.Show(this,"변경된 로더 파일과 설정을 백업하고 동봉본으로 복구할까요?\n한국어 패치 버전과 개인 설정은 유지됩니다.",
                    Text,MessageBoxButtons.YesNo,MessageBoxIcon.Question,MessageBoxDefaultButton.Button2)!=DialogResult.Yes) return;
            bool undo = action == "restore";
            if (undo && MessageBox.Show(this,"직전 설치 상태로 복원할까요?\n처음 설치한 경우에는 한국어 패치가 제거됩니다.",
                    Text,MessageBoxButtons.YesNo, MessageBoxIcon.Question,MessageBoxDefaultButton.Button2)!=DialogResult.Yes) return;
            string game = path.Text;
            busy = true;
            install.Enabled = backups.Enabled = restore.Enabled = browse.Enabled = false;
            progress.Value = 0;
            progress.Style = ProgressBarStyle.Marquee;
            status.Text = fixing ? "동봉 로더를 복구하고 있습니다." : undo ? "이전 상태를 복원하고 있습니다." : "설치 파일을 확인하고 있습니다. 잠시 기다려 주세요.";
            try {
                string activity = undo ? "이전 상태를 복원하고 있습니다." : fixing ? "로더를 복구하고 있습니다." : "한국어 패치를 설치하고 있습니다.";
                string warnings = await Task.Run(() => Program.Run(action,game,(step,p) => Report(undo ? step : activity,p)));
                progress.Style = ProgressBarStyle.Continuous;
                progress.Value=100;
                var message = fixing ? "로더를 복구했습니다. 패치 업데이트는 별도로 진행하세요." : undo ? "이전 설치 상태로 복원했습니다." : "설치가 완료됐습니다.\n평소처럼 게임을 실행하세요. F1은 설정, F2는 언어 전환입니다.";
                if (warnings.Length>0) message += "\n\n"+warnings;
                MessageBox.Show(this,message,Text,MessageBoxButtons.OK,MessageBoxIcon.Information);
            } catch(Exception ex) {
                progress.Value = 0;
                ShowError(ex);
            } finally {
                progress.Style = ProgressBarStyle.Continuous;
                busy = false;
                browse.Enabled = true;
                RefreshPlan();
            }
        }
    }
}
