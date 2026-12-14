using System;
using System.Drawing;
using System.Threading;
using System.Windows.Forms;

sealed class StartupWindow : IDisposable {
    readonly EventWaitHandle activate;
    readonly Thread ui;
    volatile string stage = "正在检查运行文件…";
    volatile bool finished;

    public StartupWindow(string name) {
        activate = new EventWaitHandle(false, EventResetMode.AutoReset, name);
        ui = new Thread(Show);
        ui.SetApartmentState(ApartmentState.STA);
        ui.IsBackground = true;
        ui.Start();
    }

    public static bool NotifyIfStarting(string name) {
        EventWaitHandle handle;
        if (!EventWaitHandle.TryOpenExisting(name, out handle)) return false;
        using (handle) return handle.Set();
    }

    public void SetStage(string message) { stage = message; }

    void Show() {
        using (var window = new Form())
        using (var headingFont = new Font(SystemFonts.MessageBoxFont.FontFamily, 13, FontStyle.Bold))
        using (var timer = new System.Windows.Forms.Timer()) {
            window.Text = "鱼类毒性研究数据库";
            window.AutoScaleMode = AutoScaleMode.Font;
            window.Font = SystemFonts.MessageBoxFont;
            window.ClientSize = new Size(372, 122);
            window.StartPosition = FormStartPosition.CenterScreen;
            window.FormBorderStyle = FormBorderStyle.FixedDialog;
            window.ControlBox = false;
            window.BackColor = SystemColors.Window;
            var heading = new Label { Text = "正在启动数据库", Font = headingFont,
                AutoSize = true, Location = new Point(20, 17) };
            var status = new Label { Text = stage, AutoSize = true, Location = new Point(22, 59) };
            var bar = new ProgressBar { Location = new Point(22, 89), Size = new Size(328, 8),
                Style = ProgressBarStyle.Marquee, MarqueeAnimationSpeed = 32 };
            window.Controls.AddRange(new Control[] {heading, status, bar});
            timer.Interval = 80;
            timer.Tick += delegate {
                if (finished) { window.Close(); return; }
                if (status.Text != stage) status.Text = stage;
                if (activate.WaitOne(0)) window.Activate();
            };
            window.FormClosing += delegate(object sender, FormClosingEventArgs e) {
                if (e.CloseReason == CloseReason.UserClosing && !finished) e.Cancel = true;
            };
            timer.Start();
            if (!finished) Application.Run(window);
        }
    }

    public void Dispose() {
        finished = true;
        ui.Join();
        activate.Dispose();
    }
}
